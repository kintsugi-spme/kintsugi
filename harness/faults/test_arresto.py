"""Prove dello script dei guasti F1-F4 e F7 con kubectl e la shell del nodo finti (nessun cluster).

    pytest -q harness/faults

La prova sul cluster vero (il SIGKILL arriva e il container riparte nello stesso pod) è descritta
nel diario: richiede kind e Docker.
"""

import json
import subprocess
from datetime import datetime, timezone

import pytest

import arresto

ID_A = "a" * 64
ID_B = "b" * 64


def pod(nome, uid="uid-1", nodo="kintsugi-worker2", riavvii=0, in_esecuzione=True, container_id=ID_A,
        container="api"):
    stato = {"running": {"startedAt": "2026-11-12T09:00:00Z"}} if in_esecuzione else {"waiting": {}}
    return {
        "metadata": {"name": nome, "uid": uid},
        "spec": {"nodeName": nodo},
        "status": {"containerStatuses": [{
            "name": container, "containerID": f"containerd://{container_id}",
            "restartCount": riavvii, "state": stato}]},
    }


class ShellFinta:
    """Risponde ai comandi con le righe date, in ordine, e li ricorda."""

    def __init__(self, *risposte):
        self.risposte = list(risposte)
        self.comandi = []
        self.chiusa = False

    def comando(self, riga):
        self.comandi.append(riga)
        return self.risposte.pop(0)

    def chiudi(self):
        self.chiusa = True


def test_si_colpisce_il_primo_pod_in_esecuzione_in_ordine_alfabetico():
    pods = {"items": [pod("api-c"), pod("api-a", in_esecuzione=False), pod("api-b", uid="uid-b")]}
    bersaglio = arresto.scegli_bersaglio(pods)
    assert (bersaglio.pod, bersaglio.pod_uid) == ("api-b", "uid-b")
    assert bersaglio.container_id == ID_A  # senza il prefisso containerd://


def test_un_pod_in_chiusura_non_si_colpisce():
    # Dopo un rollout il pod vecchio è ancora «running» ma sta terminando.
    vecchio = pod("api-a")
    vecchio["metadata"]["deletionTimestamp"] = "2026-11-12T09:40:00Z"
    assert arresto.scegli_bersaglio({"items": [vecchio, pod("api-b")]}).pod == "api-b"


def test_si_puo_scegliere_il_pod_per_nome():
    pods = {"items": [pod("api-a"), pod("api-b", nodo="kintsugi-worker")]}
    assert arresto.scegli_bersaglio(pods, "api-b").nodo == "kintsugi-worker"


@pytest.mark.parametrize("pods, nome", [({"items": []}, None),
                                        ({"items": [pod("api-a", in_esecuzione=False)]}, None),
                                        ({"items": [pod("api-a")]}, "api-z")])
def test_senza_un_pod_in_esecuzione_e_un_errore(pods, nome):
    with pytest.raises(arresto.ErroreGuasto, match="niente da colpire"):
        arresto.scegli_bersaglio(pods, nome)


def test_il_pid_si_legge_dal_nodo():
    shell = ShellFinta("8179")
    assert arresto.pid_nel_nodo(shell, ID_A) == 8179
    assert "crictl inspect" in shell.comandi[0] and "{{.info.pid}}" in shell.comandi[0]


@pytest.mark.parametrize("risposta", ["0", "1", "", "errore"])
def test_un_pid_assente_o_uguale_a_uno_e_un_errore(risposta):
    # PID 1 sarebbe il processo init del nodo: mai da colpire.
    with pytest.raises(arresto.ErroreGuasto, match="PID"):
        arresto.pid_nel_nodo(ShellFinta(risposta), ID_A)


def test_il_kill_ricontrolla_il_container_e_restituisce_gli_istanti():
    shell = ShellFinta("ok 1731402796.731000000 1731402796.731200000")
    orologio = iter([1731402796.730, 1731402796.734]).__next__
    istanti = arresto.manda_segnale(shell, [(8179, ID_A)], "KILL", orologio)
    assert istanti == {"prima": 1731402796.730, "dopo": 1731402796.734,
                       "nodo": 1731402796.731, "nodo_fine": 1731402796.7312}
    comando = shell.comandi[0]
    # Il PID deve essere ancora del container: altrimenti il kill non parte.
    assert comando.index(f"grep -q {ID_A} /proc/8179/cgroup") < comando.index("kill -KILL 8179")
    assert comando.index("date +%s.%N") < comando.index("kill -KILL") < comando.rindex("date +%s.%N")


def test_piu_pid_si_uccidono_con_un_solo_comando_dopo_tutti_i_controlli():
    shell = ShellFinta("ok 1.0 1.1")
    arresto.manda_segnale(shell, [(101, ID_A), (102, ID_B)])
    assert len(shell.comandi) == 1
    comando = shell.comandi[0]
    assert comando.index(f"/proc/102/cgroup") < comando.index("kill -KILL 101 102")
    assert f"grep -q {ID_A} /proc/101/cgroup" in comando and f"grep -q {ID_B} /proc/102/cgroup" in comando


@pytest.mark.parametrize("risposta", ["fallito", "ok", "ok 1.0", ""])
def test_un_kill_non_riuscito_e_un_errore(risposta):
    with pytest.raises(arresto.ErroreGuasto, match="non è riuscito"):
        arresto.manda_segnale(ShellFinta(risposta), [(8179, ID_A)])


def kubectl_che_risponde(*pods_in_ordine):
    """Un kubectl finto: a ogni `get pod` restituisce il pod seguente della lista."""
    coda = list(pods_in_ordine)

    def kubectl(parametri):
        assert parametri[:2] == ["get", "pod"]
        return json.dumps(coda.pop(0) if len(coda) > 1 else coda[0])
    return kubectl


def bersaglio_di(p):
    return arresto.scegli_bersaglio({"items": [p]})


def test_si_aspetta_il_riavvio_nello_stesso_pod():
    prima = pod("api-a")
    kubectl = kubectl_che_risponde(prima, pod("api-a", riavvii=0, in_esecuzione=False),
                                   pod("api-a", riavvii=1, container_id=ID_B))
    stato = arresto.aspetta_riavvio(kubectl, bersaglio_di(prima), attesa_s=10, dormi=lambda _: None)
    assert stato["restartCount"] == 1 and stato["containerID"].endswith(ID_B)


def test_un_pod_ricreato_invece_che_riavviato_e_un_errore():
    prima = pod("api-a")
    kubectl = kubectl_che_risponde(pod("api-a", uid="uid-nuovo", riavvii=0))
    with pytest.raises(arresto.ErroreGuasto, match="ricreato"):
        arresto.aspetta_riavvio(kubectl, bersaglio_di(prima), attesa_s=10, dormi=lambda _: None)


def test_senza_riavvio_entro_l_attesa_e_un_errore():
    prima = pod("api-a")
    tempo = iter(range(100)).__next__
    with pytest.raises(arresto.ErroreGuasto, match="entro 3 s"):
        arresto.aspetta_riavvio(kubectl_che_risponde(prima), bersaglio_di(prima), attesa_s=3,
                                orologio=tempo, dormi=lambda _: None)


GUASTO = datetime(2026, 11, 12, 9, 13, 16, 730000, tzinfo=timezone.utc).timestamp()
F1 = arresto.GUASTI["F1"]


def guasto_finto(dopo):
    """kubectl che elenca un pod `api-a` e poi risponde `dopo`, shell che uccide, orologio fisso."""
    shell = ShellFinta("pronto", "8179", "uvicorn", f"ok {GUASTO + 0.001:.9f} {GUASTO + 0.0011:.9f}")
    orologio = iter([GUASTO, GUASTO + 0.004]).__next__

    def kubectl(parametri):
        if parametri[:2] == ["get", "pods"]:
            assert parametri[2:4] == ["-l", "app=api"]
            return json.dumps({"items": [pod("api-a")]})
        return json.dumps(dopo)
    return kubectl, shell, orologio


def test_tutto_il_guasto_con_kubectl_e_shell_finti():
    kubectl, shell, orologio = guasto_finto(pod("api-a", riavvii=1, container_id=ID_B))
    scritti = []
    risultato = arresto.provoca(kubectl, lambda _: shell, F1, None, attesa_s=10,
                                scrivi=scritti.append, orologio=orologio)
    assert shell.comandi[0] == "echo pronto" and shell.chiusa
    assert scritti[-1] == risultato and risultato["riavviati_nello_stesso_pod"] is True
    assert (risultato["guasto"], risultato["segnale"]) == ("F1", "SIGKILL")
    assert risultato["ts_guasto"] == "2026-11-12T09:13:16.730+00:00"
    assert risultato["ts_conferma"] == "2026-11-12T09:13:16.734+00:00"
    assert risultato["incertezza_s"] == pytest.approx(0.004)
    assert risultato["ts_nodo"] == "2026-11-12T09:13:16.731+00:00"
    [b] = risultato["bersagli"]
    assert (b["pod"], b["pid_nel_nodo"], b["processo"], b["riavvii"], b["riavvii_dopo"]) \
        == ("api-a", 8179, "uvicorn", 0, 1)
    assert b["container_id_dopo"] == ID_B
    json.dumps(risultato)  # si scrive così com'è in guasto.json


def test_senza_riavvio_l_istante_del_guasto_resta_scritto():
    # Il kill è avvenuto: il run ha bisogno di t_g anche se il container non riparte.
    kubectl, shell, orologio = guasto_finto(pod("api-a", riavvii=0, in_esecuzione=False))
    scritti = []
    with pytest.raises(arresto.ErroreGuasto, match="back-off"):
        arresto.provoca(kubectl, lambda _: shell, F1, None, attesa_s=0.6,
                        scrivi=scritti.append, orologio=orologio)
    assert scritti[0]["ts_guasto"] == "2026-11-12T09:13:16.730+00:00"
    assert scritti[-1]["riavviati_nello_stesso_pod"] is False and "entro 0.6 s" in scritti[-1]["errore"]


def test_la_shell_si_chiude_anche_se_il_kill_fallisce():
    shell = ShellFinta("pronto", "8179", "uvicorn", "fallito")
    scritti = []
    with pytest.raises(arresto.ErroreGuasto):
        arresto.provoca(lambda _: json.dumps({"items": [pod("api-a")]}), lambda _: shell, F1,
                        None, attesa_s=10, scrivi=scritti.append)
    assert shell.chiusa and scritti == []  # nessun kill, nessun guasto da registrare


@pytest.mark.parametrize("nome,selettore,container", [("F2", "app=worker", "worker"), ("F3", "app=coda", "rabbitmq"),
                                                      ("F4", "app=db", "postgres")])
def test_ogni_guasto_ha_il_suo_selettore_e_il_suo_container(nome, selettore, container):
    g = arresto.GUASTI[nome]
    assert (g.selettore, g.container, g.segnale) == (selettore, container, "KILL")
    assert g.tutti == (nome == "F2")


def test_toxiproxy_non_e_mai_un_bersaglio():
    # Anche se il selettore lo prendesse, il container non è quello del guasto F4 (#93).
    pods = {"items": [pod("toxiproxy-a", container="toxiproxy")]}
    with pytest.raises(arresto.ErroreGuasto, match="container postgres"):
        arresto.scegli_bersagli(pods, "postgres")
    assert not any(g.selettore == "app=toxiproxy" for g in arresto.GUASTI.values())


def test_con_f2_si_prendono_tutti_i_worker_e_un_worker_fermo_e_un_errore():
    pods = {"items": [pod("worker-b", container="worker"), pod("worker-a", container="worker")]}
    assert [b.pod for b in arresto.scegli_bersagli(pods, "worker", tutti=True)] == ["worker-a", "worker-b"]
    pods["items"].append(pod("worker-c", container="worker", in_esecuzione=False))
    with pytest.raises(arresto.ErroreGuasto, match="worker-c"):
        arresto.scegli_bersagli(pods, "worker", tutti=True)


def test_f2_uccide_tutti_i_worker_con_un_comando_per_nodo_e_aspetta_ogni_riavvio():
    """Tre worker su due nodi: due comandi di kill, istanti dal primo all'ultimo, tre riavvii."""
    worker = {"worker-a": ("kintsugi-worker2", "a" * 64), "worker-b": ("kintsugi-worker2", "b" * 64),
              "worker-c": ("kintsugi-worker", "c" * 64)}
    shell = {"kintsugi-worker": ShellFinta("pronto", "303", "uvicorn", f"ok {GUASTO + 0.012:.6f} {GUASTO + 0.0121:.6f}"),
             "kintsugi-worker2": ShellFinta("pronto", "101", "uvicorn", "102", "uvicorn",
                                            f"ok {GUASTO + 0.001:.6f} {GUASTO + 0.0012:.6f}")}

    def kubectl(parametri):
        if parametri[:2] == ["get", "pods"]:
            assert parametri[2:4] == ["-l", "app=worker"]
            return json.dumps({"items": [pod(n, uid=n, nodo=nd, container_id=c, container="worker")
                                         for n, (nd, c) in worker.items()]})
        n = parametri[2]
        return json.dumps(pod(n, uid=n, nodo=worker[n][0], riavvii=1, container_id="d" * 64, container="worker"))

    orologio = iter([GUASTO, GUASTO + 0.004, GUASTO + 0.005, GUASTO + 0.015]).__next__
    risultato = arresto.provoca(kubectl, shell.__getitem__, arresto.GUASTI["F2"], None, attesa_s=10,
                                scrivi=lambda _: None, orologio=orologio)
    assert [c for c in shell["kintsugi-worker2"].comandi if "kill" in c] == [
        f"grep -q {'a' * 64} /proc/101/cgroup 2>/dev/null && grep -q {'b' * 64} /proc/102/cgroup 2>/dev/null"
        " && t=$(date +%s.%N) && kill -KILL 101 102 && echo \"ok $t $(date +%s.%N)\" || echo fallito"]
    assert all(s.chiusa for s in shell.values())
    assert risultato["incertezza_s"] == pytest.approx(0.015)  # dal primo comando alla fine dell'ultimo
    assert risultato["ts_nodo"] == "2026-11-12T09:13:16.731+00:00"
    assert risultato["ts_nodo_ultimo"] == "2026-11-12T09:13:16.742+00:00"
    assert [b["pod"] for b in risultato["bersagli"]] == ["worker-a", "worker-b", "worker-c"]
    assert all(b["riavvii_dopo"] == 1 for b in risultato["bersagli"])
    assert risultato["riavviati_nello_stesso_pod"] is True


def test_con_f2_il_pod_non_si_sceglie(monkeypatch, tmp_path):
    monkeypatch.setattr(arresto.sys, "argv", ["arresto.py", "--cartella", str(tmp_path), "--guasto", "F2",
                                              "--pod", "worker-a"])
    with pytest.raises(SystemExit) as uscita:
        arresto.main()
    assert uscita.value.code == 2


class ProcessoBloccato:
    """Un `docker exec` che non esce da solo: `wait` con timeout scade finché non lo si uccide."""

    def __init__(self):
        self.stdin = self
        self.ucciso = False

    def close(self):
        pass

    def wait(self, timeout=None):
        if timeout is not None and not self.ucciso:
            raise arresto.subprocess.TimeoutExpired("docker exec", timeout)

    def kill(self):
        self.ucciso = True


def test_una_shell_che_non_si_chiude_si_uccide_senza_errore():
    # Il kill è già partito: un errore qui farebbe perdere gli istanti del guasto.
    shell = arresto.ShellNelNodo.__new__(arresto.ShellNelNodo)
    shell._processo = ProcessoBloccato()
    shell.chiudi()
    assert shell._processo.ucciso


def test_senza_docker_o_kubectl_si_esce_con_un_messaggio(monkeypatch, tmp_path, capsys):
    def manca(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "kubectl")

    monkeypatch.setattr(arresto.subprocess, "run", manca)
    monkeypatch.setattr(arresto.sys, "argv", ["arresto.py", "--cartella", str(tmp_path)])
    with pytest.raises(SystemExit) as uscita:
        arresto.main()
    assert uscita.value.code == "errore: programma non trovato: kubectl (servono docker e kubectl)"
    assert not (tmp_path / "guasto.json").exists()


def slices(*endpoint):
    """EndpointSlice finti: coppie (pod, pronto)."""
    return {"items": [{"endpoints": [{"targetRef": {"name": n}, "conditions": {"ready": r}} for n, r in endpoint]}]}


@pytest.mark.parametrize("fette, fuori", [
    (slices(("api-a", True), ("api-b", True)), False),
    (slices(("api-a", False), ("api-b", True)), True),   # la readiness l'ha esclusa
    (slices(("api-b", True)), True),                     # tolta del tutto
    ({"items": [{"endpoints": None}]}, True),            # nessun endpoint
])
def test_una_copia_e_fuori_dal_service_se_non_e_tra_gli_endpoint_pronti(fette, fuori):
    assert arresto.fuori_dal_service(fette, "api-a") is fuori


def test_si_aspetta_l_uscita_dal_service_e_se_ne_da_l_istante():
    risposte = iter([slices(("api-a", True)), slices(("api-a", True)), slices(("api-a", False))])
    letture = []

    def kubectl(parametri):
        letture.append(parametri)
        return json.dumps(next(risposte))
    istante = arresto.aspetta_fuori_dal_service(kubectl, "api", "api-a", 10, ora=lambda: 123.5, dormi=lambda _: None)
    assert istante == 123.5 and len(letture) == 3
    assert letture[0] == ["get", "endpointslices", "-l", "kubernetes.io/service-name=api", "-o", "json"]


def test_una_copia_che_resta_nel_service_e_un_errore():
    tempo = iter(range(100)).__next__
    with pytest.raises(arresto.ErroreGuasto, match="ancora tra gli endpoint"):
        arresto.aspetta_fuori_dal_service(lambda _: json.dumps(slices(("api-a", True))), "api", "api-a", 3,
                                          orologio=tempo, dormi=lambda _: None)


def test_f7_manda_sigstop_e_registra_uscita_dal_service_e_riavvio():
    shell = ShellFinta("pronto", "8179", "uvicorn", f"ok {GUASTO + 0.001:.6f} {GUASTO + 0.0011:.6f}")
    orologio = iter([GUASTO, GUASTO + 0.004]).__next__

    def kubectl(parametri):
        if parametri[:2] == ["get", "pods"]:
            return json.dumps({"items": [pod("api-b"), pod("api-a")]})
        return json.dumps(pod("api-a", riavvii=1, container_id=ID_B))

    def aspetta_servizio(_kubectl, service, nome, _attesa):
        assert (service, nome) == ("api", "api-a")
        return GUASTO + 4.2
    scritti = []
    risultato = arresto.provoca(kubectl, lambda _: shell, arresto.GUASTI["F7"], None, attesa_s=10,
                                scrivi=lambda d: scritti.append(dict(d)), orologio=orologio,
                                ora=lambda: GUASTO + 38.0, aspetta_servizio=aspetta_servizio)
    assert "kill -STOP 8179" in shell.comandi[-1]
    assert risultato["segnale"] == "SIGSTOP"
    assert risultato["fuori_dal_service_dopo_s"] == pytest.approx(4.2)
    assert risultato["ts_fuori_dal_service"] == "2026-11-12T09:13:20.930+00:00"
    assert risultato["bersagli"][0]["riavvio_visto_dopo_s"] == pytest.approx(38.0)
    # L'uscita dal Service si scrive appena vista, prima di aspettare il riavvio.
    assert "ts_fuori_dal_service" in scritti[1] and "riavviati_nello_stesso_pod" not in scritti[1]


def test_i_crash_non_aspettano_l_uscita_dal_service():
    assert all(g.service is None for n, g in arresto.GUASTI.items() if n != "F7")


# --- --alle senza fuso orario (revisione della #148) ---

def test_alle_con_fuso_orario_si_legge_e_senza_si_rifiuta():
    assert arresto.istante_con_fuso("2026-11-12T10:00:00.250Z") == pytest.approx(
        datetime(2026, 11, 12, 10, 0, 0, 250000, tzinfo=timezone.utc).timestamp())
    assert arresto.istante_con_fuso("2026-11-12T12:00:00+02:00") == datetime(2026, 11, 12, 10, 0, tzinfo=timezone.utc).timestamp()
    with pytest.raises(arresto.ErroreGuasto, match="non ha il fuso orario"):
        arresto.istante_con_fuso("2026-11-12T10:00:00")  # ora locale del computer: un'ora di scarto
    with pytest.raises(arresto.ErroreGuasto, match="non è un istante ISO 8601"):
        arresto.istante_con_fuso("domani")


@pytest.mark.parametrize("alle, messaggio", [("2026-11-12T10:00:00", "fuso orario"), ("ieri", "ISO 8601")])
def test_da_riga_di_comando_un_alle_sbagliato_esce_con_un_messaggio_non_con_una_traccia(tmp_path, monkeypatch, alle, messaggio):
    monkeypatch.setattr("sys.argv", ["arresto.py", "--cartella", str(tmp_path), "--alle", alle])
    with pytest.raises(SystemExit, match=f"errore: --alle: .*{messaggio}"):
        arresto.main()
    assert not (tmp_path / "guasto.json").exists()  # non si è toccato niente


# F4 in V4 (#129): SIGKILL al gestore dell'istanza del primario e subito cancellazione forzata del pod (D0016).
F4 = arresto.GUASTI["F4"]
CANCELLA = ["delete", "pod", "db-1", "--force", "--grace-period=0", "--wait=false"]


def istanza(nome, nodo):
    return pod(nome, uid=f"uid-{nome}", nodo=nodo, container="postgres")


def cluster(primario, fase="Failing over", pronte=1):
    return {"status": {"currentPrimary": primario, "phase": fase, "instances": 2, "readyInstances": pronte}}


def shell_v4(kill=None):
    """La shell nel nodo del primario: pronta, il PID del container, il nome del processo, l'esito del kill."""
    return ShellFinta("pronto", "4242", "manager", kill or f"ok {GUASTO + 0.001:.9f} {GUASTO + 0.0011:.9f}")


def failover_finto(*stati, shell=None, cancellazione=None):
    """kubectl di V4: db-1 è il primario su dati; il cluster passa per `stati`, in ordine (l'ultimo resta). Con
    `shell` si annota quanti comandi aveva ricevuto al momento della cancellazione."""
    chiamate, stati = [], list(stati)

    def kubectl(parametri):
        chiamate.append(parametri)
        if parametri == ["get", "pods", "-l", arresto.SELETTORE_PRIMARIO, "-o", "json"]:
            return json.dumps({"items": [istanza("db-1", "kintsugi-worker")]})
        if parametri == CANCELLA:
            if shell is not None:
                chiamate.append(["comandi nel nodo prima della cancellazione", len(shell.comandi)])
            if cancellazione is not None:
                raise cancellazione
            return 'pod "db-1" force deleted\n'
        if parametri[:3] == ["get", "cluster", "db"]:
            return json.dumps(stati.pop(0) if len(stati) > 1 else stati[0])
        if parametri[:3] == ["get", "pod", "db-2"]:
            return json.dumps(istanza("db-2", "kintsugi-worker2"))
        raise AssertionError(f"comando inatteso: {parametri}")
    return kubectl, chiamate


def test_f4_su_v4_uccide_il_gestore_poi_cancella_il_pod_e_aspetta_il_cluster_sano():
    shell = shell_v4()
    kubectl, chiamate = failover_finto(cluster("db-1"), cluster("db-2"), cluster("db-2", arresto.SANO, pronte=1),
                                       cluster("db-2", arresto.SANO, pronte=2), shell=shell)
    nodi, scritti = [], []
    risultato = arresto.provoca(kubectl, lambda nodo: nodi.append(nodo) or shell, F4, None, attesa_s=60,
                                scrivi=lambda d: scritti.append(dict(d)),
                                orologio=iter([GUASTO, GUASTO + 0.004, GUASTO + 0.07]).__next__,
                                ora=iter([GUASTO + 17.2, GUASTO + 28.0]).__next__, dormi=lambda _: None)
    assert nodi == ["kintsugi-worker"] and shell.chiusa
    # Prima il kill nel nodo (il quarto comando), poi la cancellazione, una sola volta.
    assert shell.comandi[-1].count("kill -KILL 4242") == 1 and ID_A in shell.comandi[-1]
    assert chiamate.count(CANCELLA) == 1 and ["comandi nel nodo prima della cancellazione", 4] in chiamate
    assert (risultato["guasto"], risultato["segnale"], risultato["metodo"]) == ("F4", "SIGKILL", arresto.METODO_V4)
    # Gli istanti del guasto sono quelli del kill, come negli altri guasti, non quelli della cancellazione.
    assert risultato["ts_guasto"] == "2026-11-12T09:13:16.730+00:00"
    assert risultato["ts_conferma"] == "2026-11-12T09:13:16.734+00:00"
    assert risultato["incertezza_s"] == pytest.approx(0.004)
    assert risultato["cancellazione_dopo_s"] == pytest.approx(0.07)
    assert (risultato["ts_nodo"], risultato["ts_nodo_ultimo"]) == ("2026-11-12T09:13:16.731+00:00",
                                                                   "2026-11-12T09:13:16.731+00:00")
    b = risultato["bersagli"][0]
    assert (b["pod"], b["nodo"], b["ruolo"], b["pid_nel_nodo"], b["processo"]) == (
        "db-1", "kintsugi-worker", "primario", 4242, "manager")
    assert (risultato["primario_dopo"], risultato["nodo_primario_dopo"]) == ("db-2", "kintsugi-worker2")
    assert risultato["promozione_vista_dopo_s"] == pytest.approx(17.2)
    # Fase «sana» con un'istanza sola pronta non basta: il vecchio primario deve essere rientrato come standby.
    assert sum(c[:2] == ["get", "cluster"] for c in chiamate) == 4
    assert risultato["cluster_sano_dopo_s"] == pytest.approx(28.0) and risultato["failover"] is True
    # guasto.json si scrive subito dopo il guasto, poi alla promozione, poi con l'esito.
    assert "primario_dopo" not in scritti[0] and "failover" not in scritti[1] and scritti[1]["primario_dopo"] == "db-2"
    assert scritti[-1] == risultato and len(scritti) == 3
    json.dumps(risultato)


@pytest.mark.parametrize("stati,errore,primario_dopo", [
    ([cluster("db-1")], "non ha promosso un altro primario entro 0.6 s", None),
    ([cluster("db-2")], "non è tornato sano entro 0.6 s", "db-2"),
])
def test_f4_su_v4_senza_failover_l_istante_del_guasto_resta_scritto(stati, errore, primario_dopo):
    kubectl, _ = failover_finto(*stati)
    scritti = []
    with pytest.raises(arresto.ErroreGuasto, match=errore):
        arresto.provoca(kubectl, lambda _: shell_v4(), F4, None, attesa_s=0.6, scrivi=lambda d: scritti.append(dict(d)),
                        orologio=iter([GUASTO, GUASTO + 0.004, GUASTO + 0.07]).__next__)
    assert scritti[0]["ts_guasto"] == "2026-11-12T09:13:16.730+00:00"
    assert scritti[-1]["failover"] is False and errore in scritti[-1]["errore"]
    assert scritti[-1].get("primario_dopo") == primario_dopo


def test_f4_su_v4_se_la_cancellazione_fallisce_l_istante_del_kill_resta_scritto():
    rifiuto = arresto.subprocess.CalledProcessError(1, "kubectl", stderr="Forbidden")
    kubectl, chiamate = failover_finto(cluster("db-1"), cancellazione=rifiuto)
    scritti = []
    with pytest.raises(arresto.ErroreGuasto, match="il pod db-1 non si è cancellato: Forbidden"):
        arresto.provoca(kubectl, lambda _: shell_v4(), F4, None, attesa_s=10, scrivi=lambda d: scritti.append(dict(d)),
                        orologio=iter([GUASTO, GUASTO + 0.004, GUASTO + 0.07]).__next__)
    assert len(scritti) == 1 and scritti[0]["ts_guasto"] == "2026-11-12T09:13:16.730+00:00"
    assert scritti[0]["failover"] is False
    assert not any(c[:2] == ["get", "cluster"] for c in chiamate)  # non si aspetta un failover che non arriverà


def test_f4_su_v4_non_si_colpisce_uno_standby():
    kubectl, chiamate = failover_finto(cluster("db-1"))
    scritti = []
    with pytest.raises(arresto.ErroreGuasto, match="colpisce il primario, che è db-1, non db-2"):
        arresto.provoca(kubectl, lambda _: ShellFinta(), F4, "db-2", attesa_s=10, scrivi=scritti.append)
    assert CANCELLA not in chiamate and scritti == []


def test_f4_su_v4_se_il_kill_non_parte_il_pod_non_si_cancella():
    kubectl, chiamate = failover_finto(cluster("db-1"))
    shell = shell_v4(kill="fallito")
    scritti = []
    with pytest.raises(arresto.ErroreGuasto, match="non è riuscito"):
        arresto.provoca(kubectl, lambda _: shell, F4, None, attesa_s=10, scrivi=scritti.append)
    assert CANCELLA not in chiamate and shell.chiusa and scritti == []


def test_f4_senza_un_primario_di_cloudnativepg_resta_il_sigkill_a_postgres():
    # V1-V3: nessun pod con le etichette di CloudNativePG, si colpisce il pod `app=db` come prima.
    def kubectl(parametri):
        if parametri[:4] == ["get", "pods", "-l", arresto.SELETTORE_PRIMARIO]:
            return json.dumps({"items": []})
        if parametri[:4] == ["get", "pods", "-l", "app=db"]:
            return json.dumps({"items": [pod("db-abc", container="postgres")]})
        return json.dumps(pod("db-abc", riavvii=1, container="postgres", container_id=ID_B))
    shell = ShellFinta("pronto", "8179", "postgres", f"ok {GUASTO + 0.001:.9f} {GUASTO + 0.0011:.9f}")
    risultato = arresto.provoca(kubectl, lambda _: shell, F4, None, attesa_s=10, scrivi=lambda _: None,
                                orologio=iter([GUASTO, GUASTO + 0.004]).__next__)
    assert risultato["segnale"] == "SIGKILL" and "metodo" not in risultato
    assert risultato["riavviati_nello_stesso_pod"] is True and risultato["bersagli"][0]["processo"] == "postgres"


# --- la shell nel pod, su AWS (#204) ---

def test_il_pid_su_aws_si_cerca_in_proc(tmp_path):
    """Il comando vero, su una /proc finta: due processi del container e uno di un altro; vale quello con PID 1 dentro."""
    for pid, contenitore, dentro in ((100, "aaa", "1"), (200, "bbb", "7"), (300, "bbb", "1")):
        d = tmp_path / str(pid)
        d.mkdir()
        (d / "cgroup").write_text(f"0::/../cri-containerd-{contenitore}.scope\n")
        (d / "status").write_text(f"Name:\tx\nNSpid:\t{pid}\t{dentro}\n")
    comando = arresto.ShellNelPod.comando_pid("bbb").replace("/proc/", f"{tmp_path}/")
    uscita = subprocess.run(["sh", "-c", comando], capture_output=True, text=True, check=True).stdout
    assert uscita == "300\n"
    uscita = subprocess.run(["sh", "-c", comando.replace("bbb", "zzz")], capture_output=True, text=True, check=True).stdout
    assert uscita == "\n"  # una riga anche se non c'è: chi legge non resta in attesa


def test_senza_un_pod_sul_nodo_il_guasto_non_parte(monkeypatch):
    monkeypatch.setattr(arresto.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
    with pytest.raises(arresto.ErroreGuasto, match="ce ne sono 0"):
        arresto.ShellNelPod("ip-1", "kintsugi-aws")
