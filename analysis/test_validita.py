"""Prove dello script che dice se un run è valido (solo libreria standard, nessun servizio).

    pytest -q analysis

Ogni prova costruisce a mano la cartella di un run, come le scrivono harness/run e harness/esporta, e cambia una cosa:
il criterio che ne dipende deve dire no e gli altri sì. Il run vero, con il Mac caricato di proposito, è nel diario.
"""

import csv
import json
from datetime import datetime, timedelta, timezone

import pytest

import validita
from categorie import ErroreDati

INIZIO = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
DURATA_S = 120
RITMO = 20
PARAMETRI = {"carichi": {"ritmo_tolleranza_percentuale": 5},
             "capacita": {"soglia_cpu_computer_percentuale": 70, "cpu_finestra_s": 10},
             "run": {"host_buco_massimo_s": 5}}
PODS_API = ["api-aaa", "api-bbb", "api-ccc"]


def quando(secondi):
    return (INIZIO + timedelta(seconds=secondi)).isoformat(timespec="milliseconds")


def scrivi_csv(percorso, colonne, righe):
    with open(percorso, "w", newline="", encoding="utf-8") as f:
        s = csv.writer(f)
        s.writerow(colonne)
        s.writerows(righe)


def run_buono(cartella, buchi_client=(), cpu=lambda t: 30.0, buchi_host=(), host_da=-3.0, host_fino=DURATA_S + 3.0,
              serie_extra=(), eventi_extra=(), bersagli=None, riavvii=None, meta=True, risparmio=(False, False)):
    """Un run di 2 minuti a 20 richieste al secondo, tutto in ordine. `buchi_*` sono coppie (da, a) in secondi dall'inizio."""
    invii = [k / RITMO for k in range(DURATA_S * RITMO)]
    invii = [t for t in invii if not any(da <= t < a for da, a in buchi_client)]
    scrivi_csv(cartella / "client.csv", ["ts_invio", "id", "esito", "tempo_risposta_s"],
               [[quando(t), f"id{k}", "201", "0.01"] for k, t in enumerate(invii)])
    (cartella / "carico.json").write_text(json.dumps(
        {"profilo": "costante", "tratti": [{"inizio_s": 0, "fine_s": DURATA_S, "ritmo": RITMO}]}))
    campioni, t = [], host_da
    while t <= host_fino:
        if not any(da <= t < a for da, a in buchi_host):
            campioni.append([quando(t), cpu(t), 20.0, 10.0])
        t += 1.3
    scrivi_csv(cartella / "host.csv", ["ts", "cpu_percentuale", "user", "sys"], campioni)
    righe = []
    for istante in range(-10, DURATA_S + 11, 5):
        for pod in PODS_API:
            volte = (riavvii or {}).get(pod, lambda s: 0)(istante)
            righe.append([quando(istante), validita.RIAVVII, f"container=api;job=kube-state-metrics;namespace=default;pod={pod}", volte])
        righe.append([quando(istante), validita.RIAVVII, "container=postgres;namespace=default;pod=db-xyz", 0])
    righe += [list(r) for r in serie_extra]
    scrivi_csv(cartella / "prometheus.csv", ["ts", "metrica", "etichette", "valore"], righe)
    eventi = [[quando(-5), "Normal", "Started", "Pod/api-aaa", "Started container api", 1, quando(-5)],
              [quando(-4), "Normal", "Ready", "Pod/api-aaa", "", 1, quando(-4)]] + [list(e) for e in eventi_extra]
    scrivi_csv(cartella / "events.csv", ["ts", "tipo", "motivo", "oggetto", "messaggio", "volte", "ts_primo"], eventi)
    if bersagli:
        (cartella / "guasto.json").write_text(json.dumps({"guasto": "F1", "bersagli": [{"pod": p} for p in bersagli]}))
    if meta:
        (cartella / "meta.json").write_text(json.dumps(
            {"run_id": "prova", "stato": "completato", "reset": {"durata_s": 17.2, "problemi": []},
             "computer_all_inizio": {"swap_usata_mib": 1024.0, "risparmio_energetico": risparmio[0]},
             "computer_a_fine": {"swap_usata_mib": 1100.0, "risparmio_energetico": risparmio[1]}, "criteri_di_validita": None}))
    return cartella


def valuta(cartella):
    return validita.valuta(cartella, PARAMETRI)


def esiti(risultato):
    return {nome: c["valido"] for nome, c in risultato["criteri"].items()}


def solo_questo_fallisce(risultato, nome):
    atteso = {n: n != nome for n in validita.CRITERI}
    assert esiti(risultato) == atteso, risultato["motivi"]
    assert risultato["valido"] is False and len(risultato["motivi"]) == 1 and risultato["motivi"][0].startswith(f"{nome}:")


def test_un_run_in_ordine_e_valido_per_tutti_i_criteri(tmp_path):
    risultato = valuta(run_buono(tmp_path))
    assert risultato["valido"] is True and risultato["motivi"] == []
    assert set(risultato["criteri"]) == set(validita.CRITERI) and all(esiti(risultato).values())
    assert risultato["soglie"]["soglia_cpu_computer_percentuale"] == 70


# --- ritmo -------------------------------------------------------------------------------------------------------

def test_un_ritmo_fuori_tolleranza_e_riconosciuto(tmp_path):
    # un generatore a modello chiuso che si ferma 10 s mentre aspetta le risposte durante il guasto
    risultato = valuta(run_buono(tmp_path, buchi_client=[(50, 60)]))
    solo_questo_fallisce(risultato, "ritmo")
    assert "finestre" in risultato["criteri"]["ritmo"]["dettaglio"]


def test_un_ritmo_dentro_la_tolleranza_non_scatta(tmp_path):
    # 0,25 secondi senza invii in un run di 2 minuti: 5 richieste in meno su 2400
    risultato = valuta(run_buono(tmp_path, buchi_client=[(50, 50.25)]))
    assert risultato["criteri"]["ritmo"]["valido"], risultato["criteri"]["ritmo"]["dettaglio"]


def test_senza_carico_json_il_ritmo_non_si_controlla_e_il_run_non_vale(tmp_path):
    run_buono(tmp_path)
    (tmp_path / "carico.json").unlink()
    risultato = valuta(tmp_path)
    assert risultato["criteri"]["ritmo"]["valido"] is False and "carico.json" in risultato["criteri"]["ritmo"]["dettaglio"]


def test_richieste_dopo_la_fine_del_profilo_non_fanno_cadere_lo_script(tmp_path):
    # Il caso della #149: il client invia oltre la fine del profilo e la finestra attesa è vuota
    run_buono(tmp_path)
    (tmp_path / "carico.json").write_text(json.dumps(
        {"profilo": "w2", "tratti": [{"inizio_s": 0, "fine_s": 60, "ritmo": RITMO}]}))
    risultato = valuta(tmp_path)  # non solleva
    assert risultato["criteri"]["ritmo"]["valido"] is False


# --- CPU ---------------------------------------------------------------------------------------------------------

def test_una_cpu_alta_per_qualche_secondo_di_fila_e_riconosciuta(tmp_path):
    risultato = valuta(run_buono(tmp_path, cpu=lambda t: 85.0 if 40 <= t < 60 else 30.0))
    solo_questo_fallisce(risultato, "cpu")
    assert "85" in risultato["criteri"]["cpu"]["dettaglio"] and "70" in risultato["criteri"]["cpu"]["dettaglio"]


def test_un_picco_di_un_secondo_non_conta(tmp_path):
    # un'altra applicazione che si sveglia: la media su 10 s resta sotto la soglia
    risultato = valuta(run_buono(tmp_path, cpu=lambda t: 95.0 if 40 <= t < 41 else 30.0))
    assert risultato["criteri"]["cpu"]["valido"], risultato["criteri"]["cpu"]["dettaglio"]


def test_la_cpu_alla_soglia_non_vale(tmp_path):
    # D0022: un run che la raggiunge non misura più la versione
    risultato = valuta(run_buono(tmp_path, cpu=lambda t: 70.0))
    assert risultato["criteri"]["cpu"]["valido"] is False


def test_la_cpu_fuori_dall_intervallo_del_carico_non_conta(tmp_path):
    # il reset e l'esportazione, prima e dopo il carico, non fanno parte del run misurato
    risultato = valuta(run_buono(tmp_path, cpu=lambda t: 95.0 if t < 0 or t > DURATA_S else 30.0))
    assert risultato["criteri"]["cpu"]["valido"], risultato["criteri"]["cpu"]["dettaglio"]


def test_senza_host_csv_la_cpu_non_si_controlla_e_il_run_non_vale(tmp_path):
    run_buono(tmp_path)
    (tmp_path / "host.csv").unlink()
    risultato = valuta(tmp_path)
    assert esiti(risultato)["cpu"] is False and esiti(risultato)["stop_del_mac"] is False
    assert "host.csv" in risultato["criteri"]["stop_del_mac"]["dettaglio"]


# --- stop del Mac ------------------------------------------------------------------------------------------------

def test_un_buco_nel_campionamento_e_uno_stop_del_mac(tmp_path):
    # il Mac va in stop 40 s: il campionamento si ferma con lui (e al risveglio l'orologio di Docker viene corretto)
    risultato = valuta(run_buono(tmp_path, buchi_host=[(50, 90)]))
    solo_questo_fallisce(risultato, "stop_del_mac")
    assert "non è stato campionato per 4" in risultato["criteri"]["stop_del_mac"]["dettaglio"]  # 40 s di stop più i due intervalli ai lati


def test_un_campionamento_che_si_ferma_prima_della_fine_non_vale(tmp_path):
    risultato = valuta(run_buono(tmp_path, host_fino=DURATA_S - 30))
    assert esiti(risultato)["stop_del_mac"] is False


def test_un_campionamento_che_parte_in_ritardo_non_vale(tmp_path):
    risultato = valuta(run_buono(tmp_path, host_da=20.0))
    assert esiti(risultato)["stop_del_mac"] is False


def test_il_campionamento_regolare_non_ha_buchi(tmp_path):
    risultato = valuta(run_buono(tmp_path))
    assert risultato["criteri"]["stop_del_mac"]["valido"], risultato["criteri"]["stop_del_mac"]["dettaglio"]


def test_i_buchi_si_contano_con_il_massimo_dei_parametri():
    host = [(t, 30.0) for t in (0, 1.3, 2.6, 10.0, 11.3)]  # un buco di 7,4 s
    assert validita.buchi_di_campionamento(host, 0, 11.3, 5) == [(2.6, 10.0)]
    assert validita.buchi_di_campionamento(host, 0, 11.3, 8) == []


# --- memoria ------------------------------------------------------------------------------------------------------

def test_un_pod_terminato_per_memoria_esaurita_e_riconosciuto(tmp_path):
    ultimo = [[quando(t), validita.ULTIMO_ARRESTO, "container=worker;namespace=default;pod=worker-zzz;reason=OOMKilled", 1]
              for t in (70, 75, 80)]
    risultato = valuta(run_buono(tmp_path, serie_extra=ultimo))
    solo_questo_fallisce(risultato, "memoria")
    assert "worker-zzz" in risultato["criteri"]["memoria"]["dettaglio"] and "OOMKilled" in risultato["criteri"]["memoria"]["dettaglio"]


def test_un_arresto_per_un_altro_motivo_non_e_un_problema_di_memoria(tmp_path):
    # SIGKILL del guasto F1: kube-state-metrics dice «Error», non «OOMKilled»
    ultimo = [[quando(t), validita.ULTIMO_ARRESTO, "container=api;namespace=default;pod=api-aaa;reason=Error", 1] for t in (70, 75)]
    assert valuta(run_buono(tmp_path, serie_extra=ultimo))["criteri"]["memoria"]["valido"]


@pytest.mark.parametrize("motivo", ["OOMKilling", "SystemOOM", "Evicted", "NodeHasInsufficientMemory", "NodeNotReady"])
def test_gli_eventi_di_memoria_finita_o_nodo_caduto_sono_riconosciuti(tmp_path, motivo):
    evento = [quando(60), "Warning", motivo, "Node/kintsugi-worker", "Memory cgroup out of memory", 1, quando(60)]
    risultato = valuta(run_buono(tmp_path, eventi_extra=[evento]))
    solo_questo_fallisce(risultato, "memoria")
    assert motivo in risultato["criteri"]["memoria"]["dettaglio"]


def test_un_container_uscito_con_137_negli_eventi_e_riconosciuto(tmp_path):
    evento = [quando(60), "Warning", "BackOff", "Pod/worker-zzz", "container exited with exit code 137", 1, quando(60)]
    solo_questo_fallisce(valuta(run_buono(tmp_path, eventi_extra=[evento])), "memoria")


def test_un_numero_137_dentro_un_indirizzo_non_e_un_codice_di_uscita(tmp_path):
    evento = [quando(60), "Warning", "Unhealthy", "Pod/api-aaa", "Readiness probe failed: Get http://10.244.1.137:8000/readyz", 1, quando(60)]
    assert valuta(run_buono(tmp_path, eventi_extra=[evento]))["criteri"]["memoria"]["valido"]


def test_gli_eventi_del_reset_prima_del_carico_non_contano(tmp_path):
    # l'esportazione prende anche i 5 minuti prima del run: un OOMKilling del run precedente non è di questo
    evento = [quando(-120), "Warning", "OOMKilling", "Node/kintsugi-worker", "Memory cgroup out of memory", 1, quando(-120)]
    assert valuta(run_buono(tmp_path, eventi_extra=[evento]))["criteri"]["memoria"]["valido"]


def test_senza_prometheus_o_eventi_la_memoria_non_si_controlla_e_il_run_non_vale(tmp_path):
    run_buono(tmp_path)
    (tmp_path / "events.csv").unlink()
    risultato = valuta(tmp_path)
    assert esiti(risultato)["memoria"] is False and "events.csv" in risultato["criteri"]["memoria"]["dettaglio"]
    run_buono(tmp_path)
    (tmp_path / "prometheus.csv").unlink()
    risultato = valuta(tmp_path)
    assert esiti(risultato)["memoria"] is False and esiti(risultato)["riavvii_api"] is False


# --- reset ---------------------------------------------------------------------------------------------------------

def test_un_reset_con_problemi_e_riconosciuto(tmp_path):
    run_buono(tmp_path)
    meta = json.loads((tmp_path / "meta.json").read_text())
    meta["reset"] = {"durata_s": 30.0, "problemi": ["api-aaa ha 1 riavvii, ne servono 0"]}
    (tmp_path / "meta.json").write_text(json.dumps(meta))
    risultato = valuta(tmp_path)
    solo_questo_fallisce(risultato, "reset")
    assert "api-aaa" in risultato["criteri"]["reset"]["dettaglio"]


@pytest.mark.parametrize("meta", [None, {}, {"reset": None}])
def test_senza_l_esito_del_reset_il_run_non_vale(tmp_path, meta):
    run_buono(tmp_path, meta=False)
    if meta is not None:
        (tmp_path / "meta.json").write_text(json.dumps(meta))
    assert valuta(tmp_path)["criteri"]["reset"]["valido"] is False


# --- risparmio energetico del Mac --------------------------------------------------------------------------------

@pytest.mark.parametrize("risparmio, quando", [((True, False), "all'inizio"), ((False, True), "alla fine"),
                                                ((True, True), "all'inizio e alla fine")])
def test_il_risparmio_energetico_acceso_all_inizio_o_alla_fine_del_carico_e_riconosciuto(tmp_path, risparmio, quando):
    risultato = valuta(run_buono(tmp_path, risparmio=risparmio))
    solo_questo_fallisce(risultato, "risparmio_energetico")
    assert f"acceso {quando} del carico" in risultato["criteri"]["risparmio_energetico"]["dettaglio"]


@pytest.mark.parametrize("risparmio", [(None, False), (False, None)])
def test_se_pmset_non_ha_risposto_il_risparmio_energetico_non_si_sa_e_il_run_non_vale(tmp_path, risparmio):
    risultato = valuta(run_buono(tmp_path, risparmio=risparmio))
    solo_questo_fallisce(risultato, "risparmio_energetico")
    assert "non dice se" in risultato["criteri"]["risparmio_energetico"]["dettaglio"]


def test_un_meta_json_di_prima_senza_lo_stato_del_mac_non_vale(tmp_path):
    run_buono(tmp_path)
    meta = json.loads((tmp_path / "meta.json").read_text())
    del meta["computer_all_inizio"], meta["computer_a_fine"]
    (tmp_path / "meta.json").write_text(json.dumps(meta))
    solo_questo_fallisce(valuta(tmp_path), "risparmio_energetico")


# --- riavvii dell'API (D0024) -------------------------------------------------------------------------------------

def test_una_copia_dell_api_riavviata_senza_essere_il_bersaglio_e_riconosciuta(tmp_path):
    # guasto F4 (database fermo): nessuna copia dell'API è il bersaglio, ma la liveness ne riavvia una
    risultato = valuta(run_buono(tmp_path, riavvii={"api-bbb": lambda t: 1 if t >= 70 else 0}))
    solo_questo_fallisce(risultato, "riavvii_api")
    assert "api-bbb 1" in risultato["criteri"]["riavvii_api"]["dettaglio"]


def test_il_riavvio_del_bersaglio_del_guasto_non_conta(tmp_path):
    # guasto F1: il SIGKILL a api-aaa la fa ripartire, ed è il guasto
    risultato = valuta(run_buono(tmp_path, bersagli=["api-aaa"], riavvii={"api-aaa": lambda t: 1 if t >= 60 else 0}))
    assert risultato["criteri"]["riavvii_api"]["valido"], risultato["criteri"]["riavvii_api"]["dettaglio"]
    assert "api-aaa" in risultato["criteri"]["riavvii_api"]["dettaglio"]


def test_un_altro_riavvio_oltre_a_quello_del_bersaglio_conta(tmp_path):
    risultato = valuta(run_buono(tmp_path, bersagli=["api-aaa"], riavvii={"api-aaa": lambda t: 1 if t >= 60 else 0,
                                                                          "api-ccc": lambda t: 1 if t >= 90 else 0}))
    assert risultato["criteri"]["riavvii_api"]["valido"] is False and "api-ccc" in risultato["criteri"]["riavvii_api"]["dettaglio"]


def test_il_database_riavviato_dal_guasto_non_e_un_riavvio_dell_api(tmp_path):
    serie = [[quando(t), validita.RIAVVII, "container=postgres;namespace=default;pod=db-xyz", 1 if t >= 70 else 0] for t in range(-10, 130, 5)]
    assert valuta(run_buono(tmp_path, serie_extra=serie))["criteri"]["riavvii_api"]["valido"]


def test_i_pod_di_prima_del_reset_non_sono_copie_del_run(tmp_path):
    # il contatore di un pod sparito prima del carico (le copie vecchie, cancellate dal reset) non si guarda
    vecchio = [[quando(t), validita.RIAVVII, "container=api;namespace=default;pod=api-vecchia", 1 if t >= -20 else 0] for t in range(-40, -5, 5)]
    risultato = valuta(run_buono(tmp_path, serie_extra=vecchio))
    assert risultato["criteri"]["riavvii_api"]["valido"] and "3 copie" in risultato["criteri"]["riavvii_api"]["dettaglio"]


def test_una_copia_nata_dopo_il_carico_non_si_giudica(tmp_path):
    # Revisione della #153: l'esportazione prende Prometheus fino a 60 s dopo l'ultima richiesta. Una copia nata lì
    # (qui 30 s dopo la fine) non ha campioni durante il carico: prima validita.py cadeva con IndexError
    nuova = [[quando(DURATA_S + s), validita.RIAVVII, "container=api;namespace=default;pod=api-nuova", 0] for s in (30, 45)]
    risultato = valuta(run_buono(tmp_path, serie_extra=nuova))
    assert risultato["criteri"]["riavvii_api"]["valido"] and "3 copie" in risultato["criteri"]["riavvii_api"]["dettaglio"]


def test_un_riavvio_prima_del_carico_non_conta(tmp_path):
    # il contatore è già a 1 al primo campione dell'intervallo e non cresce: non è di questo run
    risultato = valuta(run_buono(tmp_path, riavvii={"api-bbb": lambda t: 1}))
    assert risultato["criteri"]["riavvii_api"]["valido"]


# --- esito in meta.json e da riga di comando --------------------------------------------------------------------------

def lancia(monkeypatch, cartella):
    monkeypatch.setattr(validita, "leggi_parametri", lambda: PARAMETRI)
    with pytest.raises(SystemExit) as uscita:
        validita.main([str(cartella)])
    return uscita.value.code


def test_l_esito_va_in_meta_json_senza_toccare_il_resto(tmp_path, monkeypatch, capsys):
    run_buono(tmp_path)
    assert lancia(monkeypatch, tmp_path) == 0
    meta = json.loads((tmp_path / "meta.json").read_text())
    assert meta["run_id"] == "prova" and meta["stato"] == "completato" and meta["reset"]["durata_s"] == 17.2
    assert meta["criteri_di_validita"]["valido"] is True and set(meta["criteri_di_validita"]["criteri"]) == set(validita.CRITERI)
    uscita = capsys.readouterr().out
    assert "run valido" in uscita and all(nome in uscita for nome in validita.CRITERI)


def test_con_un_criterio_che_fallisce_il_codice_di_uscita_e_1_e_meta_dice_perche(tmp_path, monkeypatch, capsys):
    run_buono(tmp_path, cpu=lambda t: 90.0)
    assert lancia(monkeypatch, tmp_path) == 1
    c = json.loads((tmp_path / "meta.json").read_text())["criteri_di_validita"]
    assert c["valido"] is False and c["criteri"]["cpu"]["valido"] is False and c["motivi"][0].startswith("cpu:")
    assert "NON valido" in capsys.readouterr().out


def test_rilanciare_lo_script_sostituisce_l_esito_precedente(tmp_path, monkeypatch):
    run_buono(tmp_path, cpu=lambda t: 90.0)
    lancia(monkeypatch, tmp_path)
    run_buono(tmp_path, cpu=lambda t: 30.0, meta=False)  # stesso meta.json, host.csv sistemato a mano
    assert lancia(monkeypatch, tmp_path) == 0
    assert json.loads((tmp_path / "meta.json").read_text())["criteri_di_validita"]["valido"] is True


def test_senza_meta_json_l_esito_si_stampa_ma_non_si_scrive(tmp_path, monkeypatch, capsys):
    run_buono(tmp_path, meta=False)
    assert lancia(monkeypatch, tmp_path) == 1  # il reset non si può controllare
    assert not (tmp_path / "meta.json").exists() and "l'esito non è stato scritto" in capsys.readouterr().out


def test_senza_client_csv_tutto_cio_che_dipende_dall_intervallo_non_vale(tmp_path):
    run_buono(tmp_path)
    (tmp_path / "client.csv").unlink()
    risultato = valuta(tmp_path)
    assert esiti(risultato) == {"reset": True, "ritmo": False, "cpu": False, "memoria": False, "stop_del_mac": False, "riavvii_api": False,
                                "risparmio_energetico": True}


def test_una_cartella_che_non_c_e_e_un_errore(tmp_path, monkeypatch):
    monkeypatch.setattr(validita, "leggi_parametri", lambda: PARAMETRI)
    with pytest.raises(SystemExit, match="non è una cartella"):
        validita.main([str(tmp_path / "non-c-e")])


def test_un_parametro_che_manca_e_un_errore():
    with pytest.raises(ErroreDati, match="host_buco_massimo_s"):
        validita.soglie_da({"carichi": {"ritmo_tolleranza_percentuale": 5},
                            "capacita": {"soglia_cpu_computer_percentuale": 70, "cpu_finestra_s": 10}, "run": {}})


def test_i_parametri_veri_ci_sono_tutti():
    yaml = pytest.importorskip("yaml")
    from pathlib import Path
    with open(Path(__file__).resolve().parents[1] / "config" / "parametri.yaml", encoding="utf-8") as f:
        soglie = validita.soglie_da(yaml.safe_load(f))
    assert soglie.soglia_cpu == 70 and soglie.buco_massimo_s > 1.5  # il buco più grande visto è 1,5 s
