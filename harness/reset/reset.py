"""Reset prima di ogni run (issue #121): riporta V1, V2, V3, V4a, V4s o V5 allo stato iniziale e lo verifica.

    python harness/reset/reset.py --versione v2
    python harness/reset/reset.py --versione v3 --cartella data/locale/<run-id>
    python harness/reset/reset.py --versione v3 --worker 10       V3 con 10 worker fissi (variante della campagna)

Dalla cartella deploy/k8s:  make reset VERSIONE=v2

Il capitolo «Protocollo di misura» chiede che ogni run parta dallo stesso stato e che, se una condizione non è
soddisfatta, il run non parta. Passi, in quest'ordine (ogni ordine ha un motivo, scritto accanto):

  1. spegne l'API e i worker: nessuno scrive più nel database né legge dalla coda mentre si pulisce, e i pod
     vecchi spariscono (un pod in chiusura riceve ancora richieste dal Service: limite del 22/11);
  2. ricrea il database e il broker e li aspetta pronti: un'API partita prima del database resta a 503 per
     circa 2 minuti (limite del 15/11);
  3. svuota le tabelle `ordini` e `duplicati` e le code `ordini` e `ordini.falliti`;
  4. ricrea Toxiproxy, dopo il database: toglie ogni ritardo (#93) e non resta appeso su un database
     cancellato (limite del 24/11);
  5. riaccende l'API e i worker, che partono con tutto il resto già pronto: pod nuovi, con 0 riavvii (il ritardo
     dei riavvii di Kubernetes cresce a ogni crash: limite del 12/11) e collocati come D0006 dice (la
     `nodeAffinity` preferita non rimette a posto un pod già ripartito altrove: limite del 15/11);
  6. controlla tutto e scrive il motivo di ogni controllo fallito.

In V4 (#129) il database è il cluster `db` di CloudNativePG, con primario e standby (D0014). Dopo il guasto F4 il
primario è lo standby promosso, sul nodo `calcolo`, e il vecchio primario è rientrato come standby su `dati`. Al
passo 2 il cluster si cancella, con i suoi pod e i suoi dischi, e si ricrea dalla sua stessa definizione (quella
accesa, non quella del repository, che potrebbe essere cambiata nel frattempo): l'operatore crea per prima
l'istanza che diventa primario, e la preferenza per `dati` la mette lì; lo standby non può che andare su `calcolo`.
Il database nuovo è vuoto. Uno switchover rimetterebbe il primario su `dati`, ma lascerebbe i pod con i riavvii
del guasto e i dati del run. I controlli in più: il primario su `dati` e lo standby su `calcolo`, la replica
attiva (asincrona in V4a, sincrona in V4s) e il cluster «sano» per l'operatore.

In V5 (#130) i worker li comanda KEDA (D0015). Lo ScaledObject `worker` crea un autoscaler di Kubernetes
(`keda-hpa-worker`), che porta i worker da `versioni.worker_v5_min` a `worker_v5_max` secondo la coda e, dopo un
picco, li tiene accesi per `keda.attesa_prima_di_togliere_s`. Il passo 1 spegne i worker, ma con lo ScaledObject
acceso KEDA li riporta al minimo entro `keda.controllo_keda_da_0_a_1_s`, cioè nel mezzo della pulizia (provato il
04/12: un worker di nuovo acceso 19 s dopo lo spegnimento). Per questo, prima del passo 1, lo ScaledObject si
toglie (KEDA cancella da solo il suo autoscaler) e si tiene la sua definizione accesa. Al passo 5 i worker si
accendono al minimo, anche se dopo un picco erano ancora accesi, e lo ScaledObject si ricrea. Si ricrea anche se
un passo nel mezzo fallisce, così la versione non resta senza autoscaler. I controlli in più: lo ScaledObject
pronto e non in pausa, minimo e massimo dei worker come in config/parametri.yaml, l'autoscaler presente con gli
stessi limiti.

In V3 i worker sono `versioni.worker_v3`. La campagna ha anche V3 con 1 e con 10 worker fissi sotto W2, i due
riferimenti di V5 (D0025, #130): con `--worker N` il passo 5 accende N worker e il controllo ne vuole N. Il deploy
resta quello di `make v3`; un reset senza `--worker` li riporta a `worker_v3`.

Esce con codice 0 solo se tutti i controlli passano. La durata si stampa e, con --cartella, si scrive in
`reset.json` accanto agli altri file del run. Tutti i comandi usano il contesto `kind-kintsugi`: non toccano altri
cluster.
"""

import argparse
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

PARAMETRI = Path(__file__).resolve().parents[2] / "config" / "parametri.yaml"
RUOLO = "kintsugi/ruolo"
SELETTORE_POD = "app in (api,worker,db,coda,toxiproxy)"
SELETTORE_ISTANZE = "cnpg.io/cluster=db,cnpg.io/podRole=instance"  # i pod di PostgreSQL in V4 (non quelli dei job)
RUOLO_ISTANZA = "cnpg.io/instanceRole"  # `primary` o `replica`
NODO_DEL_RUOLO = {"primary": "dati", "replica": "calcolo"}  # D0006
SANO = "Cluster in healthy state"  # la fase del cluster quando tutte le istanze sono pronte
SCALEDOBJECT = "worker"  # V5: lo ScaledObject di KEDA sui worker (deploy/k8s/overlays/v5)
AUTOSCALER = "keda-hpa-worker"  # l'autoscaler di Kubernetes che KEDA crea per lo ScaledObject
CODE = ("ordini", "ordini.falliti")
ZONA = "topology.kubernetes.io/zone"
CONTESTO_AWS = "kintsugi-aws"  # il cluster di prova su AWS (deploy/aws/Makefile): l'unico, oltre a kind, che si può azzerare
ATTESA_S = 180  # per ogni passo; il database e il broker, a freddo, possono scaricare un'immagine
ATTESA_CLUSTER_S = 600  # il cluster di PostgreSQL di V4: initdb, primario, poi la copia dello standby (come il Makefile)


class ErroreReset(RuntimeError):
    """Un passo del reset non si può fare, o non finisce in tempo."""


@dataclass(frozen=True)
class Versione:
    nome: str
    api: int  # copie dell'API
    worker: int  # worker (0: la versione non ha la coda); in V5 il minimo di KEDA, quelli accesi dopo il reset
    replica: str = ""  # V4: "asincrona" (V4a) o "sincrona" (V4s); vuota se il database è un Deployment
    istanze: int = 0  # V4: le istanze del cluster di PostgreSQL (primario e standby)
    worker_max: int = 0  # V5: il massimo di KEDA; 0 se i worker sono fissi (nessuno ScaledObject)

    @property
    def dati(self) -> list[str]:
        """I Deployment che stanno sul nodo `dati`, nell'ordine in cui si ricreano (in V4 il database non lo è)."""
        return [*([] if self.replica else ["db"]), *(["coda"] if self.worker else [])]

    @property
    def calcolo(self) -> dict[str, int]:
        """I Deployment che stanno sul nodo `calcolo`, con il numero di copie."""
        return {"api": self.api, **({"worker": self.worker} if self.worker else {})}

    def attesi(self) -> dict[str, tuple[int, str]]:
        """Per ogni componente: quante copie e su quale ruolo di nodo (D0006). In V4 il nodo del database dipende
        dall'istanza (primario su `dati`, standby su `calcolo`): lo controlla `controlla_pod` con NODO_DEL_RUOLO."""
        attesi = {d: (1, "dati") for d in [*self.dati, "toxiproxy"]}
        attesi.update({d: (n, "calcolo") for d, n in self.calcolo.items()})
        if self.replica:
            attesi["db"] = (self.istanze, "per ruolo")
        return attesi


def versione_attesa(nome: str, parametri: dict, worker: int | None = None) -> Versione:
    """Come deve essere la versione dopo il reset, da config/parametri.yaml. `worker` vale solo per V3: le varianti
    con un numero di worker fisso diverso da `versioni.worker_v3` (D0025: V3 con 1 e 10 worker sotto W2)."""
    if worker is not None:
        if nome != "v3":
            raise ErroreReset(f"--worker vale solo per v3 (worker fissi), non per {nome}")
        massimo = parametri["versioni"]["worker_v5_max"]
        if not 1 <= worker <= massimo:
            # Con 10 worker, Prometheus e il resto la memoria di Docker è già al limite (#130).
            raise ErroreReset(f"--worker {worker}: da 1 a {massimo} (versioni.worker_v5_max)")
    copie = parametri["versioni"]["copie_api"]
    if nome == "v1":
        return Versione("v1", 1, 0)
    if nome == "v2":
        return Versione("v2", copie, 0)
    if nome == "v3":
        return Versione("v3", copie, worker or parametri["versioni"]["worker_v3"])
    if nome in ("v4a", "v4s"):
        # Le copie dell'API come in V2; primario e standby (D0014, deploy/k8s/overlays/v4a/db.yaml: `instances: 2`).
        return Versione(nome, copie, 0, "asincrona" if nome == "v4a" else "sincrona", 2)
    if nome == "v5":
        # V3 con i worker comandati da KEDA (D0015): dopo il reset ne resta acceso il minimo.
        return Versione("v5", copie, parametri["versioni"]["worker_v5_min"],
                        worker_max=parametri["versioni"]["worker_v5_max"])
    raise ErroreReset(f"versione {nome}: scegli tra v1, v2, v3, v4a, v4s e v5")


def pronto(pod: dict) -> bool:
    return any(c["type"] == "Ready" and c["status"] == "True" for c in pod.get("status", {}).get("conditions", []))


def in_chiusura(pod: dict) -> bool:
    return bool(pod["metadata"].get("deletionTimestamp"))


def componente(pod: dict) -> str:
    """`app` del pod; le istanze di PostgreSQL di V4 non l'hanno (le crea l'operatore) e sono il database."""
    etichette = pod["metadata"].get("labels", {})
    return "db" if RUOLO_ISTANZA in etichette or "cnpg.io/podRole" in etichette else etichette.get("app", "?")


def controlla_zone(pods_api: list[dict], nodi: dict, copie: int) -> list[str]:
    """AWS: una copia dell'API per zona (report/piano-sessioni-aws.md), al posto della regola «tutte su `calcolo`»."""
    zona_del_nodo = {n["metadata"]["name"]: n["metadata"].get("labels", {}).get(ZONA) for n in nodi["items"]}
    zone = [zona_del_nodo.get(p["spec"].get("nodeName")) for p in pods_api if not in_chiusura(p)]
    if None in zone or len(set(zone)) != copie:
        return [f"le copie dell'API stanno nelle zone {', '.join(sorted(str(z) for z in zone))}: ne serve una per zona"]
    return []


def controlla_pod(pods: dict, nodi: dict, versione: Versione, uid_prima: set[str], per_zona: bool = False) -> list[str]:
    """I controlli sui pod, dall'uscita di `kubectl get pods -o json` e `get nodes -o json`. Un problema per riga.
    Con `per_zona` (AWS) le copie dell'API devono stare una per zona e non sul nodo `calcolo`.

    Un pod di prima del reset si riconosce dall'uid e non dal nome: CloudNativePG ricrea le istanze con lo stesso
    nome (`db-1`, `db-2`)."""
    ruolo_del_nodo = {n["metadata"]["name"]: n["metadata"].get("labels", {}).get(RUOLO) for n in nodi["items"]}
    per_componente: dict[str, list[dict]] = {}
    problemi = []
    for pod in pods["items"]:
        nome = pod["metadata"]["name"]
        app = componente(pod)
        per_componente.setdefault(app, []).append(pod)
        if in_chiusura(pod):
            problemi.append(f"{nome} è ancora in chiusura")
            continue
        if pod["metadata"].get("uid") in uid_prima:
            problemi.append(f"{nome} è un pod di prima del reset: non è stato ricreato")
        riavvii = sum(c["restartCount"] for c in pod.get("status", {}).get("containerStatuses", []))
        if riavvii:
            problemi.append(f"{nome} ha {riavvii} riavvii, ne servono 0")
        if not pronto(pod):
            problemi.append(f"{nome} non è pronto")
        atteso = versione.attesi().get(app)
        if atteso and not (per_zona and app == "api"):
            nodo = pod["spec"].get("nodeName")
            if atteso[1] == "per ruolo":
                istanza = pod["metadata"]["labels"].get(RUOLO_ISTANZA)
                if istanza not in NODO_DEL_RUOLO:
                    problemi.append(f"{nome}: l'operatore non gli ha ancora dato un ruolo (primario o standby)")
                    continue
                ruolo = NODO_DEL_RUOLO[istanza]
                cosa = "il primario" if istanza == "primary" else "lo standby"
                if ruolo_del_nodo.get(nodo) != ruolo:
                    problemi.append(f"{nome} è {cosa} e sta sul nodo {nodo} (ruolo {ruolo_del_nodo.get(nodo)}), "
                                    f"D0006 lo vuole su {ruolo}")
            elif ruolo_del_nodo.get(nodo) != atteso[1]:
                problemi.append(f"{nome} sta sul nodo {nodo} (ruolo {ruolo_del_nodo.get(nodo)}), D0006 lo vuole su {atteso[1]}")
    for app, (copie, _) in versione.attesi().items():
        n = sum(1 for p in per_componente.get(app, []) if not in_chiusura(p))
        if n != copie:
            problemi.append(f"{app}: {n} copie, ne servono {copie}")
    if per_zona:
        problemi += controlla_zone(per_componente.get("api", []), nodi, versione.api)
    for app in per_componente:
        if app not in versione.attesi():
            problemi.append(f"{app}: c'è un componente che questa versione non ha")
    return problemi


def messaggi_per_coda(uscita: str) -> dict[str, int]:
    """`rabbitmqctl list_queues name messages`: righe «nome numero», le altre (titoli, avvisi) si ignorano."""
    code = {}
    for riga in uscita.splitlines():
        campi = riga.split()
        if len(campi) == 2 and campi[1].isdigit():
            code[campi[0]] = int(campi[1])
    return code


def toxic_presenti(proxy: dict) -> list[str]:
    """I nomi dei «toxic» (ritardi e altri guasti) attivi, da `GET /proxies/postgres` di Toxiproxy."""
    return [t["name"] for t in proxy.get("toxics", [])]


def definizione_da_ricreare(oggetto: dict) -> dict:
    """Un oggetto acceso (`kubectl get … -o json`: il cluster di PostgreSQL di V4, lo ScaledObject di V5) ridotto
    alla sua definizione, da ricreare: senza stato, uid, versione e date, che appartengono all'oggetto vecchio e
    farebbero rifiutare la creazione, e senza annotazioni (una pausa di KEDA, per esempio, non resta)."""
    m = oggetto["metadata"]
    metadati = {"name": m["name"], "labels": m.get("labels", {})}
    if m.get("namespace"):
        metadati["namespace"] = m["namespace"]
    return {"apiVersion": oggetto["apiVersion"], "kind": oggetto["kind"], "metadata": metadati, "spec": oggetto["spec"]}


def controlla_replica(righe: str, versione: Versione) -> list[str]:
    """Le righe «stato|tipo» di `pg_stat_replication` sul primario: uno standby che riceve le scritture in continuo
    (`streaming`), asincrono in V4a, sincrono in V4s (con `method: any` PostgreSQL lo chiama `quorum`)."""
    standby = [r.split("|") for r in righe.splitlines() if r.strip()]
    attesi = versione.istanze - 1
    if len(standby) != attesi:
        return [f"il primario ha {len(standby)} standby collegati, ne servono {attesi}"]
    tipi = {"asincrona": {"async"}, "sincrona": {"sync", "quorum"}}[versione.replica]
    problemi = []
    for stato, tipo in standby:
        if stato != "streaming":
            problemi.append(f"uno standby è nello stato {stato}, ne serve streaming")
        if tipo not in tipi:
            problemi.append(f"la replica è {tipo}, in {versione.nome.capitalize()} deve essere {versione.replica}")
    return problemi


def condizioni(oggetto: dict) -> dict[str, str]:
    """Le condizioni di un oggetto di Kubernetes: tipo -> stato («True», «False», «Unknown»)."""
    return {c["type"]: c["status"] for c in oggetto.get("status", {}).get("conditions", [])}


def controlla_autoscaler(scaledobject: dict, autoscaler: dict | None, versione: Versione) -> list[str]:
    """V5: lo ScaledObject di KEDA (`get scaledobject worker -o json`) e l'autoscaler che ha creato (None se non c'è)
    devono comandare i worker tra il minimo e il massimo di config/parametri.yaml."""
    problemi = []
    stato = condizioni(scaledobject)
    if stato.get("Ready") != "True":
        problemi.append(f"lo ScaledObject {SCALEDOBJECT} non è pronto (Ready: {stato.get('Ready')})")
    if stato.get("Paused") == "True":
        problemi.append(f"lo ScaledObject {SCALEDOBJECT} è in pausa: KEDA non muove i worker")
    spec = scaledobject.get("spec", {})
    limiti = (spec.get("minReplicaCount"), spec.get("maxReplicaCount"))
    if limiti != (versione.worker, versione.worker_max):
        problemi.append(f"lo ScaledObject {SCALEDOBJECT} va da {limiti[0]} a {limiti[1]} worker, config/parametri.yaml "
                        f"da {versione.worker} a {versione.worker_max}: rifai `make v5`")
    if autoscaler is None:
        problemi.append(f"l'autoscaler {AUTOSCALER} non c'è: KEDA non comanda i worker")
    elif (autoscaler["spec"].get("minReplicas"), autoscaler["spec"].get("maxReplicas")) != (versione.worker, versione.worker_max):
        problemi.append(f"l'autoscaler {AUTOSCALER} va da {autoscaler['spec'].get('minReplicas')} a "
                        f"{autoscaler['spec'].get('maxReplicas')} worker, ne servono da {versione.worker} a {versione.worker_max}")
    return problemi


def aspetta(condizione, cosa: str, attesa_s: float = ATTESA_S) -> None:
    scadenza = time.monotonic() + attesa_s
    while not condizione():
        if time.monotonic() > scadenza:
            raise ErroreReset(f"{cosa}: non è successo entro {attesa_s:g} s")
        time.sleep(1)


class Reset:
    """Un reset: tiene il `kubectl` (una funzione che prende la lista di argomenti e dà l'uscita)."""

    def __init__(self, kubectl, versione: Versione, ingresso: str | None = None, risponde=None,
                 per_zona: bool = False):
        self.k = kubectl
        self.v = versione
        self.ingresso = ingresso
        self.per_zona = per_zona  # AWS: una copia dell'API per zona
        self.risponde = risponde or risponde_http

    def pods(self) -> dict:
        pods = json.loads(self.k(["get", "pods", "-l", SELETTORE_POD, "-o", "json"]))
        if self.v.replica:
            pods["items"] += json.loads(self.k(["get", "pods", "-l", SELETTORE_ISTANZE, "-o", "json"]))["items"]
        return pods

    def cluster(self) -> dict:
        return json.loads(self.k(["get", "cluster", "db", "-o", "json"]))

    def psql(self) -> list[str]:
        """Come lanciare psql sul database: nel Deployment `db`, o in V4 nel pod del primario, come superutente
        (l'utente dell'app, da dentro il pod, non ha l'accesso locale di CloudNativePG)."""
        if self.v.replica:
            primario = self.cluster().get("status", {}).get("currentPrimary")
            if not primario:
                raise ErroreReset("il cluster db non dice qual è il primario")
            return ["exec", primario, "-c", "postgres", "--", "psql", "-d", "kintsugi", "-v", "ON_ERROR_STOP=1"]
        return ["exec", "deploy/db", "--", "psql", "-U", "kintsugi", "-d", "kintsugi", "-v", "ON_ERROR_STOP=1"]

    def ricrea_cluster_db(self) -> None:
        """V4: cancella il cluster di PostgreSQL con pod e dischi e lo ricrea dalla stessa definizione."""
        definizione = definizione_da_ricreare(self.cluster())
        self.k(["delete", "cluster", "db", "--cascade=foreground", "--wait", f"--timeout={ATTESA_S}s"])
        self.crea(definizione)
        self.k(["wait", "--for=condition=Ready", "cluster/db", f"--timeout={ATTESA_CLUSTER_S}s"])

    def crea(self, definizione: dict) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as f:
            json.dump(definizione, f)
            f.flush()
            self.k(["create", "-f", f.name])

    def scaledobject(self) -> dict | None:
        """V5: lo ScaledObject dei worker, o None se non c'è."""
        trovati = [s for s in json.loads(self.k(["get", "scaledobject", "-o", "json"]))["items"]
                   if s["metadata"]["name"] == SCALEDOBJECT]
        return trovati[0] if trovati else None

    def autoscaler(self) -> dict | None:
        """V5: l'autoscaler che KEDA ha creato per lo ScaledObject, o None se non c'è."""
        trovati = [h for h in json.loads(self.k(["get", "hpa", "-o", "json"]))["items"] if h["metadata"]["name"] == AUTOSCALER]
        return trovati[0] if trovati else None

    def togli_autoscaler(self) -> dict:
        """V5: toglie lo ScaledObject, aspetta che KEDA cancelli il suo autoscaler e dà la definizione per ricrearlo."""
        scaledobject = self.scaledobject()
        if scaledobject is None:
            raise ErroreReset(f"lo ScaledObject {SCALEDOBJECT} non c'è: V5 non è accesa per intero, rifai `make v5`")
        definizione = definizione_da_ricreare(scaledobject)
        self.k(["delete", "scaledobject", SCALEDOBJECT, "--wait", f"--timeout={ATTESA_S}s"])
        aspetta(lambda: self.autoscaler() is None, f"KEDA non cancella l'autoscaler {AUTOSCALER}")
        return definizione

    def rimetti_autoscaler(self, definizione: dict) -> None:
        """V5: ricrea lo ScaledObject e aspetta che sia pronto, con il suo autoscaler nuovo."""
        self.crea(definizione)

        def pronto_con_autoscaler() -> bool:
            scaledobject = self.scaledobject()
            return bool(scaledobject) and condizioni(scaledobject).get("Ready") == "True" and self.autoscaler() is not None

        aspetta(pronto_con_autoscaler, f"lo ScaledObject {SCALEDOBJECT} ricreato non è pronto")

    def rimetti_dopo_un_errore(self, definizione: dict) -> None:
        """V5: un passo del reset è fallito con lo ScaledObject tolto. Si prova a ricrearlo, perché V5 non resti senza
        autoscaler per il reset dopo; se non riesce, conta l'errore di prima, che dice perché il reset si è fermato."""
        try:
            self.crea(definizione)
        except Exception:  # noqa: BLE001
            pass

    def spenti(self, selettore: str) -> bool:
        return not json.loads(self.k(["get", "pods", "-l", selettore, "-o", "json"]))["items"]

    def senza_pod_in_chiusura(self) -> bool:
        return not any(in_chiusura(p) for p in self.pods()["items"])

    def spegni_calcolo(self) -> None:
        self.k(["scale", "--replicas=0", *[f"deployment/{d}" for d in self.v.calcolo]])
        aspetta(lambda: self.spenti("app in (api,worker)"), "i pod dell'API e dei worker non spariscono")

    def ricrea(self, deployment: list[str]) -> None:
        self.k(["rollout", "restart", *[f"deployment/{d}" for d in deployment]])
        for d in deployment:
            self.k(["rollout", "status", f"deployment/{d}", f"--timeout={ATTESA_S}s"])
        aspetta(self.senza_pod_in_chiusura, f"i pod vecchi di {', '.join(deployment)} non spariscono")

    def pulisci(self) -> None:
        self.k([*self.psql(), "-c", "TRUNCATE ordini, duplicati"])  # in V4 il database è nuovo: non cambia nulla
        if self.v.worker:
            presenti = messaggi_per_coda(self.k(["exec", "deploy/coda", "--", "rabbitmqctl", "list_queues", "name", "messages"]))
            for coda in CODE:
                if coda in presenti:
                    self.k(["exec", "deploy/coda", "--", "rabbitmqctl", "purge_queue", coda])

    def accendi_calcolo(self) -> None:
        for d, copie in self.v.calcolo.items():
            self.k(["scale", f"--replicas={copie}", f"deployment/{d}"])
        for d in self.v.calcolo:
            self.k(["rollout", "status", f"deployment/{d}", f"--timeout={ATTESA_S}s"])
        if self.ingresso:
            # Il Service ci mette un attimo a conoscere i pod nuovi: con una sola copia (V1) i primi ordini si
            # perderebbero. Si aspetta che l'ingresso risponda tre volte di fila.
            consecutive = []

            def risponde_di_fila() -> bool:
                consecutive.append(self.risponde(self.ingresso))
                del consecutive[:-3]
                return len(consecutive) == 3 and all(consecutive)

            aspetta(risponde_di_fila, f"l'ingresso {self.ingresso} non risponde", 60)

    def controlli(self, uid_prima: set[str]) -> list[str]:
        problemi = controlla_pod(self.pods(), json.loads(self.k(["get", "nodes", "-o", "json"])), self.v, uid_prima,
                                 self.per_zona)
        if self.v.replica:
            stato = self.cluster().get("status", {})
            if stato.get("phase") != SANO:
                problemi.append(f"il cluster db è nella fase «{stato.get('phase')}», ne serve «{SANO}»")
            if stato.get("currentPrimary") != stato.get("targetPrimary"):
                problemi.append(f"il cluster db sta cambiando primario ({stato.get('currentPrimary')} → "
                                f"{stato.get('targetPrimary')})")
            problemi += controlla_replica(self.k([*self.psql(), "-tAc", "select state, sync_state from pg_stat_replication"]),
                                          self.v)
        for tabella in ("ordini", "duplicati"):
            righe = self.k([*self.psql(), "-tAc", f"select count(*) from {tabella}"]).strip()
            if righe != "0":
                problemi.append(f"la tabella {tabella} ha {righe} righe, ne servono 0")
        if self.v.worker:
            presenti = messaggi_per_coda(self.k(["exec", "deploy/coda", "--", "rabbitmqctl", "list_queues", "name", "messages"]))
            for coda in CODE:
                if presenti.get(coda, 0) != 0:
                    problemi.append(f"la coda {coda} ha {presenti[coda]} messaggi, ne servono 0")
        proxy = json.loads(self.k(["get", "--raw", "/api/v1/namespaces/default/services/toxiproxy:api/proxy/proxies/postgres"]))
        if toxic_presenti(proxy):
            problemi.append(f"Toxiproxy ha ancora dei toxic: {', '.join(toxic_presenti(proxy))}")
        if self.v.worker_max:
            scaledobject = self.scaledobject()
            problemi += (controlla_autoscaler(scaledobject, self.autoscaler(), self.v) if scaledobject
                         else [f"lo ScaledObject {SCALEDOBJECT} non c'è: KEDA non comanda i worker"])
        return problemi

    def esegui(self) -> dict:
        """Il reset intero. Alza ErroreReset se un passo non si può fare; altrimenti dà i controlli falliti."""
        inizio = time.time()
        uid_prima = {p["metadata"]["uid"] for p in self.pods()["items"]}
        scaledobject = self.togli_autoscaler() if self.v.worker_max else None
        try:
            self.spegni_calcolo()
            if self.v.replica:
                self.ricrea_cluster_db()
            if self.v.dati:
                self.ricrea(self.v.dati)
            self.pulisci()
            self.ricrea(["toxiproxy"])
            self.accendi_calcolo()  # in V5 i worker al minimo: lo ScaledObject li trova già lì
        except BaseException:
            if scaledobject is not None:
                self.rimetti_dopo_un_errore(scaledobject)
            raise
        if scaledobject is not None:
            self.rimetti_autoscaler(scaledobject)
        problemi = self.controlli(uid_prima)
        fine = time.time()
        return {"versione": self.v.nome, "ts_inizio": inizio, "ts_fine": fine, "durata_s": round(fine - inizio, 1),
                "problemi": problemi}


def risponde_http(indirizzo: str) -> bool:
    try:
        with urllib.request.urlopen(indirizzo.rstrip("/") + "/readyz", timeout=2) as risposta:
            return risposta.status == 200
    except OSError:
        return False


def leggi_parametri() -> dict:
    try:
        import yaml
    except ImportError:
        sys.exit("serve PyYAML per leggere le copie da config/parametri.yaml: pip install pyyaml")
    with open(PARAMETRI, encoding="utf-8") as f:
        return yaml.safe_load(f)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--versione", required=True, choices=["v1", "v2", "v3", "v4a", "v4s", "v5"])
    parser.add_argument("--worker", type=int, default=None,
                        help="solo v3: quanti worker accendere al posto di versioni.worker_v3 (le varianti 1 e 10 worker)")
    parser.add_argument("--cartella", default=None, help="cartella del run: ci si scrive reset.json")
    parser.add_argument("--ingresso", default="http://localhost:8080", help="indirizzo dell'API dal computer")
    parser.add_argument("--contesto", default="kind-kintsugi")
    argomenti = parser.parse_args()
    if not argomenti.contesto.startswith("kind-") and argomenti.contesto != CONTESTO_AWS:
        sys.exit(f"errore: il contesto {argomenti.contesto} non è un cluster di prova: il reset cancella i dati")

    def kubectl(parametri: list[str]) -> str:
        return subprocess.run(["kubectl", "--context", argomenti.contesto, *parametri],
                              check=True, capture_output=True, text=True).stdout

    try:
        versione = versione_attesa(argomenti.versione, leggi_parametri(), argomenti.worker)
        risultato = Reset(kubectl, versione, argomenti.ingresso, per_zona=argomenti.contesto == CONTESTO_AWS).esegui()
    except (ErroreReset, subprocess.CalledProcessError, FileNotFoundError) as errore:
        sys.exit(f"errore: {getattr(errore, 'stderr', None) or errore}")
    if argomenti.cartella:
        cartella = Path(argomenti.cartella)
        cartella.mkdir(parents=True, exist_ok=True)
        (cartella / "reset.json").write_text(json.dumps(risultato, indent=2) + "\n", encoding="utf-8")
    for problema in risultato["problemi"]:
        print(f"FALLITO  {problema}", file=sys.stderr)
    stato = "completato" if not risultato["problemi"] else "NON riuscito"
    print(f"reset {risultato['versione']} {stato} in {risultato['durata_s']:g} s")
    sys.exit(1 if risultato["problemi"] else 0)


if __name__ == "__main__":
    main()
