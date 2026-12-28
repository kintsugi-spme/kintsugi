"""Prove delle misure sui nodi di AWS (#204), senza cluster e senza AWS.

    pytest -q harness/nodi
"""
import csv
import io
import threading

import pytest

import nodi


def test_l_uso_della_cpu_conta_come_occupata_anche_quella_tolta_da_aws():
    prima = nodi.leggi_stat("cpu  100 0 50 800 50 0 0 0 0 0")
    dopo = nodi.leggi_stat("cpu  130 10 60 840 60 5 5 40 0 0")
    # 140 centesimi: 40 user e nice, 20 sys e interruzioni, 50 fermi, 40 tolti (40/150)
    occupata, user, sys_, steal = nodi.uso(prima, dopo)
    assert (user, sys_, steal) == (26.67, 13.33, 26.67)
    assert occupata == pytest.approx(66.67)


def test_due_letture_uguali_non_danno_un_valore():
    letta = nodi.leggi_stat("cpu  1 1 1 1 1 1 1 1 0 0")
    assert nodi.uso(letta, letta) is None
    with pytest.raises(ValueError):
        nodi.leggi_stat("cpu0 1 2")


def test_il_campionatore_linux_scrive_le_colonne_di_host_csv(tmp_path):
    stat = tmp_path / "stat"
    stat.write_text("cpu  0 0 0 0 0 0 0 0 0 0\ncpu0 1\n")
    c = nodi.CampionatoreLinux(tmp_path / "host.csv", stat)
    c.passo()
    stat.write_text("cpu  30 0 10 60 0 0 0 0 0 0\n")
    c.passo()
    c.chiudi()
    righe = list(csv.DictReader(open(tmp_path / "host.csv", encoding="utf-8")))
    assert len(righe) == 1 and list(righe[0]) == ["ts", "cpu_percentuale", "user", "sys", "steal"]
    assert float(righe[0]["cpu_percentuale"]) == 40


class FintaShell:
    def __init__(self, righe):
        self.righe, self.chiusa = list(righe), False

    def comando(self, riga):
        if riga == "echo pronto":
            return "pronto"
        r = self.righe.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def chiudi(self):
        self.chiusa = True


def test_una_shell_che_si_chiude_si_riapre_e_gli_altri_nodi_non_perdono_campioni(tmp_path):
    aperte = []
    copioni = {"a": [["cpu  0 0 0 0 0 0 0 0", nodi.ErroreGuasto("chiusa")], ["cpu  0 0 0 0 0 0 0 0", "cpu  50 0 0 50 0 0 0 0"]],
               "b": [["cpu  0 0 0 0 0 0 0 0", "cpu  10 0 0 90 0 0 0 0", "cpu  20 0 0 180 0 0 0 0", "cpu  30 0 0 270 0 0 0 0"]]}

    def apri(nodo):
        shell = FintaShell(copioni[nodo].pop(0))
        aperte.append((nodo, shell))
        return shell

    c = nodi.CampionatoreNodi(tmp_path / "nodi.csv", ["a", "b"], apri)
    c.passo()
    with pytest.raises(nodi.ErroreGuasto):
        c.passo()
    c.passo()
    c.passo()
    c.chiudi()
    assert [n for n, _ in aperte] == ["a", "b", "a"] and all(s.chiusa for _, s in aperte)
    r = nodi.riassunto_cpu(tmp_path / "nodi.csv")
    assert (r["a"]["campioni"], r["a"]["cpu_media"]) == (1, 50)
    assert (r["b"]["campioni"], r["b"]["cpu_media"], r["b"]["steal_massima"]) == (3, 10, 0)


def test_un_errore_non_ferma_il_campionamento_ma_si_vede_senza_l_account():
    fatti = threading.Event()

    class Rotto(nodi.InSottofondo):
        volte = 0

        def passo(self):
            self.volte += 1
            if self.volte == 3:
                fatti.set()
            raise RuntimeError("negato a arn:aws:sts::" + "1234" * 3 + ":x")

    r = Rotto(0.001)
    r.avvia()
    assert fatti.wait(5)
    r.ferma()
    assert len(r.errori) >= 3 and r.errori[0] == "RuntimeError: negato a arn:aws:sts::<account>:x"


def test_lo_scarto_dell_orologio_viene_dalla_lettura_piu_rapida():
    # nodo avanti di 0,5 s; la seconda lettura dura 0,01 s, le altre 0,2 s
    istanti = iter([100.0, 100.2, 200.0, 200.01, 300.0, 300.2])
    shell = FintaShell(["100.7", "200.505", "300.7"])
    esito = nodi.misura_orologio(shell, lambda: next(istanti), 3)
    assert esito == {"scarto_s": 0.5, "incertezza_s": 0.005}


def test_un_orologio_che_non_si_legge_resta_nell_elenco_con_l_errore():
    def apri(nodo):
        raise nodi.ErroreGuasto(f"niente pod su {nodo}")
    assert nodi.misura_orologi(["a"], apri) == {"a": {"errore": "niente pod su a"}}


def test_nodi_e_pod_hanno_zona_e_macchina_ma_non_l_indirizzo_dell_immagine():
    n = nodi.descrivi_nodi({"items": [{"metadata": {"name": "ip-1", "labels": {
        nodi.RUOLO: "dati", nodi.ZONA: "eu-north-1a", nodi.TIPO: "m7i-flex.large"}}}]})
    p = nodi.descrivi_pod({"items": [{"metadata": {"name": "db-1"}, "spec": {"nodeName": "ip-1"}, "status": {
        "containerStatuses": [{"imageID": "registro-privato/kintsugi/app@sha256:abc"}]}}]}, n)
    assert n == [{"nodo": "ip-1", "ruolo": "dati", "zona": "eu-north-1a", "macchina": "m7i-flex.large"}]
    assert p == [{"pod": "db-1", "nodo": "ip-1", "zona": "eu-north-1a", "immagine": "sha256:abc"}]


class Guarda:
    def __init__(self, testo):
        self.stdout = io.StringIO(testo)

    def terminate(self): ...
    def wait(self, timeout=None): ...


def alb(**stati):
    return {"TargetHealthDescriptions": [
        {"Target": {"Id": ip.replace("_", ".")}, "TargetHealth": {"State": s, **({"Reason": m} if m else {})}}
        for ip, (s, m) in stati.items()]}


def test_alb_csv_ha_solo_i_cambiamenti_e_dice_chi_ha_tolto_la_copia(tmp_path):
    risposte = iter([alb(ip1=("healthy", ""), ip2=("healthy", "")), alb(ip1=("healthy", ""), ip2=("healthy", "")),
                     alb(ip1=("draining", "Target.DeregistrationInProgress"), ip2=("healthy", ""))])
    o = nodi.OsservatoreAlb(tmp_path / "alb.csv", lambda: Guarda("ip1 ip2|api-1 api-2|true true\nip1 ip2|api-1 api-2|false true\n"),
                            lambda: next(risposte))
    o.fermo.set()  # l'ascolto finisce con il testo finto: non è un errore
    o._ascolta()
    for _ in range(3):
        o.passo()
    o.f.close()
    righe = [tuple(r.values())[1:] for r in csv.DictReader(open(tmp_path / "alb.csv", encoding="utf-8"))]
    assert righe == [("kubernetes", "api-1", "ip1", "pronta", ""), ("kubernetes", "api-2", "ip2", "pronta", ""),
                     ("kubernetes", "api-1", "ip1", "non pronta", ""),
                     ("alb", "api-1", "ip1", "healthy", ""), ("alb", "api-2", "ip2", "healthy", ""),
                     ("alb", "api-1", "ip1", "draining", "Target.DeregistrationInProgress")]


def test_una_copia_sparita_e_un_service_vuoto_si_leggono():
    assert nodi.stato_kubernetes("||\n") == {}
    assert nodi.stato_kubernetes("10.0.0.1|api-1|false\n") == {"10.0.0.1": ("api-1", "non pronta")}


def test_se_l_ascolto_si_chiude_durante_il_run_si_dice(tmp_path):
    o = nodi.OsservatoreAlb(tmp_path / "alb.csv", lambda: Guarda(""), lambda: alb())
    o._ascolta()
    assert "si è chiuso durante il run" in o.errori[0]
