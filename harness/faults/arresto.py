"""Guasti F1-F4 e F7: arresto improvviso (SIGKILL) o blocco (SIGSTOP) di un componente, mandato dal suo nodo.

    python harness/faults/arresto.py --cartella data/locale/<run-id>                 # F1, una copia dell'API
    python harness/faults/arresto.py --cartella data/locale/<run-id> --guasto F2     # tutti i worker (V3)
    python harness/faults/arresto.py --cartella data/locale/<run-id> --guasto F3     # il broker (V3)
    python harness/faults/arresto.py --cartella data/locale/<run-id> --guasto F4     # il database (V1-V4)
    python harness/faults/arresto.py --cartella data/locale/<run-id> --guasto F7     # blocca una copia dell'API (V2)
    python harness/faults/arresto.py --cartella data/locale/<run-id> --pod api-7694fd4cc7-85655

Ogni guasto (tabella GUASTI) dice quali pod colpire e quale container deve trovarci: il kill va al processo
principale di quel container (PostgreSQL, RabbitMQ, l'API o un worker). Toxiproxy non è mai un bersaglio:
ha un altro selettore e un altro container (#93).

**Il guasto F4 in V4** (database replicato da CloudNativePG, #129). Il capitolo «Guasti» chiede il SIGKILL al
processo principale del pod del primario, il gestore dell'istanza. Da solo non basta: il container riparte nello
stesso pod in circa 1 s e il failover non parte (provato su V4a il 04/12). Si applica quindi l'eccezione di D0016:
dopo il SIGKILL, mandato dal nodo come negli altri guasti, il pod del primario si cancella subito in modo forzato
(`kubectl delete pod --force --grace-period=0`), così non riparte sul posto. La sola cancellazione, usata fino al
07/12, non è un crash: PostgreSQL riceve un tempo di chiusura, continua a rispondere per circa 2 s e a volte si
spegne con ordine, liberando il lucchetto del primario (diario `2026-12-04-v4-failover.md`). Lo script aspetta poi
che l'operatore promuova lo standby e che il cluster torni «sano» (il vecchio primario rientra come standby).
In `guasto.json` ci sono `metodo`, il primario di prima e quello di dopo con i loro nodi, `cancellazione_dopo_s`
(quanto dopo il kill è tornato il comando di cancellazione) e quando la promozione e il cluster sano sono stati
visti (letti ogni 0,5 s: in ritardo sul vero di al massimo una lettura). `ts_guasto` e `ts_conferma` sono prima e
dopo il kill, come negli altri guasti.

Il segnale parte dal nodo di kind (`docker exec` nel suo container) e non con `kubectl delete pod`,
che è una terminazione ordinata e non un guasto (D0016). Dentro il container il processo ha PID 1 e
il kernel scarterebbe il SIGKILL; dal nodo il processo ha un altro PID e il segnale arriva.

L'istante del guasto si prende sull'orologio del computer, lo stesso di `client.csv`, così
`analysis/fermo.py` sottrae istanti dello stesso orologio. Un `docker exec` costa da 0,1 a 0,3 s:
per questo la shell nel nodo si apre e si scalda prima, e al momento del guasto riceve solo il
comando di kill. Si scrivono gli istanti subito prima e subito dopo quel comando (la loro
differenza è l'incertezza) e l'istante letto dall'orologio del nodo, che fa da controllo dello
sfasamento tra computer e macchina virtuale di Docker (D0005).

`ts_guasto` è l'istante prima del comando, quindi il limite inferiore: il kill avviene tra
`ts_guasto` e `ts_conferma`. Chi sottrae `ts_guasto` ottiene un fermo più lungo del vero di al
massimo `incertezza_s`, mai più corto. Si è scelto il limite e non il punto medio perché non si sa
quanta parte del ritardo di `docker exec` sta prima del kill e quanta dopo.

Con più bersagli (F2: tutti i worker) i PID si cercano tutti prima e ogni nodo riceve un solo comando, che
li uccide insieme. `ts_guasto` è prima del primo comando, `ts_conferma` dopo l'ultimo: l'incertezza comprende
la distanza tra il primo e l'ultimo kill. Sull'orologio del nodo, `ts_nodo` è prima del primo kill e
`ts_nodo_ultimo` dopo l'ultimo.

Dopo il kill lo script aspetta che ogni container riparta nello stesso pod (riavviato, non
ricreato) e scrive tutto in `guasto.json` nella cartella del run. Esce con codice 1 se qualcosa
non torna: nessun pod, pod ricreato invece che riavviato, nessun riavvio entro l'attesa.

Il guasto F7 manda SIGSTOP: il processo resta in vita ma non risponde, e Kubernetes se ne accorge solo dalle
sonde (D0007). Lo script registra quando la copia esce dagli endpoint del Service (`ts_fuori_dal_service`, la
readiness l'ha esclusa: lì finisce il fermo di V2) e quando la liveness l'ha fatta ripartire. Il riavvio
arriva tardi: Kubernetes manda prima SIGTERM, che un processo fermo non riceve, e il SIGKILL solo dopo il
tempo di chiusura del pod (30 s). Gli istanti dopo il guasto si leggono con kubectl ogni 0,2 s: sono in
ritardo sul vero di al massimo una lettura (circa 0,3 s).
"""

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path


class ErroreGuasto(RuntimeError):
    """Il guasto non si può provocare o non ha avuto l'effetto atteso."""


@dataclass(frozen=True)
class Guasto:
    """Un guasto del capitolo «Guasti»: quali pod colpire, quale container deve esserci, con quale segnale."""
    nome: str
    selettore: str
    container: str
    tutti: bool  # tutti i pod del selettore (F2) o uno solo
    descrizione: str
    segnale: str = "KILL"
    service: str | None = None  # con un blocco: il Service da cui la copia deve uscire


GUASTI = {g.nome: g for g in [
    Guasto("F1", "app=api", "api", False, "una copia dell'API"),
    Guasto("F2", "app=worker", "worker", True, "tutti i worker"),
    Guasto("F3", "app=coda", "rabbitmq", False, "il broker"),
    Guasto("F4", "app=db", "postgres", False, "il database (in V4 il primario)"),
    Guasto("F7", "app=api", "api", False, "blocca una copia dell'API", segnale="STOP", service="api"),
]}

SELETTORE_PRIMARIO = "cnpg.io/cluster=db,cnpg.io/instanceRole=primary"  # V4: il pod del primario di CloudNativePG
METODO_V4 = ("SIGKILL al gestore dell'istanza del primario e subito cancellazione forzata del pod (kubectl delete pod "
             "--force --grace-period=0), perché non riparta nello stesso pod: eccezione di D0016")
SANO = "Cluster in healthy state"  # la fase del cluster di CloudNativePG con tutte le istanze pronte


@dataclass(frozen=True)
class Bersaglio:
    pod: str
    pod_uid: str
    nodo: str
    container: str
    container_id: str
    riavvii: int


def _stato(pod: dict, container: str | None) -> dict | None:
    stati = pod.get("status", {}).get("containerStatuses") or []
    if container is None:
        return stati[0] if stati else None
    return next((s for s in stati if s["name"] == container), None)


def _bersaglio(pod: dict, stato: dict) -> Bersaglio:
    return Bersaglio(
        pod=pod["metadata"]["name"],
        pod_uid=pod["metadata"]["uid"],
        nodo=pod["spec"]["nodeName"],
        container=stato["name"],
        container_id=stato["containerID"].split("://", 1)[-1],
        riavvii=stato["restartCount"],
    )


def scegli_bersagli(pods: dict, container: str | None = None, nome: str | None = None,
                    tutti: bool = False) -> list[Bersaglio]:
    """I pod da colpire, dall'uscita di `kubectl get pods -o json`, in ordine alfabetico.

    Contano solo i pod non in chiusura: dopo un rollout il pod vecchio risulta ancora «running» per qualche
    secondo, ma sta già terminando. Ogni pod deve avere il container `container` (se dato) in esecuzione.
    Con `tutti` si colpiscono tutti, e un pod con il container fermo è un errore: non sarebbero più tutti.
    Altrimenti si prende il pod `nome` o il primo in ordine alfabetico, così la scelta non dipende
    dall'ordine in cui kubectl li elenca.
    """
    vivi = sorted((p for p in pods.get("items", []) if not p["metadata"].get("deletionTimestamp")),
                  key=lambda p: p["metadata"]["name"])
    if nome is not None:
        vivi = [p for p in vivi if p["metadata"]["name"] == nome]
    candidati, fermi = [], []
    for pod in vivi:
        stato = _stato(pod, container)
        if stato is not None and "running" in stato.get("state", {}):
            candidati.append(_bersaglio(pod, stato))
        else:
            fermi.append(pod["metadata"]["name"])
    if tutti and fermi:
        raise ErroreGuasto(f"non tutti i pod sono in esecuzione ({', '.join(fermi)}): non si colpirebbero tutti")
    if not candidati:
        cosa = f"il pod {nome}" if nome else "nessun pod"
        dove = f" con il container {container}" if container else " con il container"
        raise ErroreGuasto(f"{cosa}{dove} in esecuzione: niente da colpire")
    return candidati if tutti else candidati[:1]


def scegli_bersaglio(pods: dict, nome: str | None = None) -> Bersaglio:
    """Un pod solo, il primo o quello di nome `nome`, con il suo primo container (per avvio.py)."""
    return scegli_bersagli(pods, nome=nome)[0]


class ShellNelNodo:
    """Una shell aperta in anticipo nel container di un nodo di kind, a cui si mandano comandi."""

    def __init__(self, nodo: str):
        self._apri(["docker", "exec", "-i", nodo, "sh"])

    def _apri(self, argomenti: list[str]) -> None:
        self._processo = subprocess.Popen(
            argomenti,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
            # In una sessione sua: il Ctrl-C del terminale non la chiude (latenza.py la usa per togliere il guasto).
            start_new_session=True)

    def comando(self, riga: str) -> str:
        """Esegue `riga` e restituisce la prima riga che stampa (ogni comando ne stampa una)."""
        self._processo.stdin.write(riga + "\n")
        self._processo.stdin.flush()
        risposta = self._processo.stdout.readline()
        if not risposta:
            raise ErroreGuasto(f"la shell nel nodo si è chiusa durante: {riga}")
        return risposta.strip()

    def chiudi(self) -> None:
        """Chiude la shell. Se non esce entro 10 s la si uccide: il kill è già stato mandato
        e un errore qui farebbe perdere gli istanti del guasto, che si scrivono dopo."""
        self._processo.stdin.close()
        try:
            self._processo.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._processo.kill()
            self._processo.wait()


class ShellNelPod(ShellNelNodo):
    """La stessa shell su un cluster i cui nodi non sono container (AWS, #204): si apre nel pod `nodo` di quel nodo
    (deploy/aws/k8s/strumenti/nodo.yaml), che vede i processi del nodo. Lì non c'è `crictl`: il PID si cerca in /proc."""

    def __init__(self, nodo: str, contesto: str):
        base = ["kubectl", "--context", contesto, "-n", "strumenti"]
        pod = subprocess.run([*base, "get", "pods", "-l", "app=nodo", "--field-selector",
                              f"spec.nodeName={nodo},status.phase=Running", "-o", "jsonpath={.items[*].metadata.name}"],
                             check=True, capture_output=True, text=True, timeout=30).stdout.split()
        if len(pod) != 1:
            raise ErroreGuasto(f"sul nodo {nodo} serve un pod `nodo` acceso, ce ne sono {len(pod)}: make componenti (deploy/aws)")
        self._apri([*base, "exec", "-i", pod[0], "--", "sh"])

    @staticmethod
    def comando_pid(container_id: str) -> str:
        """Tra i processi del container (dal cgroup), quello che dentro il container ha il PID 1 (ultimo campo di NSpid)."""
        return (f"echo \"$(for f in $(grep -ls {container_id} /proc/[0-9]*/cgroup); do p=${{f%/cgroup}}; "
                "[ \"$(sed -n 's/^NSpid:.*[[:space:]]//p' $p/status 2>/dev/null)\" = 1 ] && echo ${p#/proc/}; done | head -1)\"")


def comando_pid_crictl(container_id: str) -> str:
    # `echo "$(…)"` stampa sempre una riga, anche se crictl non stampa nulla: la shell non resta in attesa.
    return (f"echo \"$(crictl inspect --output go-template --template '{{{{.info.pid}}}}' {container_id}"
            " 2>/dev/null)\"")


def pid_nel_nodo(shell, container_id: str) -> int:
    """Il PID del processo principale del container, visto dal nodo (non 1 come dentro il container)."""
    risposta = shell.comando(getattr(shell, "comando_pid", comando_pid_crictl)(container_id))
    pid = int(risposta) if risposta.isdigit() else 0
    if pid <= 1:
        raise ErroreGuasto(f"PID del container {container_id[:12]} non trovato nel nodo ({risposta!r})")
    return pid


def nome_del_processo(shell, pid: int) -> str:
    """Il nome del programma con quel PID (per esempio `postgres`, `beam.smp`): finisce in guasto.json."""
    return shell.comando(f"echo \"$(cat /proc/{pid}/comm 2>/dev/null)\"")


def manda_segnale(shell, colpi: list[tuple[int, str]], segnale: str = "KILL", orologio=time.time) -> dict:
    """Manda `segnale` a tutti i PID di `colpi` (coppie PID, container) con un solo comando nel nodo.

    Restituisce gli istanti (secondi dall'epoca): `prima` e `dopo` il comando sul computer, `nodo` prima
    del primo kill e `nodo_fine` dopo l'ultimo, sull'orologio del nodo. Il comando ricontrolla che ogni PID
    sia ancora del suo container (dal cgroup): tra la ricerca del PID e il kill il container potrebbe essere
    ripartito, e il PID dato a un altro processo. Se un controllo fallisce, non parte nessun kill.
    """
    controlli = " && ".join(f"grep -q {cid} /proc/{pid}/cgroup 2>/dev/null" for pid, cid in colpi)
    pids = " ".join(str(pid) for pid, _ in colpi)
    riga = (f"{controlli} && t=$(date +%s.%N) && kill -{segnale} {pids}"
            f" && echo \"ok $t $(date +%s.%N)\" || echo fallito")
    prima = orologio()
    risposta = shell.comando(riga)
    dopo = orologio()
    parti = risposta.split()
    if len(parti) != 3 or parti[0] != "ok":
        raise ErroreGuasto(f"il segnale {segnale} ai PID {pids} non è riuscito ({risposta!r})")
    return {"prima": prima, "dopo": dopo, "nodo": float(parti[1]), "nodo_fine": float(parti[2])}


def stato_del_pod(kubectl, pod: str) -> dict:
    return json.loads(kubectl(["get", "pod", pod, "-o", "json"]))


def fuori_dal_service(slices: dict, pod: str) -> bool:
    """Vero se nessun endpoint pronto del Service è `pod`, da `kubectl get endpointslices -o json`."""
    return not any(e.get("targetRef", {}).get("name") == pod and e.get("conditions", {}).get("ready")
                   for s in slices.get("items", []) for e in s.get("endpoints") or [])


def aspetta_fuori_dal_service(kubectl, service: str, pod: str, attesa_s: float, pausa_s: float = 0.2,
                              orologio=time.monotonic, ora=time.time, dormi=time.sleep) -> float:
    """Aspetta che la readiness escluda `pod` dal Service; restituisce l'istante (orologio del computer)."""
    scadenza = orologio() + attesa_s
    while True:
        slices = json.loads(kubectl(["get", "endpointslices", "-l", f"kubernetes.io/service-name={service}",
                                     "-o", "json"]))
        if fuori_dal_service(slices, pod):
            return ora()
        if orologio() >= scadenza:
            raise ErroreGuasto(f"{pod} è ancora tra gli endpoint pronti del Service {service} dopo {attesa_s:g} s")
        dormi(pausa_s)


def aspetta_riavvio(kubectl, bersaglio: Bersaglio, attesa_s: float, pausa_s: float = 0.5,
                    orologio=time.monotonic, dormi=time.sleep) -> dict:
    """Aspetta che il container riparta nello stesso pod; restituisce il suo nuovo stato."""
    scadenza = orologio() + attesa_s
    while True:
        pod = stato_del_pod(kubectl, bersaglio.pod)
        if pod["metadata"]["uid"] != bersaglio.pod_uid:
            raise ErroreGuasto(f"il pod {bersaglio.pod} è stato ricreato, non riavviato")
        stato = _stato(pod, bersaglio.container)
        if stato["restartCount"] > bersaglio.riavvii and "running" in stato.get("state", {}):
            return stato
        if orologio() >= scadenza:
            # Il caso tipico è il back-off di Kubernetes: dopo crash ravvicinati l'attesa prima
            # del riavvio raddoppia (10, 20, 40, 80 s… fino a 5 minuti).
            raise ErroreGuasto(f"il container di {bersaglio.pod} non è ripartito entro {attesa_s:g} s (riavvii "
                               f"già avuti: {bersaglio.riavvii}; se sono più di zero è probabilmente il "
                               "back-off di Kubernetes: ricreare il pod prima del run)")
        dormi(pausa_s)


def cancella_pod(kubectl, pod: str) -> None:
    """Toglie il pod senza attesa di chiusura e senza aspettare che sparisca."""
    kubectl(["delete", "pod", pod, "--force", "--grace-period=0", "--wait=false"])


def aspetta_failover(kubectl, vecchio: str, attesa_s: float, pausa_s: float = 0.5, orologio=time.monotonic,
                     ora=time.time, dormi=time.sleep, quando_promosso=lambda primario, istante: None) -> dict:
    """V4: aspetta che l'operatore promuova un primario diverso da `vecchio` e poi che il cluster torni sano (tutte le
    istanze pronte). `quando_promosso` riceve subito il nuovo primario, così guasto.json lo ha anche se il cluster
    poi non torna sano. Restituisce il nuovo primario e i due istanti (orologio del computer)."""
    scadenza = orologio() + attesa_s
    promosso = None
    while True:
        stato = json.loads(kubectl(["get", "cluster", "db", "-o", "json"])).get("status", {})
        primario = stato.get("currentPrimary")
        if promosso is None and primario and primario != vecchio:
            promosso = {"primario": primario, "ts_promozione": ora()}
            quando_promosso(primario, promosso["ts_promozione"])
        if promosso and stato.get("phase") == SANO and stato.get("readyInstances") == stato.get("instances"):
            return {**promosso, "ts_sano": ora()}
        if orologio() >= scadenza:
            if promosso is None:
                raise ErroreGuasto(f"l'operatore non ha promosso un altro primario entro {attesa_s:g} s "
                                   f"(il primario è {primario}, la fase «{stato.get('phase')}»)")
            raise ErroreGuasto(f"il cluster db non è tornato sano entro {attesa_s:g} s (fase «{stato.get('phase')}»)")
        dormi(pausa_s)


def provoca_failover(kubectl, apri_shell, primari: dict, nome: str | None, attesa_s: float, scrivi,
                     orologio=time.time, ora=time.time, alle: float | None = None, dormi=time.sleep) -> dict:
    """Il guasto F4 in V4: SIGKILL al gestore dell'istanza del primario, subito dopo cancella il suo pod (eccezione di
    D0016) e aspetta il failover. Shell e PID si preparano prima, come in `provoca`. Se il kill non parte, il pod non si
    cancella; se la cancellazione fallisce, guasto.json ha comunque l'istante del kill."""
    vivi = [p for p in primari.get("items", []) if not p["metadata"].get("deletionTimestamp")]
    if len(vivi) != 1:
        raise ErroreGuasto(f"in V4 serve un primario da colpire, ce ne sono {len(vivi)}")
    pod = vivi[0]["metadata"]["name"]
    if nome is not None and nome != pod:
        raise ErroreGuasto(f"in V4 il guasto F4 colpisce il primario, che è {pod}, non {nome}")
    b = scegli_bersagli(primari, GUASTI["F4"].container, pod)[0]
    shell = apri_shell(b.nodo)
    try:
        shell.comando("echo pronto")  # il primo comando di una shell nuova è lento: non va misurato
        pid = pid_nel_nodo(shell, b.container_id)
        bersaglio = {**asdict(b), "ruolo": "primario", "pid_nel_nodo": pid, "processo": nome_del_processo(shell, pid)}
        if alle is not None:
            dormi(max(0.0, alle - orologio()))
        istante = manda_segnale(shell, [(pid, b.container_id)], GUASTI["F4"].segnale, orologio)
        errore_cancellazione = None
        try:
            cancella_pod(kubectl, pod)  # subito: dopo circa 1 s Kubernetes riavvierebbe il container sul posto
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as errore:
            errore_cancellazione = f"il pod {pod} non si è cancellato: {getattr(errore, 'stderr', None) or errore}"
        cancellato = orologio()
    finally:
        shell.chiudi()
    dati = {**resoconto_del_kill(GUASTI["F4"], [bersaglio], [istante]), "metodo": METODO_V4,
            "cancellazione_dopo_s": round(cancellato - istante["prima"], 3)}
    if errore_cancellazione:
        scrivi({**dati, "failover": False, "errore": errore_cancellazione})
        raise ErroreGuasto(errore_cancellazione)
    scrivi(dati)

    def promosso(primario: str, quando: float) -> None:
        dati.update({"primario_dopo": primario,
                     "nodo_primario_dopo": stato_del_pod(kubectl, primario)["spec"].get("nodeName"),
                     "promozione_vista_dopo_s": round(quando - istante["prima"], 3)})
        scrivi(dati)
    try:
        esito = aspetta_failover(kubectl, bersaglio["pod"], attesa_s, ora=ora, dormi=dormi, quando_promosso=promosso)
    except ErroreGuasto as errore:
        scrivi({**dati, "failover": False, "errore": str(errore)})
        raise
    dati |= {"cluster_sano_dopo_s": round(esito["ts_sano"] - istante["prima"], 3), "failover": True}
    scrivi(dati)
    return dati


def come_testo(secondi_epoca: float) -> str:
    return datetime.fromtimestamp(secondi_epoca, timezone.utc).isoformat(timespec="milliseconds")


def istante_con_fuso(testo: str, cosa: str = "--alle") -> float:
    """Secondi dall'epoca di un istante ISO 8601 con fuso orario. Senza fuso si leggerebbe come ora locale del
    computer (un'ora di scarto sul Mac in inverno): si rifiuta, come fa `fermo.istante` in analysis/."""
    try:
        quando = datetime.fromisoformat(testo.strip())
    except ValueError:
        raise ErroreGuasto(f"{cosa}: «{testo}» non è un istante ISO 8601") from None
    if quando.tzinfo is None:
        raise ErroreGuasto(f"{cosa}: «{testo}» non ha il fuso orario (per esempio +00:00 o Z)")
    return quando.timestamp()


def resoconto_del_kill(guasto: Guasto, bersagli: list[dict], istanti: list[dict]) -> dict:
    """La prima parte di guasto.json, scritta subito dopo il kill. `istanti`: uno per comando, in ordine."""
    prima, dopo = istanti[0]["prima"], istanti[-1]["dopo"]
    return {
        "guasto": guasto.nome,
        "segnale": f"SIG{guasto.segnale}",
        "ts_guasto": come_testo(prima),
        "ts_conferma": come_testo(dopo),
        "incertezza_s": round(dopo - prima, 4),
        "ts_nodo": come_testo(min(i["nodo"] for i in istanti)),
        "ts_nodo_ultimo": come_testo(max(i["nodo_fine"] for i in istanti)),
        "bersagli": bersagli,
    }


def provoca(kubectl, apri_shell, guasto: Guasto, nome: str | None, attesa_s: float, scrivi,
            orologio=time.time, ora=time.time, aspetta_servizio=aspetta_fuori_dal_service,
            alle: float | None = None, dormi=time.sleep) -> dict:
    """Sceglie i pod, manda il segnale dai loro nodi e aspetta i riavvii.

    Prima del primo kill si apre e si scalda una shell per nodo e si cercano tutti i PID: al momento del
    guasto parte solo un comando per nodo. `scrivi` riceve guasto.json due volte: subito dopo il kill,
    perché il run ha bisogno dell'istante del guasto anche se il riavvio non arriva, e poi con l'esito.
    `orologio` dà gli istanti del kill, `ora` quelli osservati dopo (uscita dal Service, riavvio). Con `alle`
    (secondi dall'epoca sull'orologio del computer) tutto si prepara prima e il segnale parte esattamente a
    quell'istante: il run (harness/run/run.py) lo usa per mettere il guasto al minuto giusto del carico.

    Il guasto F4 con un primario di CloudNativePG nel cluster (V4) segue l'eccezione di D0016: `provoca_failover`.
    """
    if guasto.nome == "F4":
        primari = json.loads(kubectl(["get", "pods", "-l", SELETTORE_PRIMARIO, "-o", "json"]))
        if primari.get("items"):
            return provoca_failover(kubectl, apri_shell, primari, nome, attesa_s, scrivi, orologio, ora, alle, dormi)
    pods = json.loads(kubectl(["get", "pods", "-l", guasto.selettore, "-o", "json"]))
    bersagli = scegli_bersagli(pods, guasto.container, nome, guasto.tutti)
    nodi = sorted({b.nodo for b in bersagli})
    shell = {}
    try:
        for n in nodi:
            shell[n] = apri_shell(n)
            shell[n].comando("echo pronto")  # il primo comando di una shell nuova è lento: non va misurato
        righe = []
        for b in bersagli:
            pid = pid_nel_nodo(shell[b.nodo], b.container_id)
            righe.append({**asdict(b), "pid_nel_nodo": pid, "processo": nome_del_processo(shell[b.nodo], pid)})
        if alle is not None:
            dormi(max(0.0, alle - orologio()))
        istanti = [manda_segnale(shell[n], [(r["pid_nel_nodo"], r["container_id"]) for r in righe if r["nodo"] == n],
                                 guasto.segnale, orologio) for n in nodi]
    finally:
        for s in shell.values():
            s.chiudi()
    dati = resoconto_del_kill(guasto, righe, istanti)
    scrivi(dati)
    try:
        if guasto.service:
            fuori = aspetta_servizio(kubectl, guasto.service, bersagli[0].pod, attesa_s)
            dati |= {"ts_fuori_dal_service": come_testo(fuori),
                     "fuori_dal_service_dopo_s": round(fuori - istanti[0]["prima"], 3)}
            scrivi(dati)
        for b, riga in zip(bersagli, righe):
            stato_dopo = aspetta_riavvio(kubectl, b, attesa_s)
            riga |= {"container_id_dopo": stato_dopo["containerID"].split("://", 1)[-1],
                     "riavvii_dopo": stato_dopo["restartCount"],
                     "riavvio_visto_dopo_s": round(ora() - istanti[0]["prima"], 3)}
    except ErroreGuasto as errore:
        scrivi({**dati, "riavviati_nello_stesso_pod": False, "errore": str(errore)})
        raise
    dati["riavviati_nello_stesso_pod"] = True
    scrivi(dati)
    return dati


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cartella", type=Path, required=True,
                        help="cartella del run (data/<ambiente>/<run-id>): vi si scrive guasto.json")
    parser.add_argument("--guasto", choices=sorted(GUASTI), default="F1",
                        help="; ".join(f"{g.nome}: {g.descrizione}" for g in GUASTI.values()))
    parser.add_argument("--pod", default=None, help="nome del pod da colpire (predefinito: il primo; non con F2)")
    parser.add_argument("--contesto", default="kind-kintsugi", help="contesto di kubectl")
    parser.add_argument("--shell", choices=["docker", "pod"], default="docker",
                        help="come si arriva al nodo: docker exec (kind) o il pod `nodo` (AWS, deploy/aws)")
    parser.add_argument("--alle", default=None,
                        help="istante del guasto (ISO 8601, con il fuso orario: senza si esce con un errore; orologio del computer): si prepara tutto "
                             "e il segnale parte a quell'istante; senza, parte subito")
    parser.add_argument("--attesa", type=float, default=120,
                        help="secondi di attesa del riavvio di ogni container prima di dare errore")
    argomenti = parser.parse_args()
    guasto = GUASTI[argomenti.guasto]
    if guasto.tutti and argomenti.pod:
        parser.error(f"il guasto {guasto.nome} colpisce {guasto.descrizione}: --pod non si usa")

    def kubectl(parametri: list[str]) -> str:
        return subprocess.run(["kubectl", "--context", argomenti.contesto, *parametri],
                              check=True, capture_output=True, text=True).stdout

    def apri_shell(nodo: str) -> ShellNelNodo:
        return ShellNelNodo(nodo) if argomenti.shell == "docker" else ShellNelPod(nodo, argomenti.contesto)

    file = argomenti.cartella / "guasto.json"

    def scrivi(dati: dict) -> None:
        argomenti.cartella.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(dati, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    try:
        alle = istante_con_fuso(argomenti.alle) if argomenti.alle else None
        risultato = provoca(kubectl, apri_shell, guasto, argomenti.pod, argomenti.attesa, scrivi, alle=alle)
    except FileNotFoundError as errore:
        sys.exit(f"errore: programma non trovato: {errore.filename} (servono docker e kubectl)")
    except (ErroreGuasto, subprocess.CalledProcessError, subprocess.TimeoutExpired) as errore:
        nota = f" (istante del guasto in {file})" if file.exists() else ""
        sys.exit(f"errore: {getattr(errore, 'stderr', None) or errore}{nota}")

    if "metodo" in risultato:  # F4 in V4
        b = risultato["bersagli"][0]
        print(f"F4 su V4, {risultato['metodo']}: {b['pod']} ({b['processo']}) su {b['nodo']} alle {risultato['ts_guasto']}, incertezza "
              f"{risultato['incertezza_s'] * 1000:.1f} ms; nuovo primario {risultato['primario_dopo']} su "
              f"{risultato['nodo_primario_dopo']} dopo {risultato['promozione_vista_dopo_s']:.1f} s, cluster sano dopo "
              f"{risultato['cluster_sano_dopo_s']:.1f} s; scritto {file}")
        return
    colpiti = ", ".join(f"{b['pod']} ({b['processo']}, PID {b['pid_nel_nodo']} su {b['nodo']}, "
                        f"riavvii {b['riavvii']} → {b['riavvii_dopo']})" for b in risultato["bersagli"])
    fuori = (f"fuori dal Service dopo {risultato['fuori_dal_service_dopo_s']:.1f} s; "
             if "fuori_dal_service_dopo_s" in risultato else "")
    print(f"{risultato['guasto']}, {risultato['segnale']} a {colpiti} alle {risultato['ts_guasto']}, incertezza "
          f"{risultato['incertezza_s'] * 1000:.1f} ms; {fuori}riavviati nello stesso pod; scritto {file}")


if __name__ == "__main__":
    main()
