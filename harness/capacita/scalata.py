"""La scalata a gradini che misura la capacità di una versione (issue #127, decisione D0022).

    python harness/capacita/scalata.py --versione V3 --gradini 10,20,30,40,50,60,70,80
    python harness/capacita/scalata.py --versione V2 --gradini 100,150,200,250,300

La versione deve essere già accesa e appena creata (`make -C deploy/k8s togli`, poi `make v3`): database e coda
vuoti, nessun pod riavviato. Lo script lo controlla e non parte se non è così, come fa il reset prima di un run.
Poi, in `data/<ambiente>/capacita-<versione>-<data>/`:

  1. scrive `meta.json` (versione, gradini, computer, hash del commit, se il Mac è alimentato dalla rete);
  2. campiona la CPU del computer (`host.csv`): un valore ogni 1,25 s circa, `100 - idle` di `top`, su tutti i core;
  3. aspetta che l'API accetti 30 ordini di fila (un'API appena creata risponde 503 per circa un minuto), poi lancia
     JMeter con il profilo a gradini (harness/jmeter/carico.py): ogni gradino dura capacita.durata_gradino_s,
     modello aperto, a ritmo fisso come negli altri carichi;
  4. a fine carico esporta da Prometheus CPU, throttling e memoria dei pod, e la coda (`prometheus.csv`, come fa
     harness/esporta);
  5. lancia analysis/capacita.py e salva l'uscita in `capacita.txt`.

Non reimposta nulla e non cancella nulla: una scalata sporca la versione (la coda di V3 resta piena se il ritmo
supera i worker): prima della prossima si toglie e si riaccende la versione.
Il Mac non va in stop durante la scalata (limite del 10/11): lo script si fa tenere sveglio con `caffeinate -i`.
"""

import argparse
import csv
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

RADICE = Path(__file__).resolve().parents[2]
for sottocartella in ("analysis", "harness/reset", "harness/esporta"):
    sys.path.insert(0, str(RADICE / sottocartella))

import esporta  # noqa: E402
import reset as modulo_reset  # noqa: E402

CARICO = RADICE / "harness" / "jmeter" / "carico.py"
CAPACITA = RADICE / "analysis" / "capacita.py"
PARAMETRI = RADICE / "config" / "parametri.yaml"
VERSIONI = ("V1", "V2", "V3", "V4A", "V4S")
CON_CODA = {"V3"}
BATTERIA_MINIMA = 25  # % sotto cui, a batteria, la scalata non parte: macOS può accendere da solo il risparmio energetico
ATTESA_ULTIMA_RACCOLTA_S = 12  # Prometheus raccoglie ogni 5 s: dopo l'ultimo gradino si aspetta una raccolta in più
USO_CPU = re.compile(r"CPU usage:\s*([\d.]+)% user,\s*([\d.]+)% sys,\s*([\d.]+)% idle")


class ErroreScalata(RuntimeError):
    pass


def uso_cpu(uscita: str) -> tuple[float, float, float] | None:
    """(% user, % sys, % occupata) dall'ultima riga «CPU usage» di `top`; None se non c'è."""
    trovate = USO_CPU.findall(uscita)
    if not trovate:
        return None
    user, sys_, idle = (float(x) for x in trovate[-1])
    return user, sys_, round(100.0 - idle, 2)


def alimentazione(uscita_pmset: str) -> str:
    """«rete», «batteria» o «sconosciuta», dalla prima riga di `pmset -g batt`."""
    if "AC Power" in uscita_pmset:
        return "rete"
    if "Battery Power" in uscita_pmset:
        return "batteria"
    return "sconosciuta"


def carica_batteria(uscita_pmset: str) -> int | None:
    """La carica della batteria in %, da `pmset -g batt`; None se il Mac non ha batteria."""
    trovata = re.search(r"(\d+)%", uscita_pmset)
    return int(trovata.group(1)) if trovata else None


def risparmio_energetico(uscita_pmset: str) -> bool:
    """True se la modalità «Risparmio energetico» di macOS è accesa (`lowpowermode 1` in `pmset -g`): il processore
    rallenta e la capacità misurata non è quella del computer."""
    return re.search(r"^\s*lowpowermode\s+1\b", uscita_pmset, re.MULTILINE) is not None


def versioni_accese(pods: dict) -> set[str]:
    """Le etichette `kintsugi/versione` dei pod dell'API (in maiuscolo): una sola se la versione è una."""
    return {p["metadata"].get("labels", {}).get("kintsugi/versione", "?").upper()
            for p in pods["items"] if p["metadata"].get("labels", {}).get("app") == "api"}


def controlla_versione(pods: dict, versione: str) -> list[str]:
    """I problemi per cui la scalata non può partire: un messaggio per riga, vuota se va bene."""
    problemi = []
    accese = versioni_accese(pods)
    if accese != {versione}:
        accese_testo = ", ".join(sorted(accese)) if accese else "nessuna"
        problemi.append(f"è accesa {accese_testo}, non {versione}: `make -C deploy/k8s togli` e poi `make {versione.lower()}`")
    for pod in pods["items"]:
        nome = pod["metadata"]["name"]
        if pod.get("status", {}).get("phase") == "Succeeded":
            continue  # un lavoro finito (in V4 l'inizializzazione del database): non deve essere pronto
        if modulo_reset.in_chiusura(pod):
            problemi.append(f"{nome} è ancora in chiusura")
        elif not modulo_reset.pronto(pod):
            problemi.append(f"{nome} non è pronto")
        riavvii = sum(c["restartCount"] for c in pod.get("status", {}).get("containerStatuses", []))
        if riavvii:
            problemi.append(f"{nome} ha {riavvii} riavvii: una scalata parte da pod appena creati")
    return problemi


class Campionatore:
    """La CPU del computer in `host.csv`, un valore ogni 1,25 s circa: lancia `top` con due campioni di fila, il secondo copre
    un secondo (il primo è la media dall'avvio del Mac e si butta), più il tempo di avvio di `top`."""

    def __init__(self, percorso: Path):
        self.percorso = percorso
        self.fermo = threading.Event()
        self.filo = threading.Thread(target=self.gira, daemon=True)
        self.campioni = 0

    def gira(self) -> None:
        with open(self.percorso, "w", newline="", encoding="utf-8") as f:
            scrittore = csv.writer(f)
            scrittore.writerow(["ts", "cpu_percentuale", "user", "sys"])
            while not self.fermo.is_set():
                try:
                    uscita = subprocess.run(["top", "-l", "2", "-s", "1", "-n", "0"], capture_output=True, text=True, timeout=10).stdout
                except (OSError, subprocess.SubprocessError):
                    uscita = ""
                valori = uso_cpu(uscita)
                if not valori:
                    # `top` non ha dato un valore (è fallito, o non scrive «CPU usage», per esempio fuori da macOS): si riprova tra
                    # un secondo, invece di rilanciarlo di continuo consumando proprio la CPU che si vuole misurare.
                    self.fermo.wait(1)
                    continue
                scrittore.writerow([datetime.now(timezone.utc).isoformat(timespec="milliseconds"), valori[2], valori[0], valori[1]])
                f.flush()
                self.campioni += 1

    def avvia(self) -> None:
        self.filo.start()

    def ferma(self) -> None:
        self.fermo.set()
        self.filo.join(timeout=15)


def comando(*argomenti: str) -> str:
    try:
        return subprocess.run(argomenti, capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def info_computer() -> dict:
    memoria = comando("sysctl", "-n", "hw.memsize")
    docker = comando("docker", "info", "--format", "{{.NCPU}} {{.MemTotal}}").split()
    return {"nome": socket.gethostname(), "sistema": comando("uname", "-sr"),
            "cpu": comando("sysctl", "-n", "machdep.cpu.brand_string"), "core": os.cpu_count(),
            "memoria_gib": round(int(memoria) / 2**30, 1) if memoria.isdigit() else None,
            "docker_core": int(docker[0]) if len(docker) == 2 and docker[0].isdigit() else None,
            "docker_memoria_gib": round(int(docker[1]) / 2**30, 1) if len(docker) == 2 and docker[1].isdigit() else None,
            "alimentazione": alimentazione(comando("pmset", "-g", "batt")), "batteria_percentuale": carica_batteria(comando("pmset", "-g", "batt")),
            "risparmio_energetico": risparmio_energetico(comando("pmset", "-g")), "swap": comando("sysctl", "-n", "vm.swapusage")}


def info_commit() -> dict:
    def git(*argomenti: str) -> str:
        return subprocess.run(["git", "-C", str(RADICE), *argomenti], capture_output=True, text=True).stdout.strip()
    return {"hash": git("rev-parse", "HEAD"), "modificato": bool(git("status", "--porcelain"))}


def leggi_parametri() -> dict:
    try:
        import yaml
    except ImportError:
        sys.exit("serve PyYAML per leggere config/parametri.yaml: pip install pyyaml")
    with open(PARAMETRI, encoding="utf-8") as f:
        return yaml.safe_load(f)


def esporta_prometheus(kubectl, cartella: Path, da: datetime, a: datetime, passo_s: float) -> int:
    """`prometheus.csv` come lo scrive harness/esporta: le serie dei tre lavori, una riga per misura."""
    righe = []
    for job in esporta.JOB_PROMETHEUS:
        risposta = json.loads(kubectl(["get", "--raw", esporta.indirizzo_query(job, da, a, passo_s)]))
        righe += esporta.righe_prometheus(risposta)
    righe.sort(key=lambda r: (r[0], r[1], r[2]))
    return esporta.scrivi_csv(cartella / "prometheus.csv", esporta.COLONNE_PROMETHEUS, righe)


def ordine_accettato(url: str) -> bool:
    """Un ordine di prova: True se l'API risponde 2xx."""
    richiesta = urllib.request.Request(url, data=json.dumps({"id": str(uuid.uuid4())}).encode(),
                                       headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(richiesta, timeout=5) as risposta:
            return 200 <= risposta.status < 300
    except (urllib.error.URLError, OSError, ValueError):
        return False


def attesa_servizio(invia, consecutivi: int = 30, massimo_s: float = 180.0, pausa_s: float = 0.2,
                    orologio=time.monotonic, dormi=time.sleep) -> float:
    """Aspetta che l'API accetti `consecutivi` ordini di fila e dice quanti secondi ci sono voluti.

    Un'API appena creata risponde 503 per circa un minuto anche con i pod pronti: il suo pool di connessioni si è
    provato a collegare quando il database non era ancora pronto e ritenta con attese crescenti (visto sul
    cluster il 30/11). Tutti gli ordini di fila perché con più copie dell'API basta una copia ancora in attesa per
    far fallire il filo: con 30 di fila, a rotazione, le ha provate tutte.
    """
    inizio = orologio()
    di_fila = 0
    while di_fila < consecutivi:
        if orologio() - inizio > massimo_s:
            raise ErroreScalata(f"l'API non accetta {consecutivi} ordini di fila entro {massimo_s:g} s")
        di_fila = di_fila + 1 if invia() else 0
        dormi(pausa_s)
    return orologio() - inizio


def controlla_partenza(kubectl, versione: str, massimo_s: float = 90.0, orologio=time.monotonic, dormi=time.sleep) -> None:
    """Controlla che la versione sia quella chiesta e appena creata. Se gli unici problemi sono pod ancora in chiusura
    (in V4 l'API viene ricreata dopo il database, e i vecchi pod ci mettono una trentina di secondi a finire) aspetta,
    al massimo `massimo_s`: sono problemi che passano da soli."""
    inizio = orologio()
    while True:
        pods = json.loads(kubectl(["get", "pods", "-o", "json"]))
        problemi = controlla_versione(pods, versione)
        solo_in_chiusura = bool(problemi) and all(p.endswith("è ancora in chiusura") for p in problemi)
        if not (solo_in_chiusura and orologio() - inizio < massimo_s):
            break
        dormi(3)
    if versione in CON_CODA and not problemi:
        coda = esporta.elenco_code(kubectl(esporta.COMANDO_CODE)).get("ordini")
        if coda is None or coda != (0, 0):
            problemi.append(f"la coda `ordini` non è vuota ({coda}): `make -C deploy/k8s togli` e poi `make {versione.lower()}`")
    if problemi:
        raise ErroreScalata("; ".join(problemi))


def controlli_computer(computer: dict, prova: bool) -> list[str]:
    """Il Mac è nelle condizioni di misura? Solleva ErroreScalata se no (con `prova` il risparmio energetico e la batteria bassa
    passano); restituisce gli avvisi da scrivere in `meta.json`."""
    if computer["risparmio_energetico"] and not prova:
        raise ErroreScalata("il risparmio energetico del Mac è acceso: il processore rallenta e la capacità non sarebbe quella del computer "
                            "(Impostazioni di Sistema, Batteria, Modalità risparmio energetico: Mai). Con --prova parte lo stesso, per provare lo strumento")
    if computer["alimentazione"] == "batteria" and (computer["batteria_percentuale"] or 100) < BATTERIA_MINIMA and not prova:
        raise ErroreScalata(f"il Mac è a batteria al {computer['batteria_percentuale']} %, sotto il {BATTERIA_MINIMA} %: collega il caricatore "
                            "(macOS può accendere da solo il risparmio energetico, e le misure non varrebbero)")
    avvisi = ["il Mac è alimentato a batteria"] if computer["alimentazione"] == "batteria" else []
    if computer["risparmio_energetico"]:
        avvisi.append("il risparmio energetico è acceso: PROVA, i numeri non valgono")
    return avvisi


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--versione", required=True, type=str.upper, choices=VERSIONI)
    parser.add_argument("--gradini", required=True, help="i ritmi dei gradini in ordini/s, crescenti, separati da virgole")
    parser.add_argument("--ambiente", default="locale", help="cartella di data/ (predefinita: locale)")
    parser.add_argument("--contesto", default="kind-kintsugi")
    parser.add_argument("--url", default="http://localhost:8080/ordini")
    parser.add_argument("--nota", default="", help="un testo libero in meta.json (per esempio il perché della scalata)")
    parser.add_argument("--prova", action="store_true",
                        help="una prova dello strumento: parte anche con il risparmio energetico acceso, e `meta.json` dice che i numeri non valgono")
    a = parser.parse_args()
    parametri = leggi_parametri()
    try:
        ritmi = [float(x) for x in a.gradini.split(",")]
    except ValueError:
        sys.exit(f"errore: --gradini vuole numeri separati da virgole: {a.gradini!r}")
    if ritmi != sorted(ritmi) or len(set(ritmi)) != len(ritmi):
        sys.exit("errore: i gradini devono essere crescenti e diversi")
    kubectl = esporta.crea_kubectl(a.contesto, float(parametri["run"]["tempo_massimo_kubectl_s"]))
    try:
        controlla_partenza(kubectl, a.versione)
    except (ErroreScalata, subprocess.SubprocessError, OSError, ValueError) as errore:
        sys.exit(f"errore: {errore}")

    computer = info_computer()
    try:
        avvisi = controlli_computer(computer, a.prova)
    except ErroreScalata as errore:
        sys.exit(f"errore: {errore}")
    # La cartella si crea solo dopo i controlli sul Mac: se la scalata non parte, in data/ non resta una cartella vuota.
    adesso = datetime.now(timezone.utc)
    cartella = RADICE / "data" / a.ambiente / f"capacita-{a.versione}-{adesso:%Y%m%d-%H%M%S}"
    cartella.mkdir(parents=True)
    meta = {"versione": a.versione, "gradini": ritmi, "durata_gradino_s": parametri["capacita"]["durata_gradino_s"],
            "assestamento_gradino_s": parametri["capacita"]["assestamento_gradino_s"], "nota": a.nota,
            "prova": a.prova, "computer": computer, "commit": info_commit(), "ts_inizio": adesso.isoformat(timespec="seconds"), "avvisi": avvisi}
    (cartella / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for avviso in avvisi:
        print(f"ATTENZIONE: {avviso}", file=sys.stderr)
    if shutil.which("caffeinate"):  # il Mac non va in stop finché questo processo è vivo (limite del 10/11)
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    try:
        meta["attesa_servizio_s"] = round(attesa_servizio(lambda: ordine_accettato(a.url)), 1)
    except ErroreScalata as errore:
        sys.exit(f"errore: {errore}")
    print(f"l'API accetta gli ordini dopo {meta['attesa_servizio_s']} s")

    campionatore = Campionatore(cartella / "host.csv")
    campionatore.avvia()
    try:
        carico = subprocess.run([sys.executable, str(CARICO), "--profilo", "gradini", "--gradini", a.gradini,
                                 "--uscita", str(cartella / "client.csv"), "--url", a.url], check=False)
    finally:
        time.sleep(ATTESA_ULTIMA_RACCOLTA_S)
        campionatore.ferma()
    if carico.returncode != 0:
        sys.exit(f"errore: il carico è uscito con codice {carico.returncode}")

    righe_client = (cartella / "client.csv").read_text(encoding="utf-8").splitlines()[1:]
    if not righe_client:
        sys.exit("errore: client.csv non ha richieste")
    istanti = sorted(datetime.fromisoformat(r.split(",")[0]) for r in righe_client)
    try:
        n = esporta_prometheus(kubectl, cartella, istanti[0] - timedelta(seconds=10), istanti[-1] + timedelta(seconds=15),
                               float(parametri["osservabilita"]["intervallo_raccolta_s"]))
    except (esporta.ErroreEsportazione, subprocess.SubprocessError, OSError, ValueError) as errore:
        sys.exit(f"errore: Prometheus: {errore} (client.csv e host.csv ci sono: si può rilanciare solo l'esportazione)")
    meta["ts_fine"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    # Il risparmio energetico può accendersi durante la scalata (macOS lo fa da solo con la batteria bassa): si guarda anche alla fine.
    meta["risparmio_energetico_a_fine"] = risparmio_energetico(comando("pmset", "-g"))
    meta["batteria_percentuale_a_fine"] = carica_batteria(comando("pmset", "-g", "batt"))
    if meta["risparmio_energetico_a_fine"] and not a.prova:
        meta["avvisi"].append("il risparmio energetico si è acceso durante la scalata: i numeri non valgono")
        print("ATTENZIONE: il risparmio energetico si è acceso durante la scalata: i numeri non valgono", file=sys.stderr)
    meta["campioni_cpu"] = campionatore.campioni
    meta["righe_prometheus"] = n
    (cartella / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    argomenti = [sys.executable, str(CAPACITA), str(cartella)]
    analisi = subprocess.run(argomenti, capture_output=True, text=True)
    (cartella / "capacita.txt").write_text(analisi.stdout, encoding="utf-8")
    print(analisi.stdout, end="")
    print(f"cartella     {cartella}")
    if analisi.returncode != 0:
        sys.exit(analisi.stderr.strip() or "errore: l'analisi è fallita")


if __name__ == "__main__":
    main()
