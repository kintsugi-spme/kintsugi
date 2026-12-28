"""Il run su AWS (#204): quello di run.py, con le sole parti che là sono diverse. Lo usa `run.py --piattaforma aws`.

Gira sulla macchina di JMeter (deploy/aws/k8s/strumenti/jmeter.yaml), un nodo riservato al carico. Cambia:

  ingresso     l'indirizzo dell'ALB, letto dal cluster, al posto di http://localhost:8080;
  guasti       il segnale parte dal pod `nodo` di quel nodo e non da `docker exec`; segnale, controlli e guasto.json sono
               gli stessi;
  reset        controlla una copia dell'API per zona e non «tutte sul nodo calcolo»;
  computer     CPU, swap e carico si leggono da /proc; il risparmio energetico non esiste;
  in più       nodi.csv, orologi.json e, nei run con un guasto, alb.csv (harness/nodi/nodi.py); in meta.json la chiave `aws`:
               nodi (zona e tipo di macchina), pod (nodo, zona, impronta dell'immagine), CPU dei nodi e orologi.

Se una di queste misure non riesce il run va avanti, e in `avvisi` di meta.json c'è scritto quale manca.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nodi"))

import nodi as misure  # noqa: E402
import run as modulo_run  # noqa: E402
import scalata  # noqa: E402

CONTESTO = modulo_run.modulo_reset.CONTESTO_AWS
REGIONE = "eu-north-1"  # D0009
PROC = Path("/proc")


def leggi_proc(nome: str) -> str:
    try:
        return (PROC / nome).read_text(encoding="utf-8")
    except OSError:
        return ""


def memoria_kib(meminfo: str) -> dict[str, int]:
    """/proc/meminfo: nome -> KiB."""
    righe = (r.split() for r in meminfo.splitlines())
    return {c[0].rstrip(":"): int(c[1]) for c in righe if len(c) >= 2 and c[1].isdigit()}


class Insieme:
    """Più campionatori che partono e si fermano insieme."""

    def __init__(self, parti: list):
        self.parti = parti

    def ferma(self) -> None:
        for parte in self.parti:
            parte.ferma()


class AmbienteAWS(modulo_run.AmbienteReale):
    per_zona = True
    argomenti_arresto = ("--shell", "pod")

    def __init__(self, contesto: str = CONTESTO, ingresso: str | None = None, *, tempo_massimo_kubectl_s: float):
        super().__init__(contesto, ingresso or "", tempo_massimo_kubectl_s=tempo_massimo_kubectl_s)
        if not ingresso:
            nome = self.breve(["get", "ingress", "api", "-o", "jsonpath={.status.loadBalancer.ingress[0].hostname}"]).strip()
            if not nome:
                raise modulo_run.ErroreRun("l'ALB non ha ancora un indirizzo: make prepara (deploy/aws)")
            self.ingresso = f"http://{nome}"
        self.cartella: Path | None = None
        self.campionatori: list = []
        self.dati: dict = {}
        self.avvisi: list[str] = []

    def breve(self, parametri: list[str]) -> str:
        return self.kubectl(parametri, self.tempo_massimo_kubectl_s)

    def apri_shell(self, nodo: str):
        return misure.shell_nel_pod(self.contesto)(nodo)

    # --- il computer -----------------------------------------------------------------------------------------------------
    def info_host(self) -> dict:
        cpu = next((r.split(":", 1)[1].strip() for r in leggi_proc("cpuinfo").splitlines() if r.startswith("model name")), "")
        memoria = memoria_kib(leggi_proc("meminfo")).get("MemTotal")
        return {"nome": os.environ.get("NODO") or socket.gethostname(), "sistema": scalata.comando("uname", "-sr"), "cpu": cpu,
                "core": os.cpu_count(), "memoria_gib": round(memoria / 2**20, 1) if memoria else None, "docker_memoria_gib": None,
                "piattaforma": "aws"}

    def risparmio_energetico(self) -> bool:
        return False  # non esiste su queste macchine: il rallentamento possibile qui è lo `steal`, che si registra

    def stato_computer(self) -> dict:
        memoria = memoria_kib(leggi_proc("meminfo"))
        carico = leggi_proc("loadavg").strip()
        numeri = [float(x) for x in carico.split()[:3]]
        usata = memoria["SwapTotal"] - memoria["SwapFree"] if {"SwapTotal", "SwapFree"} <= memoria.keys() else None
        return {"swap": None if usata is None else f"{usata} KiB", "swap_usata_mib": None if usata is None else round(usata / 1024, 1),
                "carico": carico, "carico_1_5_15_min": numeri if len(numeri) == 3 else None, "risparmio_energetico": False,
                "piattaforma": "aws"}

    def cpu_a_riposo(self, cartella: Path, secondi: float) -> list[float]:
        campionatore = misure.CampionatoreLinux(cartella / "riposo.csv")
        campionatore.avvia()
        time.sleep(secondi)
        campionatore.ferma()
        return modulo_run.valori_cpu(cartella / "riposo.csv")

    # --- le misure durante il carico ---------------------------------------------------------------------------------------
    def avvia_campionamento(self, cartella: Path):
        """Prima del carico: dove sta ogni pod, gli orologi, e i campionatori. host.csv come in locale: senza, il run non vale."""
        self.cartella = cartella
        try:
            nodi = misure.descrivi_nodi(json.loads(self.breve(["get", "nodes", "-o", "json"])))
            self.dati = {"nodi": nodi, "pod": misure.descrivi_pod(json.loads(self.breve(["get", "pods", "-o", "json"])), nodi)}
        except (subprocess.SubprocessError, OSError, ValueError) as errore:
            self.avvisi.append(f"nodi e pod non letti: {getattr(errore, 'stderr', None) or errore}")
        nomi = [n["nodo"] for n in self.dati.get("nodi", [])]
        self.dati["orologi"] = {"inizio": misure.misura_orologi(nomi, self.apri_shell)}
        self.campionatori = [misure.CampionatoreLinux(cartella / "host.csv"),
                             misure.CampionatoreNodi(cartella / "nodi.csv", nomi, self.apri_shell)]
        for c in self.campionatori:
            c.avvia()
        return Insieme(self.campionatori)  # la lista è la stessa: anche l'osservatore dell'ALB, aggiunto dopo, si ferma con gli altri

    def avvia_guasto(self, piano, cartella: Path, alle: float):
        """Con il guasto parte anche l'osservatore dell'ALB: parte 20 s prima, quindi vede lo stato di partenza."""
        try:
            salute = misure.crea_salute_alb(self.breve, REGIONE)
            osservatore = misure.OsservatoreAlb(cartella / "alb.csv", misure.guarda_endpoint(self.contesto), salute)
            osservatore.avvia()
            self.campionatori.append(osservatore)
        except Exception as errore:  # noqa: BLE001  (boto3 che manca, permessi, ALB che non c'è: il run resta valido)
            causa = getattr(errore, "stderr", None) or str(errore)  # di kubectl conta quello che ha scritto
            self.avvisi.append(f"alb.csv manca: {type(errore).__name__}: {misure.nascondi(causa).strip()[:200]}")
        return super().avvia_guasto(piano, cartella, alle)

    def dopo_il_run(self, piano, cartella: Path) -> dict:
        nomi = [n["nodo"] for n in self.dati.get("nodi", [])]
        self.dati["orologi"]["fine"] = misure.misura_orologi(nomi, self.apri_shell)
        (cartella / "orologi.json").write_text(json.dumps(self.dati["orologi"], indent=2) + "\n", encoding="utf-8")
        try:
            self.dati["cpu_nodi"] = misure.riassunto_cpu(cartella / "nodi.csv")
        except (OSError, ValueError, KeyError) as errore:
            self.avvisi.append(f"CPU dei nodi non riassunta: {errore}")
        for c in self.campionatori:
            if c.errori:
                self.avvisi.append(f"{type(c).__name__}: {len(c.errori)} letture non riuscite, la prima: {c.errori[0][:200]}")
        for quando, letti in self.dati["orologi"].items():
            falliti = [n for n, o in letti.items() if "errore" in o]
            if falliti or not letti:
                self.avvisi.append(f"orologi non letti ({quando}): {', '.join(falliti) or 'nessun nodo'}")
        return super().dopo_il_run(piano, cartella)

    def note(self) -> tuple[dict, list[str]]:
        return {"aws": self.dati}, self.avvisi
