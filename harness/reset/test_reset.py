"""Prove di `reset.py` senza il cluster: un Kubernetes finto con lo stato che conta (pod, righe, code, toxic).

    pytest -q harness/reset

La prova vera (SIGKILL a mano su V2 e V3, posizione sbagliata provocata, 100 ordini su V1 subito dopo) è
descritta nel diario: richiede kind e Docker.
"""

import json

import pytest

import reset

DATI, CALCOLO = "nodo-dati", "nodo-calcolo"
NODI = {"items": [{"metadata": {"name": DATI, "labels": {reset.RUOLO: "dati"}}},
                  {"metadata": {"name": CALCOLO, "labels": {reset.RUOLO: "calcolo"}}},
                  {"metadata": {"name": "nodo-cp", "labels": {}}}]}


@pytest.fixture(autouse=True)
def senza_attese(monkeypatch):
    monkeypatch.setattr(reset.time, "sleep", lambda s: None)


class ClusterFinto:
    """Quanto basta di kubectl per il reset: scale, rollout, exec, get pods/nodes/--raw. Registra i comandi."""

    def __init__(self, versione: reset.Versione, calcolo_su=CALCOLO, toxic_resistente=False, truncate_inutile=False):
        self.versione = versione
        self.copie = {d: n for d, (n, _) in versione.attesi().items()}
        self.generazione = {d: 0 for d in self.copie}
        self.calcolo_su = calcolo_su
        self.righe = {"ordini": 50, "duplicati": 3}
        self.code = {"ordini": 7, "ordini.falliti": 2} if versione.worker else {}
        self.toxic = ["latenza"]
        self.toxic_resistente = toxic_resistente
        self.truncate_inutile = truncate_inutile
        self.registro: list[str] = []

    def nodo(self, deployment: str) -> str:
        return DATI if self.versione.attesi()[deployment][1] == "dati" else self.calcolo_su

    def pod(self, deployment: str, i: int) -> dict:
        nome = f"{deployment}-g{self.generazione[deployment]}-{i}"
        return {"metadata": {"name": nome, "uid": nome, "labels": {"app": deployment}},
                "spec": {"nodeName": self.nodo(deployment)},
                "status": {"containerStatuses": [{"restartCount": 0}], "conditions": [{"type": "Ready", "status": "True"}]}}

    def __call__(self, args: list[str]) -> str:
        self.registro.append(" ".join(args))
        if args[:2] == ["get", "pods"]:
            scelti = args[3].split("(")[1].rstrip(")").split(",")
            return json.dumps({"items": [self.pod(d, i) for d in self.copie if d in scelti for i in range(self.copie[d])]})
        if args[:2] == ["get", "nodes"]:
            return json.dumps(NODI)
        if args[:2] == ["get", "--raw"]:
            return json.dumps({"name": "postgres", "toxics": [{"name": t} for t in self.toxic]})
        if args[0] == "scale":
            copie = int(args[1].split("=")[1])
            for d in (a.split("/")[1] for a in args[2:]):
                if self.copie[d] == 0 and copie > 0:
                    self.generazione[d] += 1  # pod nuovi, con nomi nuovi
                self.copie[d] = copie
        elif args[:2] == ["rollout", "restart"]:
            for d in (a.split("/")[1] for a in args[2:]):
                self.generazione[d] += 1
                if d == "toxiproxy" and not self.toxic_resistente:
                    self.toxic = []  # ricreato dal ConfigMap, senza ritardi
        elif args[0] == "exec" and "psql" in args:
            if "TRUNCATE ordini, duplicati" in args and not self.truncate_inutile:
                self.righe = {t: 0 for t in self.righe}
            if "-tAc" in args:
                return f"{self.righe[args[-1].split()[-1]]}\n"
        elif args[0] == "exec" and "list_queues" in args:
            return "Timeout: 60.0 seconds ...\nListing queues for vhost / ...\nname\tmessages\n" + \
                   "".join(f"{q}\t{n}\n" for q, n in self.code.items())
        elif args[0] == "exec" and "purge_queue" in args:
            self.code[args[-1]] = 0
        return ""

    def indice(self, pezzo: str) -> int:
        return next(i for i, c in enumerate(self.registro) if pezzo in c)


V3 = reset.Versione("v3", 3, 3)
V2 = reset.Versione("v2", 3, 0)
V1 = reset.Versione("v1", 1, 0)


def esegui(cluster, **opzioni):
    return reset.Reset(cluster, cluster.versione, **opzioni).esegui()


def test_i_passi_sono_nell_ordine_giusto():
    c = ClusterFinto(V3)
    esegui(c)
    spegni = c.indice("scale --replicas=0 deployment/api deployment/worker")
    database = c.indice("rollout restart deployment/db deployment/coda")
    pulisci = c.indice("TRUNCATE")
    coda = c.indice("purge_queue ordini")
    toxiproxy = c.indice("rollout restart deployment/toxiproxy")
    accendi = c.indice("scale --replicas=3 deployment/api")
    # nessuno scrive mentre si pulisce; il database è pronto prima dell'API; Toxiproxy si ricrea dopo il database
    assert spegni < database < pulisci < toxiproxy < accendi
    assert database < coda < toxiproxy


def test_reset_su_v3_dopo_un_run_sporco_non_da_problemi():
    c = ClusterFinto(V3)
    risultato = esegui(c)
    assert risultato["problemi"] == []
    assert c.righe == {"ordini": 0, "duplicati": 0}
    assert c.code == {"ordini": 0, "ordini.falliti": 0}
    assert c.toxic == []
    assert risultato["durata_s"] >= 0


@pytest.mark.parametrize("versione", [V1, V2])
def test_v1_e_v2_non_toccano_la_coda(versione):
    c = ClusterFinto(versione)
    assert esegui(c)["problemi"] == []
    assert not any("rabbitmqctl" in comando or "deployment/coda" in comando or "deploy/coda" in comando
                   for comando in c.registro)


def test_posizione_sbagliata_e_segnalata():
    # per esempio `kubectl cordon` del nodo calcolo: l'API riparte su `dati`
    c = ClusterFinto(V2, calcolo_su=DATI)
    problemi = esegui(c)["problemi"]
    assert len(problemi) == 3
    assert all("D0006 lo vuole su calcolo" in p for p in problemi)


def test_toxic_rimasto_e_segnalato():
    problemi = esegui(ClusterFinto(V2, toxic_resistente=True))["problemi"]
    assert problemi == ["Toxiproxy ha ancora dei toxic: latenza"]


def test_tabelle_non_svuotate_sono_segnalate():
    problemi = esegui(ClusterFinto(V2, truncate_inutile=True))["problemi"]
    assert "la tabella ordini ha 50 righe, ne servono 0" in problemi


def test_l_ingresso_deve_rispondere_tre_volte_di_fila():
    risposte = iter([False, True, False, True, True, True])
    c = ClusterFinto(V1)
    esegui(c, ingresso="http://prova", risponde=lambda url: next(risposte))
    assert list(risposte) == []  # ha chiesto finché non ha avuto tre sì di fila


def test_ingresso_che_non_risponde_da_errore(monkeypatch):
    monkeypatch.setattr(reset, "ATTESA_S", 0)
    ore = iter(range(0, 1000, 30))
    monkeypatch.setattr(reset.time, "monotonic", lambda: next(ore))
    with pytest.raises(reset.ErroreReset, match="non risponde"):
        esegui(ClusterFinto(V1), ingresso="http://prova", risponde=lambda url: False)


def pod(nome, app="api", nodo=CALCOLO, riavvii=0, pronto=True, chiusura=False, uid=None):
    p = {"metadata": {"name": nome, "uid": uid or nome, "labels": {"app": app}}, "spec": {"nodeName": nodo},
         "status": {"containerStatuses": [{"restartCount": riavvii}],
                    "conditions": [{"type": "Ready", "status": "True" if pronto else "False"}]}}
    if chiusura:
        p["metadata"]["deletionTimestamp"] = "2026-11-25T10:00:00Z"
    return p


def controlla(pods, versione=V1, prima=frozenset()):
    return reset.controlla_pod({"items": pods}, NODI, versione, set(prima))


def sani():
    return [pod("db-1", "db", DATI), pod("toxiproxy-1", "toxiproxy", DATI), pod("api-1")]


def test_pod_sani_nessun_problema():
    assert controlla(sani()) == []


def test_riavvii_diversi_da_zero():
    assert controlla([*sani()[:2], pod("api-1", riavvii=2)]) == ["api-1 ha 2 riavvii, ne servono 0"]


def test_pod_di_prima_del_reset():
    assert controlla(sani(), prima={"api-1"}) == ["api-1 è un pod di prima del reset: non è stato ricreato"]


def test_pod_in_chiusura_e_copia_in_meno():
    problemi = controlla([*sani()[:2], pod("api-1", chiusura=True)])
    assert "api-1 è ancora in chiusura" in problemi
    assert "api: 0 copie, ne servono 1" in problemi


def test_pod_non_pronto_e_numero_di_copie_sbagliato():
    problemi = controlla([*sani(), pod("api-2", pronto=False)])
    assert "api-2 non è pronto" in problemi
    assert "api: 2 copie, ne servono 1" in problemi


def test_componente_che_la_versione_non_ha():
    assert controlla([*sani(), pod("worker-1", "worker")]) == ["worker: c'è un componente che questa versione non ha"]


def test_coda_con_titoli_e_avvisi():
    uscita = "Timeout: 60.0 seconds ...\nListing queues for vhost / ...\nname\tmessages\nordini\t12\nordini.falliti\t0\n"
    assert reset.messaggi_per_coda(uscita) == {"ordini": 12, "ordini.falliti": 0}
    assert reset.messaggi_per_coda("") == {}


def test_versioni_attese_dai_parametri():
    parametri = {"versioni": {"copie_api": 3, "worker_v3": 3, "worker_v5_min": 1, "worker_v5_max": 10}}
    assert reset.versione_attesa("v1", parametri) == reset.Versione("v1", 1, 0)
    assert reset.versione_attesa("v2", parametri) == reset.Versione("v2", 3, 0)
    assert reset.versione_attesa("v3", parametri) == reset.Versione("v3", 3, 3)
    assert reset.versione_attesa("v4a", parametri) == reset.Versione("v4a", 3, 0, "asincrona", 2)
    assert reset.versione_attesa("v4s", parametri) == reset.Versione("v4s", 3, 0, "sincrona", 2)
    assert reset.versione_attesa("v5", parametri) == reset.Versione("v5", 3, 1, worker_max=10)
    with pytest.raises(reset.ErroreReset, match="scegli tra"):
        reset.versione_attesa("v6", parametri)


def test_v3_con_una_variante_dei_worker_dai_parametri():
    parametri = {"versioni": {"copie_api": 3, "worker_v3": 3, "worker_v5_min": 1, "worker_v5_max": 10}}
    assert reset.versione_attesa("v3", parametri, 1) == reset.Versione("v3", 3, 1)
    assert reset.versione_attesa("v3", parametri, 10) == reset.Versione("v3", 3, 10)
    with pytest.raises(reset.ErroreReset, match="solo per v3"):
        reset.versione_attesa("v5", parametri, 10)
    with pytest.raises(reset.ErroreReset, match="solo per v3"):
        reset.versione_attesa("v2", parametri, 1)
    for fuori in (0, 11):
        with pytest.raises(reset.ErroreReset, match="da 1 a 10"):
            reset.versione_attesa("v3", parametri, fuori)


def test_v3_con_10_worker_li_accende_e_ne_controlla_10():
    dieci = reset.Versione("v3", 3, 10)
    c = ClusterFinto(dieci)
    c.copie["worker"] = 3  # acceso con make v3
    assert esegui(c)["problemi"] == []
    assert "scale --replicas=10 deployment/worker" in c.registro
    c.copie["worker"] = 3  # se ne restassero 3, il controllo lo direbbe
    pods = json.loads(c(["get", "pods", "-l", reset.SELETTORE_POD, "-o", "json"]))
    assert "worker: 3 copie, ne servono 10" in reset.controlla_pod(pods, NODI, dieci, set())


# --- V4: il database è il cluster `db` di CloudNativePG (#129) ---

V4A = reset.Versione("v4a", 3, 0, "asincrona", 2)
V4S = reset.Versione("v4s", 3, 0, "sincrona", 2)


class ClusterV4Finto(ClusterFinto):
    """Come ClusterFinto, con il cluster di PostgreSQL al posto del Deployment `db`. Si parte da com'è dopo il guasto
    F4: il vecchio standby `db-2` è il primario, su `calcolo`; il vecchio primario `db-1` è rientrato come standby."""

    def __init__(self, versione, primario_su=DATI, replica="streaming|async", fase=reset.SANO):
        super().__init__(versione)
        del self.copie["db"], self.generazione["db"]  # non è un Deployment
        self.istanze = [("db-1", "uid-vecchio-1", "replica", DATI), ("db-2", "uid-vecchio-2", "primary", CALCOLO)]
        self.primario_dopo = "db-2"
        self.primario_su = primario_su
        self.replica = replica
        self.fase = fase
        self.creata = None

    def __call__(self, args: list[str]) -> str:
        if args[:2] == ["get", "pods"] and args[3] == reset.SELETTORE_ISTANZE:
            self.registro.append(" ".join(args))
            return json.dumps({"items": [
                {"metadata": {"name": n, "uid": u, "labels": {"cnpg.io/cluster": "db", "cnpg.io/podRole": "instance",
                                                               reset.RUOLO_ISTANZA: r}},
                 "spec": {"nodeName": nodo},
                 "status": {"containerStatuses": [{"restartCount": 0}], "conditions": [{"type": "Ready", "status": "True"}]}}
                for n, u, r, nodo in self.istanze]})
        if args[:3] == ["get", "cluster", "db"]:
            self.registro.append(" ".join(args))
            primario = next(n for n, _, r, _ in self.istanze if r == "primary")
            return json.dumps({"apiVersion": "postgresql.cnpg.io/v1", "kind": "Cluster",
                               "metadata": {"name": "db", "namespace": "default", "uid": "uid-cluster",
                                            "resourceVersion": "4242", "creationTimestamp": "2026-12-04T01:00:00Z",
                                            "labels": {"kintsugi/versione": self.versione.nome}},
                               "spec": {"instances": 2, "imageName": "postgresql:18"},
                               "status": {"currentPrimary": primario, "targetPrimary": primario, "phase": self.fase}})
        if args[:3] == ["delete", "cluster", "db"]:
            self.registro.append(" ".join(args))
            self.istanze = []
            return ""
        if args[:2] == ["create", "-f"]:
            self.registro.append(" ".join(args))
            with open(args[2], encoding="utf-8") as f:
                self.creata = json.load(f)
            altro = CALCOLO if self.primario_su == DATI else DATI
            self.istanze = [("db-1", "uid-nuovo-1", "primary", self.primario_su), ("db-2", "uid-nuovo-2", "replica", altro)]
            self.righe = {t: 0 for t in self.righe}  # initdb: database nuovo
            return ""
        if args[0] == "exec" and "select state, sync_state from pg_stat_replication" in args:
            self.registro.append(" ".join(args))
            return self.replica + "\n"
        return super().__call__(args)


def test_v4_ricrea_il_cluster_e_rimette_il_primario_su_dati():
    c = ClusterV4Finto(V4A)
    risultato = esegui(c)
    assert risultato["problemi"] == []
    spegni = c.indice("scale --replicas=0 deployment/api")
    cancella = c.indice("delete cluster db")
    crea = c.indice("create -f")
    pronto = c.indice("wait --for=condition=Ready cluster/db")
    toxiproxy = c.indice("rollout restart deployment/toxiproxy")
    accendi = c.indice("scale --replicas=3 deployment/api")
    assert spegni < cancella < crea < pronto < toxiproxy < accendi
    assert "--cascade=foreground" in c.registro[cancella]  # aspetta che pod e dischi spariscano
    assert not any("deployment/db" in comando or "deploy/db" in comando for comando in c.registro)
    # psql gira nel pod del primario di quel momento
    assert any(comando.startswith("exec db-1 -c postgres -- psql -d kintsugi") for comando in c.registro[crea:])


def test_v4_la_definizione_ricreata_e_quella_accesa_senza_lo_stato():
    c = ClusterV4Finto(V4S, replica="streaming|quorum")
    esegui(c)
    assert c.creata == {"apiVersion": "postgresql.cnpg.io/v1", "kind": "Cluster",
                        "metadata": {"name": "db", "namespace": "default", "labels": {"kintsugi/versione": "v4s"}},
                        "spec": {"instances": 2, "imageName": "postgresql:18"}}


def test_v4_primario_sul_nodo_sbagliato_e_segnalato():
    problemi = esegui(ClusterV4Finto(V4A, primario_su=CALCOLO))["problemi"]
    assert f"db-1 è il primario e sta sul nodo {CALCOLO} (ruolo calcolo), D0006 lo vuole su dati" in problemi
    assert f"db-2 è lo standby e sta sul nodo {DATI} (ruolo dati), D0006 lo vuole su calcolo" in problemi


@pytest.mark.parametrize("versione, righe, problema", [
    (V4S, "streaming|async", "la replica è async, in V4s deve essere sincrona"),
    (V4A, "streaming|quorum", "la replica è quorum, in V4a deve essere asincrona"),
    (V4A, "", "il primario ha 0 standby collegati, ne servono 1"),
    (V4S, "catchup|quorum", "uno standby è nello stato catchup, ne serve streaming"),
])
def test_v4_replica_sbagliata_e_segnalata(versione, righe, problema):
    assert esegui(ClusterV4Finto(versione, replica=righe))["problemi"] == [problema]


def test_v4_cluster_non_sano_e_segnalato():
    problemi = esegui(ClusterV4Finto(V4A, fase="Waiting for the instances to become active"))["problemi"]
    assert problemi == ["il cluster db è nella fase «Waiting for the instances to become active», "
                        f"ne serve «{reset.SANO}»"]


def istanza(nome, ruolo, nodo, uid=None):
    p = pod(nome, nodo=nodo, uid=uid)
    p["metadata"]["labels"] = {"cnpg.io/podRole": "instance", reset.RUOLO_ISTANZA: ruolo}
    return p


def test_v4_istanza_ricreata_con_lo_stesso_nome_e_nuova():
    sani_v4 = [istanza("db-1", "primary", DATI, "nuovo-1"), istanza("db-2", "replica", CALCOLO, "nuovo-2"),
               pod("toxiproxy-1", "toxiproxy", DATI), *(pod(f"api-{i}") for i in range(3))]
    assert controlla(sani_v4, V4A, prima={"vecchio-1", "vecchio-2"}) == []
    assert controlla(sani_v4, V4A, prima={"nuovo-1"}) == ["db-1 è un pod di prima del reset: non è stato ricreato"]


def test_v4_istanza_senza_ruolo_e_segnalata():
    pods = [istanza("db-1", "primary", DATI), istanza("db-2", None, CALCOLO), pod("toxiproxy-1", "toxiproxy", DATI),
            *(pod(f"api-{i}") for i in range(3))]
    pods[1]["metadata"]["labels"].pop(reset.RUOLO_ISTANZA)
    assert controlla(pods, V4A) == ["db-2: l'operatore non gli ha ancora dato un ruolo (primario o standby)"]


# --- V5: i worker li comanda KEDA con lo ScaledObject `worker` (#130) ---

V5 = reset.Versione("v5", 3, 1, worker_max=10)


def scaledobject(minimo=1, massimo=10, pronto="True", in_pausa="False"):
    return {"apiVersion": "keda.sh/v1alpha1", "kind": "ScaledObject",
            "metadata": {"name": "worker", "namespace": "default", "uid": "uid-so", "resourceVersion": "77",
                         "labels": {"kintsugi/versione": "v5"}, "finalizers": ["finalizer.keda.sh"],
                         "annotations": {"autoscaling.keda.sh/paused": "true"} if in_pausa == "True" else {}},
            "spec": {"scaleTargetRef": {"name": "worker"}, "minReplicaCount": minimo, "maxReplicaCount": massimo},
            "status": {"conditions": [{"type": "Ready", "status": pronto}, {"type": "Paused", "status": in_pausa}]}}


def autoscaler(minimo=1, massimo=10):
    return {"metadata": {"name": reset.AUTOSCALER}, "spec": {"minReplicas": minimo, "maxReplicas": massimo}}


class ClusterV5Finto(ClusterFinto):
    """Come ClusterFinto per V3, più lo ScaledObject e l'autoscaler di KEDA. Si parte da com'è subito dopo un picco:
    10 worker accesi, tenuti dalla finestra di stabilità dell'autoscaler."""

    def __init__(self, versione=V5, senza_scaledobject=False, pulizia_che_fallisce=False):
        super().__init__(versione)
        self.copie["worker"] = 10
        self.so = None if senza_scaledobject else scaledobject()
        self.hpa = None if senza_scaledobject else autoscaler()
        self.pulizia_che_fallisce = pulizia_che_fallisce
        self.creato = None

    def __call__(self, args: list[str]) -> str:
        comando = " ".join(args)
        if args[:2] == ["get", "scaledobject"]:
            self.registro.append(comando)
            return json.dumps({"items": [self.so] if self.so else []})
        if args[:2] == ["get", "hpa"]:
            self.registro.append(comando)
            return json.dumps({"items": [self.hpa] if self.hpa else []})
        if args[:3] == ["delete", "scaledobject", "worker"]:
            self.registro.append(comando)
            self.so = self.hpa = None  # KEDA cancella l'autoscaler che aveva creato
            return ""
        if args[:2] == ["create", "-f"]:
            self.registro.append(comando)
            with open(args[2], encoding="utf-8") as f:
                self.creato = json.load(f)
            spec = self.creato["spec"]
            self.so = {**self.creato, "status": {"conditions": [{"type": "Ready", "status": "True"}]}}
            self.hpa = autoscaler(spec["minReplicaCount"], spec["maxReplicaCount"])
            return ""
        if self.pulizia_che_fallisce and "TRUNCATE ordini, duplicati" in args:
            raise reset.ErroreReset("psql non risponde")
        return super().__call__(args)


def test_v5_toglie_lo_scaledobject_prima_e_lo_rimette_con_i_worker_al_minimo():
    c = ClusterV5Finto()
    risultato = esegui(c)
    assert risultato["problemi"] == []
    togli = c.indice("delete scaledobject worker")
    spegni = c.indice("scale --replicas=0 deployment/api deployment/worker")
    pulisci = c.indice("TRUNCATE")
    minimo = c.indice("scale --replicas=1 deployment/worker")
    rimetti = c.indice("create -f")
    # l'autoscaler non c'è quando si spengono i worker, e torna quando sono già al minimo
    assert togli < spegni < pulisci < minimo < rimetti
    assert c.copie["worker"] == 1 and c.code == {"ordini": 0, "ordini.falliti": 0}


def test_v5_lo_scaledobject_ricreato_e_quello_acceso_senza_stato_ne_annotazioni():
    c = ClusterV5Finto()
    c.so = scaledobject(in_pausa="True")
    esegui(c)
    assert c.creato == {"apiVersion": "keda.sh/v1alpha1", "kind": "ScaledObject",
                        "metadata": {"name": "worker", "namespace": "default", "labels": {"kintsugi/versione": "v5"}},
                        "spec": {"scaleTargetRef": {"name": "worker"}, "minReplicaCount": 1, "maxReplicaCount": 10}}


def test_v5_senza_scaledobject_si_ferma_prima_di_toccare_qualcosa():
    c = ClusterV5Finto(senza_scaledobject=True)
    with pytest.raises(reset.ErroreReset, match="make v5"):
        esegui(c)
    assert not any(comando.startswith(("scale", "rollout", "exec", "delete")) for comando in c.registro)


def test_v5_se_un_passo_fallisce_lo_scaledobject_si_ricrea_lo_stesso():
    c = ClusterV5Finto(pulizia_che_fallisce=True)
    with pytest.raises(reset.ErroreReset, match="psql non risponde"):
        esegui(c)
    assert c.so is not None and c.creato["metadata"]["name"] == "worker"


@pytest.mark.parametrize("so, hpa, problema", [
    (scaledobject(pronto="False"), autoscaler(), "lo ScaledObject worker non è pronto (Ready: False)"),
    (scaledobject(in_pausa="True"), autoscaler(), "lo ScaledObject worker è in pausa: KEDA non muove i worker"),
    (scaledobject(massimo=8), autoscaler(1, 8), "lo ScaledObject worker va da 1 a 8 worker, config/parametri.yaml da 1 a 10: "
                                               "rifai `make v5`"),
    (scaledobject(), None, f"l'autoscaler {reset.AUTOSCALER} non c'è: KEDA non comanda i worker"),
    (scaledobject(), autoscaler(2, 10), f"l'autoscaler {reset.AUTOSCALER} va da 2 a 10 worker, ne servono da 1 a 10"),
])
def test_v5_autoscaler_sbagliato_e_segnalato(so, hpa, problema):
    problemi = reset.controlla_autoscaler(so, hpa, V5)
    assert problema in problemi and len(problemi) == (2 if so["spec"]["maxReplicaCount"] == 8 else 1)


# --- AWS: una copia dell'API per zona (#204) ---

ZONE = {"items": [{"metadata": {"name": n, "labels": {reset.RUOLO: r, reset.ZONA: z}}}
                  for n, r, z in (("a", "dati", "zona-a"), ("b", "calcolo", "zona-b"), ("c", "calcolo", "zona-c"))]}


def pod_su(app: str, nodo: str, i: int = 0) -> dict:
    return {"metadata": {"name": f"{app}-{i}", "uid": f"{app}-{i}", "labels": {"app": app}}, "spec": {"nodeName": nodo},
            "status": {"conditions": [{"type": "Ready", "status": "True"}]}}


def controlla_v2(nodi_api: str, **opzioni) -> list[str]:
    pods = {"items": [*(pod_su("api", n, i) for i, n in enumerate(nodi_api)), pod_su("db", "a"), pod_su("toxiproxy", "a")]}
    return reset.controlla_pod(pods, ZONE, reset.Versione("v2", 3, 0), set(), **opzioni)


def test_su_aws_le_copie_dell_api_stanno_una_per_zona():
    assert controlla_v2("abc", per_zona=True) == []
    problemi = controlla_v2("abb", per_zona=True)
    assert len(problemi) == 1 and "una per zona" in problemi[0]


def test_in_locale_la_stessa_disposizione_resta_un_problema():
    assert len(controlla_v2("abc")) == 1 and "D0006 lo vuole su calcolo" in controlla_v2("abc")[0]


def test_su_aws_il_database_resta_sul_nodo_dati():
    pods = {"items": [*(pod_su("api", n, i) for i, n in enumerate("abc")), pod_su("db", "b"), pod_su("toxiproxy", "a")]}
    problemi = reset.controlla_pod(pods, ZONE, reset.Versione("v2", 3, 0), set(), per_zona=True)
    assert len(problemi) == 1 and problemi[0].startswith("db-0")


def test_il_reset_da_solo_rifiuta_un_cluster_che_non_e_di_prova(monkeypatch):
    monkeypatch.setattr(reset.sys, "argv", ["reset.py", "--versione", "v2", "--contesto", "produzione"])
    with pytest.raises(SystemExit, match="non è un cluster di prova"):
        reset.main()
