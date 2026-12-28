"""Prove della piattaforma AWS di run.py (#204), senza cluster e senza AWS.

    pytest -q harness/run
"""
import json
import subprocess

import pytest

import aws
import run


class Finto(aws.AmbienteAWS):
    """kubectl risponde da `risposte`; le chiamate restano in `chiamate`."""

    def __init__(self, risposte=None, **opzioni):
        self.risposte, self.chiamate = risposte or {}, []
        super().__init__(tempo_massimo_kubectl_s=5, **opzioni)

    def kubectl(self, parametri, tempo_massimo_s=None):
        self.chiamate.append(parametri)
        r = self.risposte.get(parametri[1], "")
        if isinstance(r, Exception):
            raise r
        return r


def test_l_ingresso_e_l_indirizzo_dell_alb():
    assert Finto({"ingress": "interno-kintsugi.elb.example"}).ingresso == "http://interno-kintsugi.elb.example"


def test_senza_alb_il_run_non_parte():
    with pytest.raises(RuntimeError, match="make prepara"):
        Finto({"ingress": ""})


def test_in_locale_non_cambia_nulla():
    a = run.crea_ambiente("locale", None, None, 5)
    assert type(a) is run.AmbienteReale
    assert (a.contesto, a.ingresso, a.per_zona, a.argomenti_arresto) == ("kind-kintsugi", "http://localhost:8080", False, ())


@pytest.mark.parametrize("ambiente, atteso", [
    (lambda: run.AmbienteReale(tempo_massimo_kubectl_s=5), "http://localhost:8080/ordini"),
    (lambda: Finto(ingresso="http://alb"), "http://alb/ordini")])
def test_il_carico_va_all_ingresso_dell_ambiente(ambiente, atteso, monkeypatch, tmp_path):
    visti = []
    monkeypatch.setattr(run, "CaricoReale", lambda argomenti, *_: visti.append(argomenti))
    piano = run.Piano("V2", "W1", None, 1, 27.0, None, {"senza_guasti_min": 5}, 99.0, 2.0)
    ambiente().avvia_carico(piano, tmp_path)
    assert visti[0][visti[0].index("--url") + 1] == atteso


def test_il_guasto_passa_dal_pod_e_senza_alb_il_run_va_avanti_con_un_avviso(monkeypatch, tmp_path):
    visti = []
    monkeypatch.setattr(run, "ProcessoReale", lambda argomenti, *_: visti.append(argomenti))
    monkeypatch.setattr(aws.misure, "crea_salute_alb", lambda *_: (_ for _ in ()).throw(RuntimeError("negato a " + "1234" * 3)))
    a = Finto(ingresso="http://alb")
    a.avvia_guasto(run.Piano("V2", "W1", "F1", 1, 27.0, None, {}, 99.0, 2.0), tmp_path, 1000.0)
    assert visti[0][visti[0].index("--shell") + 1] == "pod"
    assert a.note()[1] == ["alb.csv manca: RuntimeError: negato a <account>"]


def test_lo_stato_del_computer_viene_da_proc_e_vale_per_validita(monkeypatch, tmp_path):
    (tmp_path / "meminfo").write_text("MemTotal:  8000000 kB\nSwapTotal: 2048 kB\nSwapFree:  1024 kB\n")
    (tmp_path / "loadavg").write_text("0.10 0.20 0.30 1/200 999\n")
    monkeypatch.setattr(aws, "PROC", tmp_path)
    a = Finto(ingresso="http://alb")
    stato = a.stato_computer()
    assert (stato["swap_usata_mib"], stato["carico_1_5_15_min"], stato["piattaforma"]) == (1.0, [0.1, 0.2, 0.3], "aws")
    assert run.giudica_risparmio(a.risparmio_energetico()) is None
    import validita
    esito = validita.criterio_risparmio_energetico({"computer_all_inizio": stato, "computer_a_fine": stato})
    assert esito.valido and "AWS" in esito.dettaglio


class FintoCampionatore:
    def __init__(self, *_):
        self.errori, self.acceso = [], False

    def avvia(self):
        self.acceso = True

    def ferma(self):
        self.acceso = False


def test_le_misure_finiscono_in_meta_e_quelle_mancate_negli_avvisi(monkeypatch, tmp_path):
    creati = []

    def crea(*_):
        creati.append(FintoCampionatore())
        return creati[-1]
    orologi = iter([{"n1": {"scarto_s": 0.001, "incertezza_s": 0.0002}}, {"n1": {"errore": "chiusa"}}])
    monkeypatch.setattr(aws.misure, "CampionatoreLinux", crea)
    monkeypatch.setattr(aws.misure, "CampionatoreNodi", crea)
    monkeypatch.setattr(aws.misure, "misura_orologi", lambda *_: next(orologi))
    monkeypatch.setattr(run.AmbienteReale, "dopo_il_run", lambda *_: {"validita": 0})
    a = Finto({"nodes": json.dumps({"items": [{"metadata": {"name": "n1", "labels": {}}}]}), "pods": '{"items": []}'}, ingresso="http://alb")
    insieme = a.avvia_campionamento(tmp_path)
    assert all(c.acceso for c in creati)
    creati[1].errori.append("n1: chiusa")
    (tmp_path / "nodi.csv").write_text("ts,nodo,cpu_percentuale,user,sys,steal\nx,n1,10,5,5,0\n")
    insieme.ferma()
    assert not any(c.acceso for c in creati)
    assert a.dopo_il_run(None, tmp_path) == {"validita": 0}
    note, avvisi = a.note()
    assert note["aws"]["cpu_nodi"]["n1"]["cpu_media"] == 10
    assert json.loads((tmp_path / "orologi.json").read_text())["inizio"]["n1"]["scarto_s"] == 0.001
    assert len(avvisi) == 2 and "1 letture non riuscite" in avvisi[0] and "orologi non letti (fine): n1" in avvisi[1]


def test_se_i_nodi_non_si_leggono_il_run_va_avanti(monkeypatch, tmp_path):
    monkeypatch.setattr(aws.misure, "CampionatoreLinux", FintoCampionatore)
    monkeypatch.setattr(aws.misure, "CampionatoreNodi", FintoCampionatore)
    a = Finto({"nodes": subprocess.CalledProcessError(1, "kubectl", stderr="vietato")}, ingresso="http://alb")
    a.avvia_campionamento(tmp_path)
    assert a.avvisi == ["nodi e pod non letti: vietato"]
