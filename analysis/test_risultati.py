"""Prove di `risultati.py` su run costruiti a mano (nessun cluster): una riga per run, con i numeri giusti.

    pytest -q analysis
"""

import csv
import json
from datetime import datetime, timedelta, timezone

import pytest

import risultati

T0 = datetime(2026, 12, 2, 10, 0, 0, tzinfo=timezone.utc)
PARAMETRI = {"run": {"riscaldamento_min": 1, "riferimento_min": 1, "ripristino_secondi_consecutivi": 5},
             "tempi": {"soglia_secondo_disponibile_percentuale": 99, "limite_completamento_s": 2},
             "carichi": {"w2_inizio_picco_minuto": 2, "w2_finestra_costo_min": 10},
             "osservabilita": {"intervallo_raccolta_s": 5}}
CRITERI_BUONI = {"valido": True, "motivi": []}


def iso(secondi: float) -> str:
    return (T0 + timedelta(seconds=secondi)).isoformat(timespec="milliseconds")


def scrivi_csv(percorso, intestazione, righe):
    with open(percorso, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(intestazione)
        w.writerows(righe)


def run_finto(cartella, *, guasto=None, durata_s=300, ritmo=10, fermo_s=(), stato="completato", criteri=CRITERI_BUONI,
              carico="W1", latenza_s=0.05, end_to_end_s=0.02, persi=0, dead_letter=0, duplicati=0, sfasamento_s=0.0,
              worker=None, senza=(), variante=None, versione="V2", coda=None, nel_guasto=None):
    """Un run di `durata_s` secondi a `ritmo` ordini/s. Nell'intervallo `fermo_s` (da, a) le richieste falliscono (503)
    e gli ordini non si salvano. `persi`/`dead_letter`: tanti ordini accettati (fuori dal fermo) mancano dal database.
    `worker`: [(secondi, worker pronti)] e `coda`: [(secondi, ordini in attesa)] per prometheus.csv. `nel_guasto`: chiavi
    in più di guasto.json. `senza`: i file da non scrivere."""
    cartella.mkdir(parents=True)
    client, db = [], []
    mancanti = []
    for k in range(int(durata_s * ritmo)):
        t = k / ritmo
        dentro = bool(fermo_s) and fermo_s[0] <= t < fermo_s[1]
        oid = f"ordine-{k:06d}"
        client.append([iso(t), oid, "503" if dentro else "201", 0.01 if dentro else latenza_s])
        if dentro:
            continue
        if len(mancanti) < persi + dead_letter and t > 200:
            mancanti.append(oid)
            continue
        db.append([oid, iso(t + latenza_s / 2 + sfasamento_s), iso(t + latenza_s / 2 + end_to_end_s + sfasamento_s)])
    file = {
        "client.csv": (["ts_invio", "id", "esito", "tempo_risposta_s"], client),
        "db.csv": (["id", "ts_ricezione", "ts_scrittura"], db),
        "falliti.csv": (["id"], [[m] for m in mancanti[persi:]]),
        "duplicati.csv": (["id"], [[client[0][1]]] * duplicati),
    }
    for nome, (intestazione, righe) in file.items():
        if nome not in senza:
            scrivi_csv(cartella / nome, intestazione, righe)
    if guasto and "guasto.json" not in senza:
        (cartella / "guasto.json").write_text(json.dumps({"ts_guasto": iso(fermo_s[0]), "ts_nodo": iso(fermo_s[0] + sfasamento_s),
                                                          "incertezza_s": 0.004, **(nel_guasto or {})}))
    prometheus = []
    if worker is not None:
        prometheus += [[iso(t), risultati.WORKER_PRONTI, "deployment=worker;namespace=default", v] for t, v in worker]
        prometheus += [[iso(t), risultati.WORKER_PRONTI, "deployment=api;namespace=default", 3] for t, _ in worker]
    if coda is not None:  # la coda dei falliti accanto, più lunga: non deve contare
        prometheus += [[iso(t), "rabbitmq_detailed_queue_messages_ready", "queue=ordini;vhost=/", v] for t, v in coda]
        prometheus += [[iso(t), "rabbitmq_detailed_queue_messages_ready", "queue=ordini.falliti;vhost=/", 10 * v + 1]
                       for t, v in coda]
    if prometheus:
        scrivi_csv(cartella / "prometheus.csv", ["ts", "metrica", "etichette", "valore"], prometheus)
    meta = {"run_id": cartella.name, "versione": versione, "carico": {"nome": carico, "ritmo": ritmo, "mu1": None},
            "guasto": guasto, "ripetizione": 1, "stato": stato, "carico_t0": iso(0), "criteri_di_validita": criteri}
    if variante is not None:
        meta["variante"] = variante
    (cartella / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return cartella


def una_riga(tmp_path, **opzioni):
    run_finto(tmp_path / "20261202-100000-V2-prova-W1-r1", **opzioni)
    righe = risultati.raccogli(tmp_path, PARAMETRI)
    assert len(righe) == 1
    return righe[0]


def test_un_run_con_guasto_ha_fermo_categorie_e_mediane(tmp_path):
    r = una_riga(tmp_path, guasto="F1", fermo_s=(120, 124.3), persi=2, dead_letter=1, duplicati=3)
    assert r["valido"] == 1 and r["guasto"] == "F1" and r["carico"] == "W1" and r["problemi"] == ""
    assert r["fermo_accettazione_s"] == pytest.approx(4.3, abs=0.11) and r["ripristinato_accettazione"] == 1
    assert r["fermo_completamento_s"] == pytest.approx(4.3, abs=0.11) and r["ripristinato_completamento"] == 1
    assert r["ordini_inviati"] == 3000 and r["ordini_falliti"] == 43  # 4,3 s a 10 ordini/s rifiutati e mai salvati
    assert (r["ordini_persi"], r["ordini_in_dead_letter"], r["duplicati"], r["ordini_dopo_timeout"]) == (2, 1, 3, 0)
    assert r["mediana_end_to_end_s"] == pytest.approx(0.02) and r["mediana_latenza_client_s"] == pytest.approx(0.05)
    assert r["worker_secondi_w2"] is None
    assert (r["coda_massima"], r["fuori_dal_service_dopo_s"], r["promozione_vista_dopo_s"]) == (None, None, None)


def test_la_variante_distingue_v3_con_1_3_e_10_worker(tmp_path):
    for nome, variante in (("V3-nessuno-W2-r1", None), ("V3-1w-nessuno-W2-r1", "1 worker"),
                           ("V3-10w-nessuno-W2-r1", "10 worker")):
        run_finto(tmp_path / f"20261205-100000-{nome}", variante=variante)
    righe = {r["run_id"].split("-", 2)[2]: r["variante"] for r in risultati.raccogli(tmp_path, PARAMETRI)}
    # i run di prima della variante (meta.json senza la chiave) restano con la variante vuota
    assert righe == {"V3-nessuno-W2-r1": "", "V3-1w-nessuno-W2-r1": "1 worker", "V3-10w-nessuno-W2-r1": "10 worker"}


def test_senza_guasto_il_fermo_resta_vuoto(tmp_path):
    r = una_riga(tmp_path)
    assert r["fermo_accettazione_s"] is None and r["ripristinato_accettazione"] is None and r["problemi"] == ""


def test_senza_ripristino_il_fermo_e_vuoto_e_ripristinato_e_0(tmp_path):
    r = una_riga(tmp_path, guasto="F4", fermo_s=(120, 1e9))  # il servizio non torna più
    assert r["ripristinato_accettazione"] == 0 and r["fermo_accettazione_s"] is None
    # nessun ordine ricevuto dopo il guasto: il completamento non si calcola (come fermo.py), ma l'accettazione resta
    assert r["ripristinato_completamento"] is None and "fermo del completamento" in r["problemi"]


def test_ordini_accettati_e_mai_salvati_dopo_il_guasto_danno_un_completamento_non_ripristinato(tmp_path):
    # V3 con il database fermo: l'API accetta (202) ma nulla si salva fino alla fine del log
    cartella = run_finto(tmp_path / "20261202-100000-V3-F4-W1-r1", guasto="F4", fermo_s=(120, 1e9))
    righe = list(csv.reader((cartella / "client.csv").read_text(encoding="utf-8").splitlines()))
    for riga in righe[1:]:
        riga[2] = "202"  # tutte accettate
    scrivi_csv(cartella / "client.csv", righe[0], righe[1:])
    r = risultati.raccogli(tmp_path, PARAMETRI)[0]
    assert r["ripristinato_accettazione"] == 1 and r["fermo_accettazione_s"] == 0
    assert r["ripristinato_completamento"] == 0 and r["fermo_completamento_s"] is None
    assert r["ordini_persi"] == 3000 - 1200  # accettati dopo il guasto e mai salvati: per le categorie sono persi


def test_le_mediane_sono_del_minuto_di_riferimento_non_del_guasto(tmp_path):
    # il guasto è al minuto 2: le richieste a 503 (0,01 s) non entrano, la latenza resta quella delle accettate
    r = una_riga(tmp_path, guasto="F1", fermo_s=(60, 90), latenza_s=0.08)
    assert r["mediana_latenza_client_s"] == pytest.approx(0.08)
    assert r["mediana_end_to_end_s"] == pytest.approx(0.02)


def test_l_end_to_end_non_dipende_dall_orologio_del_cluster(tmp_path):
    # db.csv ha l'orologio del cluster, 30 ms avanti: si scelgono gli ordini per id, non per istante
    r = una_riga(tmp_path, guasto="F1", fermo_s=(120, 124.3), sfasamento_s=0.03)
    assert r["mediana_end_to_end_s"] == pytest.approx(0.02)
    assert r["fermo_completamento_s"] == pytest.approx(4.3, abs=0.11)


def test_il_minuto_di_riferimento_e_quello_del_run_non_quello_di_oggi(tmp_path):
    # i parametri di oggi dicono 1 + 1 minuto; il run è stato fatto con 30 s di riscaldamento (D0027, meta.json) e le
    # richieste lente stanno tra 90 e 120 s: fuori dal suo riferimento (30-90), dentro quello di oggi (60-120)
    cartella = run_finto(tmp_path / "r", latenza_s=0.05)
    righe = (cartella / "client.csv").read_text(encoding="utf-8").splitlines()
    for i, riga in enumerate(righe[1:], 1):
        if 900 <= i - 1 < 1200:  # 10 ordini/s: dal secondo 90 al 120
            righe[i] = riga.rsplit(",", 1)[0] + ",0.9"
    (cartella / "client.csv").write_text("\n".join(righe) + "\n", encoding="utf-8")
    meta = json.loads((cartella / "meta.json").read_text(encoding="utf-8"))
    assert risultati.riga_del_run(cartella, meta, PARAMETRI)["mediana_latenza_client_s"] == pytest.approx((0.05 + 0.9) / 2)
    meta["parametri_run"] = {"riscaldamento_min": 0.5, "riferimento_min": 1}
    assert risultati.riga_del_run(cartella, meta, PARAMETRI)["mediana_latenza_client_s"] == pytest.approx(0.05)


def test_un_run_non_valido_resta_nell_elenco_con_il_motivo(tmp_path):
    r = una_riga(tmp_path, stato="completato con problemi", criteri={"valido": False, "motivi": ["cpu: CPU al 99 %"]})
    assert r["valido"] == 0 and r["motivo"] == "cpu: CPU al 99 %"
    r2 = una_riga(tmp_path / "altro", stato="completato", criteri=None)  # validita.py non ha scritto i criteri
    assert r2["valido"] == 0


def test_un_file_che_manca_lascia_vuote_solo_le_sue_colonne(tmp_path):
    r = una_riga(tmp_path, guasto="F1", fermo_s=(120, 124.3), senza=("falliti.csv",))
    assert r["ordini_inviati"] is None and "categorie" in r["problemi"] and "falliti.csv" in r["problemi"]
    assert r["fermo_accettazione_s"] == pytest.approx(4.3, abs=0.11)  # il resto c'è


def test_w2_somma_i_worker_pronti_nella_finestra_del_costo(tmp_path):
    # finestra: dal minuto 2 per 10 minuti (600 s). 1 worker, poi 4 per 120 s dal secondo 150, poi di nuovo 1
    worker = [(t, 4 if 150 <= t < 270 else 1) for t in range(0, 900, 5)]
    r = una_riga(tmp_path, carico="W2", durata_s=840, worker=worker)
    assert r["worker_secondi_w2"] == pytest.approx(600 * 1 + 120 * 3)
    assert r["problemi"] == ""


def test_w2_la_finestra_del_costo_parte_dal_picco_mandato_davvero(tmp_path):
    # carico.json dice che il picco è partito a 90 s; i parametri di oggi dicono 120: vale carico.json
    worker = [(t, 4 if 90 <= t < 120 else 1) for t in range(0, 900, 5)]
    cartella = run_finto(tmp_path / "r", carico="W2", durata_s=840, worker=worker)
    meta = json.loads((cartella / "meta.json").read_text(encoding="utf-8"))
    assert risultati.riga_del_run(cartella, meta, PARAMETRI)["worker_secondi_w2"] == pytest.approx(600)
    tratti = [{"inizio_s": 0, "fine_s": 90}, {"inizio_s": 90, "fine_s": 150}, {"inizio_s": 150, "fine_s": 690}]
    (cartella / "carico.json").write_text(json.dumps({"profilo": "w2", "tratti": tratti}), encoding="utf-8")
    assert risultati.riga_del_run(cartella, meta, PARAMETRI)["worker_secondi_w2"] == pytest.approx(600 + 30 * 3)
    (cartella / "carico.json").write_text(json.dumps({"profilo": "w2", "tratti": tratti[:1]}), encoding="utf-8")
    r = risultati.riga_del_run(cartella, meta, PARAMETRI)
    assert r["worker_secondi_w2"] is None and "carico.json" in r["problemi"]


def test_w2_senza_prometheus_lo_dice_in_problemi(tmp_path):
    r = una_riga(tmp_path, carico="W2", durata_s=840)
    assert r["worker_secondi_w2"] is None and "worker" in r["problemi"]


def test_w2_con_prometheus_che_non_copre_la_finestra_non_inventa(tmp_path):
    worker = [(t, 2) for t in range(0, 400, 5)]  # finisce al secondo 400, la finestra va a 720
    r = una_riga(tmp_path, carico="W2", durata_s=840, worker=worker)
    assert r["worker_secondi_w2"] is None and "non copre" in r["problemi"]


def test_la_coda_massima_e_il_massimo_della_coda_degli_ordini(tmp_path):
    coda = [(t, min(t, 600 - t) * 3) for t in range(0, 601, 5)]  # sale fino a 900 al secondo 300, poi scende
    r = una_riga(tmp_path, versione="V5", carico="W2", durata_s=840, coda=coda)
    assert r["coda_massima"] == 900 and isinstance(r["coda_massima"], int) and "coda" not in r["problemi"]


def test_la_coda_del_run_di_prima_non_conta(tmp_path):
    coda = [(-300, 1720), (-200, 40), (0, 0), (60, 5), (120, 0)]  # prima del carico: il run di prima che si svuota
    assert una_riga(tmp_path, versione="V3", coda=coda)["coda_massima"] == 5


def test_la_coda_massima_c_e_solo_nelle_versioni_con_rabbitmq(tmp_path):
    assert una_riga(tmp_path / "v2", coda=[(0, 5), (5, 7)])["coda_massima"] is None
    r = una_riga(tmp_path / "v3", versione="V3")  # senza prometheus.csv
    assert r["coda_massima"] is None and "coda massima: prometheus.csv manca" in r["problemi"]


def test_f7_riporta_quando_la_copia_e_uscita_dal_service(tmp_path):
    r = una_riga(tmp_path, guasto="F7", fermo_s=(120, 124.3), nel_guasto={"fuori_dal_service_dopo_s": 4.213})
    assert r["fuori_dal_service_dopo_s"] == 4.213 and r["promozione_vista_dopo_s"] is None and r["problemi"] == ""
    r = una_riga(tmp_path / "senza", guasto="F7", fermo_s=(120, 124.3))
    assert r["fuori_dal_service_dopo_s"] is None and "uscita dal Service: guasto.json non ha" in r["problemi"]


def test_f4_su_v4_riporta_quando_si_e_vista_la_promozione(tmp_path):
    r = una_riga(tmp_path / "v4s", versione="V4s", guasto="F4", fermo_s=(120, 124.3),
                 nel_guasto={"promozione_vista_dopo_s": 17.2})
    assert r["promozione_vista_dopo_s"] == 17.2 and r["problemi"] == ""
    r = una_riga(tmp_path / "v4a", versione="V4a", guasto="F4", fermo_s=(120, 124.3),
                 nel_guasto={"failover": False, "errore": "nessuno standby promosso"})
    assert r["promozione_vista_dopo_s"] is None and "(nessuno standby promosso)" in r["problemi"]
    assert una_riga(tmp_path / "v2", guasto="F4", fermo_s=(120, 124.3))["promozione_vista_dopo_s"] is None


def test_l_integrale_a_gradini():
    punti = [(0, 1), (10, 3), (20, 2)]
    assert risultati.integrale(punti, 0, 30, 10) == 1 * 10 + 3 * 10 + 2 * 10  # l'ultimo vale fino alla fine (un passo)
    assert risultati.integrale(punti, 5, 15, 10) == 1 * 5 + 3 * 5
    assert risultati.integrale([(2, 4), (10, 4)], 0, 10, 5) == 40  # il primo campione 2 s dopo l'inizio: vale da lì


def test_le_cartelle_che_non_sono_run_si_saltano(tmp_path):
    run_finto(tmp_path / "20261202-100000-V2-nessuno-W1-r1")
    capacita = tmp_path / "capacita-V2-20261130-172629"
    capacita.mkdir()
    (capacita / "meta.json").write_text(json.dumps({"versione": "V2", "gradini": [20, 40]}))
    (tmp_path / "vuota").mkdir()
    (tmp_path / "campagna.json").write_text("{}")
    assert [r["run_id"] for r in risultati.raccogli(tmp_path, PARAMETRI)] == ["20261202-100000-V2-nessuno-W1-r1"]


def test_il_file_ha_una_riga_per_run_con_le_colonne_dell_issue(tmp_path):
    run_finto(tmp_path / "a-V2-F1-W1-r1", guasto="F1", fermo_s=(120, 124.3))
    run_finto(tmp_path / "b-V2-nessuno-W1-r1")
    uscita = tmp_path / "risultati.csv"
    risultati.scrivi(risultati.raccogli(tmp_path, PARAMETRI), uscita)
    with open(uscita, newline="", encoding="utf-8") as f:
        righe = list(csv.DictReader(f))
    assert len(righe) == 2 and list(righe[0]) == risultati.COLONNE
    assert righe[1]["fermo_accettazione_s"] == "" and righe[0]["valido"] == "1"
