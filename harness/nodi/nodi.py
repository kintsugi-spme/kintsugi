"""Le misure che servono solo su AWS (#204): CPU e orologio di ogni nodo, stato delle copie dell'API nell'ALB, macchina e
zona di ogni pod. Le usa harness/run/aws.py; in locale non servono, perché nodi e carico stanno sullo stesso computer.

File scritti nella cartella del run:

  nodi.csv      la CPU di ogni nodo, un campione al secondo circa (`ts`, `nodo`, `cpu_percentuale`, `user`, `sys`, `steal`).
                `steal` è la parte di CPU che AWS ha dato ad altri: sulle macchine `flex` dice se hanno rallentato. È
                compresa in `cpu_percentuale`: per il nodo è tempo non disponibile, come quello occupato.
  alb.csv       quando cambia lo stato di ogni copia (`ts`, `fonte`, `pod`, `ip`, `stato`, `motivo`). `fonte` è `alb` (lo
                stato della destinazione: `healthy`, `unhealthy`, `draining`…) o `kubernetes` (`pronta` / `non pronta`):
                dice chi ha tolto la copia per primo. `unhealthy` vuol dire i controlli dell'ALB, `draining` che l'ha
                tolta il controller, dopo che Kubernetes l'ha segnata non pronta.
  orologi.json  lo scarto tra l'orologio di ogni nodo e quello di questa macchina, all'inizio e alla fine del run.

La CPU e l'orologio dei nodi si leggono dal pod `nodo` (deploy/aws/k8s/strumenti/nodo.yaml).
"""

import csv
import json
import re
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "faults"))

from arresto import ErroreGuasto, ShellNelPod  # noqa: E402

COLONNE_CPU = ["ts", "cpu_percentuale", "user", "sys", "steal"]
COLONNE_ALB = ["ts", "fonte", "pod", "ip", "stato", "motivo"]
RUOLO, ZONA, TIPO = "kintsugi/ruolo", "topology.kubernetes.io/zone", "node.kubernetes.io/instance-type"
LETTURE_OROLOGIO = 20
SERVICE = "api-ingresso"  # il Service dietro l'ALB (deploy/aws/k8s/fisso/ingresso.yaml)


def adesso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def nascondi(testo: str) -> str:
    """Gli errori di AWS contengono l'identificativo dell'account: non deve finire nei file del run."""
    return re.sub(r"\d{12}", "<account>", testo)


# --- CPU ---------------------------------------------------------------------------------------------------------------
def leggi_stat(riga: str) -> dict[str, int]:
    """La prima riga di /proc/stat: i tempi di tutti i core dall'avvio, in centesimi di secondo. `guest` è già in `user`."""
    campi = riga.split()
    if len(campi) < 9 or campi[0] != "cpu":
        raise ValueError(f"riga di /proc/stat inattesa: {riga!r}")
    user, nice, sys_, idle, iowait, irq, softirq, steal = (int(x) for x in campi[1:9])
    return {"user": user + nice, "sys": sys_ + irq + softirq, "fermo": idle + iowait, "steal": steal}


def uso(prima: dict[str, int], dopo: dict[str, int]) -> list[float] | None:
    """[occupata, user, sys, steal] in % tra due letture; None se non è passato tempo."""
    d = {k: dopo[k] - prima[k] for k in prima}
    totale = sum(d.values())
    if totale <= 0:
        return None
    return [round(100 * x / totale, 2) for x in (totale - d["fermo"], d["user"], d["sys"], d["steal"])]


class InSottofondo:
    """Un filo che ripete `passo()` ogni `ogni_s` finché non si chiama `ferma()`. Un errore si conta e si riprova: una
    misura mancata non deve fermare il run, ma si deve vedere (`errori`)."""

    def __init__(self, ogni_s: float):
        self.ogni_s = ogni_s
        self.fermo = threading.Event()
        self.filo = threading.Thread(target=self._gira, daemon=True)
        self.errori: list[str] = []

    def passo(self) -> None: ...
    def chiudi(self) -> None: ...

    def _gira(self) -> None:
        while not self.fermo.is_set():
            inizio = time.monotonic()
            try:
                self.passo()
            except Exception as errore:  # noqa: BLE001
                testo = f"{type(errore).__name__}: {getattr(errore, 'stderr', None) or errore}"
                if len(self.errori) < 20:
                    self.errori.append(nascondi(testo.strip()))
            self.fermo.wait(max(0.0, self.ogni_s - (time.monotonic() - inizio)))
        self.chiudi()

    def avvia(self) -> None:
        self.filo.start()

    def ferma(self) -> None:
        self.fermo.set()
        self.filo.join(timeout=20)


class CampionatoreLinux(InSottofondo):
    """La CPU di questa macchina da /proc/stat, con le colonne di `host.csv` più `steal`: l'equivalente su Linux di
    scalata.Campionatore, che usa il `top` di macOS."""

    def __init__(self, percorso: Path, stat: Path = Path("/proc/stat"), ogni_s: float = 1.0):
        super().__init__(ogni_s)
        self.stat, self.prima = stat, None
        self.f = open(percorso, "w", newline="", encoding="utf-8")
        self.scrittore = csv.writer(self.f)
        self.scrittore.writerow(COLONNE_CPU)

    def passo(self) -> None:
        letta = leggi_stat(self.stat.read_text(encoding="ascii").split("\n", 1)[0])
        valori = uso(self.prima, letta) if self.prima else None
        self.prima = letta
        if valori:
            self.scrittore.writerow([adesso(), *valori])
            self.f.flush()

    def chiudi(self) -> None:
        self.f.close()


class CampionatoreNodi(InSottofondo):
    """La CPU di ogni nodo in nodi.csv, da una shell per nodo tenuta aperta. Se una shell si chiude si riapre."""

    def __init__(self, percorso: Path, nodi: list[str], apri_shell, ogni_s: float = 1.0):
        super().__init__(ogni_s)
        self.nodi, self.apri_shell = nodi, apri_shell
        self.shell: dict = {}
        self.prima: dict[str, dict[str, int]] = {}
        self.f = open(percorso, "w", newline="", encoding="utf-8")
        self.scrittore = csv.writer(self.f)
        self.scrittore.writerow([COLONNE_CPU[0], "nodo", *COLONNE_CPU[1:]])

    def passo(self) -> None:
        guasti = []
        for nodo in self.nodi:
            try:
                if nodo not in self.shell:
                    self.shell[nodo] = self.apri_shell(nodo)
                letta = leggi_stat(self.shell[nodo].comando("head -1 /proc/stat"))
            except (ErroreGuasto, OSError, ValueError, subprocess.SubprocessError) as errore:
                vecchia = self.shell.pop(nodo, None)
                if vecchia is not None:
                    vecchia.chiudi()
                self.prima.pop(nodo, None)
                guasti.append(f"{nodo}: {errore}")
                continue
            valori = uso(self.prima[nodo], letta) if nodo in self.prima else None
            self.prima[nodo] = letta
            if valori:
                self.scrittore.writerow([adesso(), nodo, *valori])
        self.f.flush()
        if guasti:
            raise ErroreGuasto("; ".join(guasti))

    def chiudi(self) -> None:
        for shell in self.shell.values():
            shell.chiudi()
        self.f.close()


def riassunto_cpu(percorso: Path) -> dict[str, dict]:
    """Per nodo: media e massimo della CPU occupata e di quella tolta da AWS (`steal`), in %."""
    per_nodo: dict[str, list[tuple[float, float]]] = {}
    with open(percorso, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            per_nodo.setdefault(r["nodo"], []).append((float(r["cpu_percentuale"]), float(r["steal"])))
    return {nodo: {"campioni": len(v), "cpu_media": round(statistics.fmean(x for x, _ in v), 1), "cpu_massima": max(x for x, _ in v),
                   "steal_media": round(statistics.fmean(y for _, y in v), 2), "steal_massima": max(y for _, y in v)}
            for nodo, v in sorted(per_nodo.items())}


# --- orologi -----------------------------------------------------------------------------------------------------------
def misura_orologio(shell, orologio=time.time, letture: int = LETTURE_OROLOGIO) -> dict:
    """Di quanto l'orologio del nodo è avanti (+) o indietro (−) rispetto a questa macchina. Ogni lettura sta tra due istanti
    di questa macchina: si tiene la più rapida, e metà della sua durata è l'incertezza."""
    shell.comando("echo pronto")  # il primo comando di una shell nuova è lento
    migliore = None
    for _ in range(letture):
        prima = orologio()
        nodo = float(shell.comando("date +%s.%N"))
        dopo = orologio()
        if migliore is None or dopo - prima < migliore[0]:
            migliore = (dopo - prima, nodo - (prima + dopo) / 2)
    return {"scarto_s": round(migliore[1], 6), "incertezza_s": round(migliore[0] / 2, 6)}


def misura_orologi(nodi: list[str], apri_shell) -> dict[str, dict]:
    """Un nodo che non si riesce a leggere resta nell'elenco con il suo errore."""
    esito = {}
    for nodo in nodi:
        shell = None
        try:
            shell = apri_shell(nodo)
            esito[nodo] = misura_orologio(shell)
        except (ErroreGuasto, OSError, ValueError, subprocess.SubprocessError) as errore:
            esito[nodo] = {"errore": str(getattr(errore, "stderr", None) or errore)}
        finally:
            if shell is not None:
                shell.chiudi()
    return esito


# --- nodi e pod --------------------------------------------------------------------------------------------------------
def descrivi_nodi(nodi: dict) -> list[dict]:
    """Da `kubectl get nodes -o json`: nome, ruolo, zona e tipo di macchina."""
    righe = []
    for n in nodi["items"]:
        e = n["metadata"].get("labels", {})
        righe.append({"nodo": n["metadata"]["name"], "ruolo": e.get(RUOLO), "zona": e.get(ZONA), "macchina": e.get(TIPO)})
    return sorted(righe, key=lambda r: r["nodo"])


def descrivi_pod(pods: dict, nodi: list[dict]) -> list[dict]:
    """Da `kubectl get pods -o json`: dove sta ogni pod e l'impronta della sua immagine. L'indirizzo dell'immagine no:
    contiene l'identificativo dell'account."""
    per_nodo = {n["nodo"]: n for n in nodi}
    righe = []
    for p in pods["items"]:
        nodo = p["spec"].get("nodeName")
        stati = p.get("status", {}).get("containerStatuses") or [{}]
        righe.append({"pod": p["metadata"]["name"], "nodo": nodo, "zona": per_nodo.get(nodo, {}).get("zona"),
                      "immagine": stati[0].get("imageID", "").rsplit("@", 1)[-1]})
    return sorted(righe, key=lambda r: r["pod"])


# --- ALB ---------------------------------------------------------------------------------------------------------------
# Una riga per ogni cambiamento degli endpoint: «ip ip|pod pod|true false». Tre elenchi e non un `range`: con `--watch`
# kubectl stampa un formato con `range` solo la prima volta e poi si chiude (visto con la 1.37.1).
FORMATO_ENDPOINT = ("jsonpath={.endpoints[*].addresses[0]}|{.endpoints[*].targetRef.name}|{.endpoints[*].conditions.ready}"
                    "{\"\\n\"}")
COMANDO_GUARDA = ["get", "endpointslices", "-l", f"kubernetes.io/service-name={SERVICE}", "--watch", "-o", FORMATO_ENDPOINT]


def stato_kubernetes(riga: str) -> dict[str, tuple[str, str]]:
    """Da una riga di COMANDO_GUARDA: ip -> (pod, «pronta» o «non pronta»)."""
    ip, pod, pronta = (campo.split() for campo in riga.rstrip("\n").split("|"))
    return {i: (p, "pronta" if r == "true" else "non pronta") for i, p, r in zip(ip, pod, pronta)}


def stato_alb(risposta: dict) -> dict[str, tuple[str, str]]:
    """Da DescribeTargetHealth: ip -> (stato, motivo)."""
    return {d["Target"]["Id"]: (d["TargetHealth"]["State"], d["TargetHealth"].get("Reason", ""))
            for d in risposta.get("TargetHealthDescriptions", [])}


class OsservatoreAlb(InSottofondo):
    """Scrive in alb.csv lo stato iniziale di ogni copia e ogni cambiamento. Kubernetes avvisa da solo (`--watch`), perché una
    copia riavviata resta fuori circa 1 s e leggendo ogni tanto si perderebbe; l'ALB si interroga una volta al secondo, quindi
    il suo istante è in ritardo sul vero di al massimo una lettura."""

    def __init__(self, percorso: Path, apri_guarda, salute, ogni_s: float = 1.0):
        super().__init__(ogni_s)
        self.salute = salute
        self.ultimi: dict[tuple[str, str], tuple[str, str]] = {}
        self.nomi: dict[str, str] = {}
        self.chiave = threading.Lock()  # i due fili scrivono nello stesso file
        self.f = open(percorso, "w", newline="", encoding="utf-8")
        self.scrittore = csv.writer(self.f)
        self.scrittore.writerow(COLONNE_ALB)
        self.guarda = apri_guarda()
        self.filo_kubernetes = threading.Thread(target=self._ascolta, daemon=True)

    def annota(self, fonte: str, stati: dict[str, tuple[str, str]]) -> None:
        quando = adesso()
        with self.chiave:
            for ip in sorted(set(stati) | {i for f, i in self.ultimi if f == fonte}):
                nuovo = stati.get(ip, ("assente", ""))
                if self.ultimi.get((fonte, ip)) != nuovo:
                    self.ultimi[(fonte, ip)] = nuovo
                    self.scrittore.writerow([quando, fonte, self.nomi.get(ip, "?"), ip, *nuovo])
            self.f.flush()

    def _ascolta(self) -> None:
        for riga in self.guarda.stdout:
            letti = stato_kubernetes(riga)
            self.nomi |= {ip: pod for ip, (pod, _) in letti.items()}
            self.annota("kubernetes", {ip: (stato, "") for ip, (_, stato) in letti.items()})
        if not self.fermo.is_set():
            self.errori.append("kubectl --watch degli endpoint si è chiuso durante il run")

    def avvia(self) -> None:
        self.filo_kubernetes.start()
        super().avvia()

    def passo(self) -> None:
        self.annota("alb", stato_alb(self.salute()))

    def chiudi(self) -> None:
        self.guarda.terminate()
        self.filo_kubernetes.join(timeout=10)
        self.guarda.wait(timeout=10)
        self.f.close()


def guarda_endpoint(contesto: str):
    return lambda: subprocess.Popen(["kubectl", "--context", contesto, *COMANDO_GUARDA], stdout=subprocess.PIPE, text=True)


def crea_salute_alb(kubectl, regione: str):
    """La funzione che chiede all'ALB lo stato delle copie. Il gruppo di destinazioni si trova dal cluster; il suo nome
    completo contiene l'identificativo dell'account e non si scrive in nessun file."""
    import boto3  # c'è solo sulla macchina di JMeter (deploy/aws/jmeter/Dockerfile)
    legami = json.loads(kubectl(["get", "targetgroupbindings", "-o", "json"]))["items"]
    arn = [b["spec"]["targetGroupARN"] for b in legami if b["spec"]["serviceRef"]["name"] == SERVICE]
    if len(arn) != 1:
        raise ErroreGuasto(f"serve un gruppo di destinazioni dell'ALB per {SERVICE}, ce ne sono {len(arn)}")
    cliente = boto3.client("elbv2", region_name=regione)
    return lambda: cliente.describe_target_health(TargetGroupArn=arn[0])


def shell_nel_pod(contesto: str):
    return lambda nodo: ShellNelPod(nodo, contesto)
