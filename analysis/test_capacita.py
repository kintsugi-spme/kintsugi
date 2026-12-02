"""Prove dello script della capacità (solo libreria standard, nessun servizio).

    pytest -q analysis
"""

import csv
import json
from datetime import datetime, timezone

import pytest

import capacita
from categorie import ErroreDati

INIZIO = datetime(2026, 11, 30, 10, 0, 0, tzinfo=timezone.utc).timestamp()
ASSESTAMENTO, TOLLERANZA, SOGLIA, CODA, FINESTRA_CPU = 10, 5, 99, 2, 10  # i valori di config/parametri.yaml: le prove li passano a mano
GRADINO = 30  # secondi: più corto dei 60 della campagna, per prove piccole


def come_testo(secondi):
    return datetime.fromtimestamp(secondi, timezone.utc).isoformat(timespec="milliseconds")


def scrivi_scalata(cartella, ritmi, esito=lambda ritmo, k, t: "201", inviati=None):
    """client.csv e carico.json di una scalata con un gradino da GRADINO secondi per ritmo.

    `esito(ritmo, k, t)` dice l'esito della richiesta k-esima del gradino, partita t secondi dopo l'inizio del gradino.
    `inviati[ritmo]` è la frazione di richieste che il client invia davvero (default tutte).
    """
    righe, tratti = [], []
    for i, ritmo in enumerate(ritmi):
        tratti.append({"inizio_s": i * GRADINO, "fine_s": (i + 1) * GRADINO, "ritmo": ritmo})
        frazione = (inviati or {}).get(ritmo, 1.0)
        passo = 1 / (ritmo * frazione)
        for k in range(int(GRADINO / passo)):
            t = k * passo
            codice = esito(ritmo, k, t)
            righe.append([come_testo(INIZIO + i * GRADINO + t), f"id{i}-{k}", codice, "0.050" if codice == "201" else "1.500"])
    with open(cartella / "client.csv", "w", newline="", encoding="utf-8") as f:
        scrittore = csv.writer(f)
        scrittore.writerow(["ts_invio", "id", "esito", "tempo_risposta_s"])
        scrittore.writerows(righe)
    (cartella / "carico.json").write_text(json.dumps({"profilo": "gradini", "mu1": None, "tratti": tratti}), encoding="utf-8")


def scrivi_host(cartella, cpu):
    """host.csv con la CPU `cpu(t)` ogni secondo, da INIZIO - 5 s a fine scalata."""
    with open(cartella / "host.csv", "w", newline="", encoding="utf-8") as f:
        scrittore = csv.writer(f)
        scrittore.writerow(["ts", "cpu_percentuale"])
        for s in range(-5, 200):
            scrittore.writerow([come_testo(INIZIO + s), cpu(s)])


def scrivi_prometheus(cartella, righe):
    with open(cartella / "prometheus.csv", "w", newline="", encoding="utf-8") as f:
        scrittore = csv.writer(f)
        scrittore.writerow(["ts", "metrica", "etichette", "valore"])
        scrittore.writerows([[come_testo(INIZIO + t), m, e, v] for t, m, e, v in righe])


def misura(cartella):
    return capacita.leggi_gradini_misurati(cartella, ASSESTAMENTO, TOLLERANZA, SOGLIA, CODA, FINESTRA_CPU)[1]


def test_senza_errori_tutti_i_gradini_reggono_e_la_capacita_e_l_ultimo(tmp_path):
    scrivi_scalata(tmp_path, [10, 20, 40])
    gradini = misura(tmp_path)
    assert [g.regge for g in gradini] == [True, True, True]
    assert capacita.capacita(gradini) == (40, None)
    assert all(g.secondi == GRADINO - ASSESTAMENTO and g.secondi_disponibili == g.secondi for g in gradini)
    assert gradini[1].inviate == pytest.approx(20 * (GRADINO - ASSESTAMENTO), abs=1)
    assert abs(gradini[1].scarto_percentuale) < 1


def test_un_gradino_con_il_503_non_regge_e_la_capacita_e_quello_prima(tmp_path):
    # Sopra i 20 ordini/s ogni terza richiesta viene respinta
    scrivi_scalata(tmp_path, [10, 20, 40, 80], esito=lambda r, k, t: "503" if r > 20 and k % 3 == 0 else "201")
    gradini = misura(tmp_path)
    ultima, primo = capacita.capacita(gradini)
    assert ultima == 20 and primo.ritmo_chiesto == 40
    assert not primo.disponibile_ok and primo.ritmo_ok and primo.errori == {"503": primo.errori["503"]}
    assert capacita.chi_cede(primo, None).startswith("il pool delle 5 connessioni")


def test_un_gradino_sopra_quello_che_cede_non_conta_anche_se_regge(tmp_path):
    scrivi_scalata(tmp_path, [10, 20, 40], esito=lambda r, k, t: "503" if r == 20 and k % 2 == 0 else "201")
    ultima, primo = capacita.capacita(misura(tmp_path))
    assert (ultima, primo.ritmo_chiesto) == (10, 20)


def test_il_primo_gradino_che_cede_non_da_nessuna_capacita(tmp_path):
    scrivi_scalata(tmp_path, [10, 20], esito=lambda r, k, t: "503")
    assert capacita.capacita(misura(tmp_path))[0] is None


def test_gli_errori_nei_secondi_di_assestamento_non_contano(tmp_path):
    scrivi_scalata(tmp_path, [10, 20], esito=lambda r, k, t: "503" if r == 20 and t < ASSESTAMENTO - 1 else "201")
    assert all(g.regge for g in misura(tmp_path))


def test_il_generatore_che_non_tiene_il_ritmo_si_riconosce_e_non_e_colpa_della_versione(tmp_path):
    scrivi_scalata(tmp_path, [10, 40], inviati={40: 0.7})
    primo = capacita.capacita(misura(tmp_path))[1]
    assert not primo.ritmo_ok and primo.scarto_percentuale == pytest.approx(-30, abs=2)
    assert capacita.chi_cede(primo, None).startswith("il generatore")


def test_se_nel_primo_gradino_che_cede_cede_il_generatore_la_scalata_va_rifatta(tmp_path):
    # D0022: quel gradino non misura la versione, che potrebbe reggere di più; il gradino prima non è la capacità
    scrivi_scalata(tmp_path, [10, 40], inviati={40: 0.7})
    assert capacita.da_rifare(capacita.capacita(misura(tmp_path))[1])


def test_una_prova_o_il_risparmio_energetico_acceso_a_fine_rendono_la_misura_non_valida():
    assert capacita.problemi_del_mac({"prova": False, "risparmio_energetico_a_fine": False}) == []
    assert capacita.problemi_del_mac({}) == []  # un meta.json di prima, senza i campi
    assert "--prova" in capacita.problemi_del_mac({"prova": True})[0]
    assert "risparmio energetico" in capacita.problemi_del_mac({"risparmio_energetico_a_fine": True})[0]


def test_se_cede_la_versione_o_nessun_gradino_la_scalata_non_va_rifatta(tmp_path):
    scrivi_scalata(tmp_path, [10, 20], esito=lambda r, k, t: "503" if r == 20 else "201")
    assert not capacita.da_rifare(capacita.capacita(misura(tmp_path))[1])
    assert not capacita.da_rifare(None)


def test_la_cpu_del_computer_e_la_media_e_il_picco_su_una_finestra_nel_gradino_misurato(tmp_path):
    scrivi_scalata(tmp_path, [10, 20])
    scrivi_host(tmp_path, lambda s: 90.0 if s == 45 else (20.0 if s < GRADINO else 50.0))
    primo, secondo = misura(tmp_path)
    assert primo.cpu_computer_media == pytest.approx(20) and primo.cpu_computer_picco == pytest.approx(20)
    # il secondo gradino è da 30 a 60 s, misurato da 40 s: il 90 % a 45 s ci entra, ma un secondo solo non è un picco:
    # la finestra più alta è di 10 campioni, con un solo 90 e nove 50
    assert 50 < secondo.cpu_computer_media < 55
    assert secondo.cpu_computer_picco == pytest.approx((90 + 9 * 50) / 10)


def test_il_picco_di_cpu_conta_la_finestra_piu_alta_non_il_secondo_piu_alto():
    punti = [(float(s), 10.0 if not 5 <= s < 15 else 80.0) for s in range(30)]  # dieci secondi a 80 in mezzo
    assert capacita.picco_cpu(punti, 10) == pytest.approx(80)
    un_secondo = [(float(s), 95.0 if s == 12 else 10.0) for s in range(30)]
    assert capacita.picco_cpu(un_secondo, 10) == pytest.approx(18.5)  # (95 + 9 * 10) / 10


def test_il_picco_di_cpu_con_meno_di_una_finestra_e_la_media_e_senza_dati_non_c_e():
    assert capacita.picco_cpu([(0.0, 10.0), (1.0, 30.0)], 10) == pytest.approx(20)
    assert capacita.picco_cpu([], 10) is None


def test_se_la_cpu_del_computer_supera_la_soglia_il_limite_e_il_computer(tmp_path):
    scrivi_scalata(tmp_path, [10, 20], esito=lambda r, k, t: "503" if r == 20 and k % 4 == 0 else "201")
    scrivi_host(tmp_path, lambda s: 85.0 if s >= GRADINO else 10.0)
    primo = capacita.capacita(misura(tmp_path))[1]
    assert capacita.chi_cede(primo, soglia_cpu=70).startswith("il computer")
    assert capacita.chi_cede(primo, soglia_cpu=None).startswith("il pool")  # senza soglia non si sa


def serie_cpu(pod, container, dal, fino, core, periodi=None, soffocati=None):
    """Contatori di cAdvisor ogni 5 s: `core` secondi di CPU al secondo, e i periodi e quelli soffocati ogni secondo."""
    righe = []
    etichette = f"container={container};namespace=default;pod={pod}"
    for t in range(dal, fino + 1, 5):
        righe.append((t, "container_cpu_usage_seconds_total", etichette, core * t))
        if periodi is not None:
            righe.append((t, "container_cpu_cfs_periods_total", etichette, periodi * t))
            righe.append((t, "container_cpu_cfs_throttled_periods_total", etichette, soffocati * t))
    return righe


def test_la_cpu_dei_pod_si_somma_per_componente_e_il_throttling_e_il_massimo(tmp_path):
    scrivi_scalata(tmp_path, [10, 20])
    scrivi_prometheus(tmp_path, serie_cpu("api-aaa", "api", 0, 60, 0.4, 10, 1) + serie_cpu("api-bbb", "api", 0, 60, 0.2, 10, 4)
                      + serie_cpu("db-xyz", "db", 0, 60, 0.1, 10, 0))
    g = misura(tmp_path)[1]
    assert g.cpu_core["api"] == pytest.approx(0.6) and g.cpu_core["db"] == pytest.approx(0.1)
    assert g.throttling_percentuale["api"] == pytest.approx(40) and g.throttling_percentuale["db"] == 0


def test_un_pod_al_limite_di_cpu_e_il_componente_che_cede(tmp_path):
    scrivi_scalata(tmp_path, [10, 20], esito=lambda r, k, t: "503" if r == 20 and k % 3 == 0 else "201")
    scrivi_prometheus(tmp_path, serie_cpu("api-aaa", "api", 0, 60, 1.0, 10, 6) + serie_cpu("db-xyz", "db", 0, 60, 0.3, 10, 0))
    primo = capacita.capacita(misura(tmp_path))[1]
    assert capacita.chi_cede(primo, None) == "api: la CPU del pod è al limite (throttling 60 %)"


def test_i_contatori_ripartiti_da_zero_non_danno_una_cpu_negativa(tmp_path):
    scrivi_scalata(tmp_path, [10, 20])
    righe = serie_cpu("api-aaa", "api", 0, 40, 0.5) + serie_cpu("api-aaa", "api", 45, 60, 0.0)  # il pod si è riavviato a 45 s
    scrivi_prometheus(tmp_path, [(t, m, e, v if t < 45 else 0) for t, m, e, v in righe])
    assert "api" not in misura(tmp_path)[1].cpu_core


def righe_coda(crescita, dal=0, fino=60):
    return [(t, "rabbitmq_detailed_queue_messages_ready", "queue=ordini;vhost=/", crescita * t) for t in range(dal, fino + 1, 5)]


def test_la_coda_che_cresce_oltre_la_tolleranza_fa_cedere_il_gradino_e_la_colpa_e_dei_worker(tmp_path):
    scrivi_scalata(tmp_path, [10, 20, 40])
    # a 10/s la coda non cresce; a 20/s cresce di 0,3 ordini/s (sotto il 2 % = 0,4/s); a 40/s di 8 ordini/s (sopra il 2 % = 0,8/s)
    scrivi_prometheus(tmp_path, [(t, m, e, v if t < GRADINO else 0.3 * (t - GRADINO) if t < 2 * GRADINO else 9 + 8 * (t - 2 * GRADINO))
                                 for t, m, e, v in righe_coda(0, 0, 90)])
    gradini = misura(tmp_path)
    assert [g.coda_ok for g in gradini] == [True, True, False]
    ultima, primo = capacita.capacita(gradini)
    assert ultima == 20 and primo.ritmo_chiesto == 40
    assert gradini[2].coda_crescita_al_s == pytest.approx(8, abs=0.5)
    assert capacita.chi_cede(primo, None).startswith("i worker")


def test_senza_dati_della_coda_il_controllo_non_si_applica(tmp_path):
    scrivi_scalata(tmp_path, [10, 20])
    assert [g.coda_ok for g in misura(tmp_path)] == [None, None]


def test_i_valori_non_numerici_di_prometheus_si_saltano(tmp_path):
    scrivi_scalata(tmp_path, [10])
    scrivi_prometheus(tmp_path, [(0, "m", "pod=api-a", "NaN"), (5, "m", "pod=api-a", "3")])
    assert capacita.leggi_prometheus(tmp_path) == {("m", "pod=api-a"): [(INIZIO + 5, 3.0)]}


@pytest.mark.parametrize("pod,atteso", [("api-5d7b9-abc", "api"), ("worker-1-x", "worker"), ("coda-6", "coda"),
                                        ("db-54665d4975-sn7vs", "db"), ("db-2", "db"), ("toxiproxy-5f", "toxiproxy"),
                                        ("prometheus-77b4", "prometheus-77b4")])  # un pod che non è dell'app resta col suo nome
def test_il_componente_si_riconosce_dal_nome_del_pod(pod, atteso):
    assert capacita.componente(pod) == atteso


def test_un_gradino_piu_corto_dell_assestamento_e_un_errore(tmp_path):
    scrivi_scalata(tmp_path, [10])
    with pytest.raises(ErroreDati, match="più corto dell'assestamento"):
        capacita.leggi_gradini_misurati(tmp_path, 40, TOLLERANZA, SOGLIA, CODA, FINESTRA_CPU)


def test_client_csv_vuoto_e_un_errore(tmp_path):
    scrivi_scalata(tmp_path, [10])
    (tmp_path / "client.csv").write_text("ts_invio,id,esito,tempo_risposta_s\n", encoding="utf-8")
    with pytest.raises(ErroreDati, match="nessuna richiesta"):
        misura(tmp_path)


def test_da_riga_di_comando_stampa_la_capacita_e_scrive_capacita_json(tmp_path, monkeypatch, capsys):
    pytest.importorskip("yaml")  # il comando legge config/parametri.yaml; nella CI di questo job PyYAML non c'è
    scrivi_scalata(tmp_path, [10, 20, 40], esito=lambda r, k, t: "503" if r == 40 and k % 2 == 0 else "201")
    (tmp_path / "meta.json").write_text(json.dumps({"versione": "V2"}), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["capacita.py", str(tmp_path)])
    capacita.main()
    uscita = capsys.readouterr().out
    assert "scalata V2" in uscita and "capacità     20 ordini/s" in uscita and "cede         40 ordini/s" in uscita
    dati = json.loads((tmp_path / "capacita.json").read_text(encoding="utf-8"))
    assert dati["capacita_ordini_s"] == 20 and dati["primo_gradino_che_cede_ordini_s"] == 40
    assert [g["regge"] for g in dati["gradini"]] == [True, True, False]


def test_da_riga_di_comando_se_cede_il_generatore_non_c_e_capacita_ed_esce_con_codice_1(tmp_path, monkeypatch, capsys):
    pytest.importorskip("yaml")  # il comando legge config/parametri.yaml; nella CI di questo job PyYAML non c'è
    scrivi_scalata(tmp_path, [10, 20, 40], inviati={40: 0.7})
    monkeypatch.setattr("sys.argv", ["capacita.py", str(tmp_path)])
    with pytest.raises(SystemExit, match="scalata da rifare"):
        capacita.main()
    uscita = capsys.readouterr().out
    assert "capacità     non misurata: a 40 ordini/s cede il generatore" in uscita and "20 ordini/s (ultimo" not in uscita
    dati = json.loads((tmp_path / "capacita.json").read_text(encoding="utf-8"))
    assert dati["capacita_ordini_s"] is None and dati["scalata_da_rifare"] is True
    assert dati["primo_gradino_che_cede_ordini_s"] == 40 and dati["chi_cede"].startswith("il generatore")


def test_da_riga_di_comando_una_scalata_con_il_risparmio_energetico_acceso_a_fine_non_vale(tmp_path, monkeypatch, capsys):
    pytest.importorskip("yaml")  # il comando legge config/parametri.yaml; nella CI di questo job PyYAML non c'è
    scrivi_scalata(tmp_path, [10, 20, 40], esito=lambda r, k, t: "503" if r == 40 and k % 2 == 0 else "201")
    (tmp_path / "meta.json").write_text(json.dumps({"versione": "V2", "prova": False, "risparmio_energetico_a_fine": True}),
                                        encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["capacita.py", str(tmp_path)])
    with pytest.raises(SystemExit, match="la scalata non vale: il risparmio energetico"):
        capacita.main()
    uscita = capsys.readouterr().out
    assert "capacità     20 ordini/s" in uscita and "non vale     il risparmio energetico" in uscita
    dati = json.loads((tmp_path / "capacita.json").read_text(encoding="utf-8"))
    assert dati["valida"] is False and dati["capacita_ordini_s"] == 20 and len(dati["problemi"]) == 1


def test_una_crescita_della_coda_tra_il_2_e_il_5_per_cento_fa_cedere_il_gradino(tmp_path):
    # a 50 ordini/s la coda cresce di 1,5 ordini/s: il 3 %, oltre il 2 % (il ritmo inviato sarebbe in tolleranza al 5 %)
    scrivi_scalata(tmp_path, [50])
    scrivi_prometheus(tmp_path, [(t, m, e, 1.5 * t) for t, m, e, v in righe_coda(0, 0, 30)])
    g = misura(tmp_path)[0]
    assert g.coda_ok is False and g.coda_crescita_al_s == pytest.approx(1.5, abs=0.1)
