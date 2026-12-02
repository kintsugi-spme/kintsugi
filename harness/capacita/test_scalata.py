"""Prove dello script della scalata senza cluster, JMeter e Mac (le parti che non toccano il mondo).

    pytest -q harness/capacita
"""

import json
import subprocess
import time

import pytest

import scalata

TOP = """Processes: 512 total, 3 running, 509 sleeping, 2870 threads
Load Avg: 2.11, 2.30, 2.40  CPU usage: 14.14% user, 10.77% sys, 75.8% idle  SharedLibs: 1G resident
CPU usage: 5.20% user, 3.1% sys, 91.7% idle
"""


def pod(nome, app, versione="v3", pronto=True, riavvii=0, fase="Running", in_chiusura=False):
    metadati = {"name": nome, "labels": {"app": app, "kintsugi/versione": versione}}
    if in_chiusura:
        metadati["deletionTimestamp"] = "2026-11-30T10:00:00Z"
    return {"metadata": metadati, "status": {"phase": fase, "conditions": [{"type": "Ready", "status": "True" if pronto else "False"}],
                                             "containerStatuses": [{"restartCount": riavvii}]}}


def test_la_cpu_si_legge_dall_ultima_riga_di_top_e_l_occupata_e_cento_meno_idle():
    assert scalata.uso_cpu(TOP) == (5.2, 3.1, 8.3)


def test_senza_riga_cpu_non_c_e_un_valore():
    assert scalata.uso_cpu("niente da vedere") is None


@pytest.mark.parametrize("uscita,atteso", [("Now drawing from 'AC Power'\n -InternalBattery-0 74%", "rete"),
                                           ("Now drawing from 'Battery Power'\n", "batteria"), ("", "sconosciuta")])
def test_l_alimentazione_si_legge_da_pmset(uscita, atteso):
    assert scalata.alimentazione(uscita) == atteso


@pytest.mark.parametrize("uscita,atteso", [("System-wide power settings:\n sleep 1\n lowpowermode         1\n", True),
                                           (" lowpowermode         0\n", False), ("sleep 1\n", False)])
def test_il_risparmio_energetico_si_legge_da_pmset(uscita, atteso):
    assert scalata.risparmio_energetico(uscita) is atteso


@pytest.mark.parametrize("uscita,atteso", [("Now drawing from 'Battery Power'\n -InternalBattery-0 (id=2306)\t63%; discharging; 16:57 remaining", 63),
                                           ("Now drawing from 'AC Power'\n -InternalBattery-0\t100%; charged", 100),
                                           ("Now drawing from 'AC Power'\n", None)])
def test_la_carica_della_batteria_si_legge_da_pmset(uscita, atteso):
    assert scalata.carica_batteria(uscita) == atteso


def test_la_versione_accesa_si_legge_dall_etichetta_dei_pod_dell_api():
    pods = {"items": [pod("api-a", "api", "v2"), pod("api-b", "api", "v2"), pod("db-x", "db", "v2")]}
    assert scalata.versioni_accese(pods) == {"V2"}


def test_una_versione_appena_creata_e_pronta_non_ha_problemi():
    pods = {"items": [pod("api-a", "api"), pod("worker-a", "worker"), pod("db-x", "db"), pod("coda-x", "coda")]}
    assert scalata.controlla_versione(pods, "V3") == []


def test_una_versione_diversa_da_quella_chiesta_non_parte_e_dice_come_cambiarla():
    problemi = scalata.controlla_versione({"items": [pod("api-a", "api", "v2")]}, "V3")
    assert len(problemi) == 1 and "è accesa V2, non V3" in problemi[0] and "make v3" in problemi[0]


def test_nessuna_versione_accesa_non_parte():
    assert "nessuna" in scalata.controlla_versione({"items": []}, "V1")[0]


def test_un_pod_riavviato_o_non_pronto_o_in_chiusura_non_parte():
    pods = {"items": [pod("api-a", "api", riavvii=2), pod("api-b", "api", pronto=False), pod("api-c", "api", in_chiusura=True)]}
    problemi = scalata.controlla_versione(pods, "V3")
    assert any("2 riavvii" in p for p in problemi) and any("api-b non è pronto" in p for p in problemi) \
        and any("api-c è ancora in chiusura" in p for p in problemi)


def test_un_lavoro_finito_non_conta_come_pod_non_pronto():
    pods = {"items": [pod("api-a", "api", "v4a"), pod("db-1-initdb", "db", "v4a", pronto=False, fase="Succeeded")]}
    assert scalata.controlla_versione(pods, "V4A") == []


class Orologio:
    """Un orologio finto: `dormi` lo fa avanzare, così la prova non aspetta davvero."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def dormi(self, secondi):
        self.t += secondi


def test_l_attesa_finisce_dopo_i_primi_ordini_accettati_di_fila():
    orologio, esiti = Orologio(), iter([False] * 10 + [True] * 3)
    attesa = scalata.attesa_servizio(lambda: next(esiti), consecutivi=3, pausa_s=1, orologio=orologio, dormi=orologio.dormi)
    assert attesa == 13


def test_un_ordine_respinto_azzera_il_conto_di_quelli_di_fila():
    orologio, esiti = Orologio(), iter([True, True, False, True, True, True])
    assert scalata.attesa_servizio(lambda: next(esiti), consecutivi=3, pausa_s=1, orologio=orologio, dormi=orologio.dormi) == 6


def test_un_api_che_non_risponde_mai_da_errore_dopo_il_tempo_massimo():
    orologio = Orologio()
    with pytest.raises(scalata.ErroreScalata, match="non accetta 3 ordini di fila entro 5 s"):
        scalata.attesa_servizio(lambda: False, consecutivi=3, massimo_s=5, pausa_s=1, orologio=orologio, dormi=orologio.dormi)


def test_i_pod_in_chiusura_si_aspettano_e_poi_la_scalata_parte():
    orologio = Orologio()
    prima = {"items": [pod("api-a", "api", "v2", in_chiusura=True), pod("api-b", "api", "v2")]}
    dopo = {"items": [pod("api-b", "api", "v2")]}
    risposte = iter([prima, prima, dopo])
    kubectl = lambda argomenti: json.dumps(next(risposte))  # noqa: E731
    scalata.controlla_partenza(kubectl, "V2", orologio=orologio, dormi=orologio.dormi)
    assert orologio.t == 6  # due attese da 3 s


def test_se_i_pod_non_finiscono_di_chiudersi_dopo_il_tempo_massimo_e_un_errore():
    orologio = Orologio()
    kubectl = lambda argomenti: json.dumps({"items": [pod("api-a", "api", in_chiusura=True)]})  # noqa: E731
    with pytest.raises(scalata.ErroreScalata, match="api-a è ancora in chiusura"):
        scalata.controlla_partenza(kubectl, "V3", massimo_s=10, orologio=orologio, dormi=orologio.dormi)


def test_un_problema_che_non_passa_da_solo_non_si_aspetta():
    orologio = Orologio()
    kubectl = lambda argomenti: json.dumps({"items": [pod("api-a", "api", riavvii=2)]})  # noqa: E731
    with pytest.raises(scalata.ErroreScalata, match="2 riavvii"):
        scalata.controlla_partenza(kubectl, "V3", orologio=orologio, dormi=orologio.dormi)
    assert orologio.t == 0


@pytest.mark.parametrize("computer, messaggio", [
    ({"risparmio_energetico": True, "alimentazione": "rete", "batteria_percentuale": 100}, "risparmio energetico"),
    ({"risparmio_energetico": False, "alimentazione": "batteria", "batteria_percentuale": 10}, "a batteria"),
])
def test_se_il_mac_non_va_bene_la_scalata_non_parte_e_non_lascia_una_cartella_vuota(tmp_path, monkeypatch, computer, messaggio):
    monkeypatch.setattr(scalata, "RADICE", tmp_path)
    monkeypatch.setattr(scalata, "leggi_parametri", lambda: {"run": {"tempo_massimo_kubectl_s": 1}})
    monkeypatch.setattr(scalata.esporta, "crea_kubectl", lambda contesto, tempo: None)
    monkeypatch.setattr(scalata, "controlla_partenza", lambda kubectl, versione: None)
    monkeypatch.setattr(scalata, "info_computer", lambda: computer)
    monkeypatch.setattr("sys.argv", ["scalata.py", "--versione", "V2", "--gradini", "10,20"])
    with pytest.raises(SystemExit, match=messaggio):
        scalata.main()
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize("risposta", ["errore", "senza riga"])
def test_se_top_non_da_un_valore_il_campionatore_aspetta_invece_di_rilanciarlo_di_continuo(tmp_path, monkeypatch, risposta):
    chiamate = []

    def top(*argomenti, **opzioni):
        chiamate.append(time.monotonic())
        if risposta == "errore":
            raise OSError("top non c'è")
        return subprocess.CompletedProcess(argomenti, 0, stdout="Processes: 512 total\n", stderr="")

    monkeypatch.setattr(scalata.subprocess, "run", top)
    campionatore = scalata.Campionatore(tmp_path / "host.csv")
    campionatore.avvia()
    time.sleep(0.5)
    campionatore.ferma()
    assert len(chiamate) <= 2 and campionatore.campioni == 0  # senza la pausa sarebbero migliaia in mezzo secondo
    assert (tmp_path / "host.csv").read_text(encoding="utf-8") == "ts,cpu_percentuale,user,sys\n"
