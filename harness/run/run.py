"""Un run completo con un solo comando (issue #122): la figura «Struttura di un run» del «Protocollo di misura».

    python harness/run/run.py --versione V2 --guasto F1 --carico W1 --ritmo 20 --ripetizione 1
    python harness/run/run.py --versione V2 --carico W1 --ritmo 20                   senza guasto
    python harness/run/run.py --versione V3 --carico W2 --mu1 17.7                     W2 (picco), senza guasto
    python harness/run/run.py --versione V3 --worker 10 --carico W2 --mu1 17.7         V3 con 10 worker fissi (variante)
    python harness/run/run.py --versione V4a --guasto F4 --carico W1 --ritmo 27 --ripetizione 1   failover di V4
    python harness/run/run.py --versione V2 --guasto F7 --sonde standard --carico W1 --ritmo 27    F7 con le sonde standard
    Da deploy/k8s:  make run VERSIONE=V2 GUASTO=F1 CARICO=W1 RITMO=20

Crea `data/locale/<run-id>/` e, nell'ordine:

  1. scrive `meta.json` (configurazione, hash del commit, nome e memoria del computer, memoria di Docker) e legge il
     risparmio energetico del Mac (`pmset -g`, #159): se è acceso, o `pmset` non risponde, il run non parte
     (`stato: risparmio energetico non spento`, codice 6), perché verrebbe scartato a fine run dal criterio
     `risparmio_energetico`, che resta (può accendersi anche durante il run). Poi
     guarda sul cluster che Grafana sia spenta (`make grafana`, D0019, #115): se c'è un suo pod, o non si riesce a
     saperlo, il run non parte (`stato: Grafana non spenta`, codice 7), perché il carico di fondo sul computer non
     sarebbe quello degli altri run. Poi
     misura la CPU del Mac a riposo per `run.cpu_riposo_misura_s` secondi (`riposo.csv`, #154): se la media
     raggiunge `run.cpu_riposo_massima_percentuale` il run non parte (`stato: CPU alta a riposo`, codice 4): il Mac
     non è nelle condizioni di misura (altre applicazioni aperte) e il run rischierebbe di essere scartato dal
     criterio `cpu` di analysis/validita.py dopo tutto il suo percorso. Non ne prevede l'esito: è una scelta
     prudente, che può fermare anche un run che sarebbe stato valido. Con
     `--senza-controllo-cpu` (solo per le prove) il controllo si salta e `meta.json` lo dice;
  2. lancia il reset (harness/reset): se fallisce il run non parte e `meta.json` dice perché (codice 2). Poi legge
     sul cluster i periodi delle sonde dell'API e li confronta con la configurazione del run (`--sonde`, predefinita
     `veloci`; le `standard` si usano solo con F7, D0007, #161): se non sono quelli, o non si leggono, il run non parte
     (`stato: sonde non verificate`, codice 5). Vale per tutti i run: le sonde standard rimaste accese cambierebbero
     anche una misura che non è di F7. `meta.json` riporta in `sonde` la configurazione e i periodi letti;
  3. annota swap, carico e risparmio energetico del Mac (`computer_all_inizio` in `meta.json`: con la memoria piena kind
     smette di rispondere, limite del 19/11; con il risparmio energetico il processore rallenta), avvia il campionamento della CPU del computer (`host.csv`, un valore ogni 1,3 s circa, fino alla
     fine del carico) e avvia JMeter (harness/jmeter/carico.py): riscaldamento e riferimento sono i primi minuti del carico;
  4. inietta il guasto al minuto `run.guasto_al_minuto` del carico (harness/faults, con `--alle`: tutto si
     prepara prima e il segnale parte a quell'istante). Il minuto si conta dalla prima richiesta di JMeter.
     Se lo script del guasto non scrive `guasto.json` (il segnale non è partito) il run si ferma subito con
     `stato: guasto fallito` (codice di uscita 3): senza guasto non c'è nulla da misurare. Se invece `guasto.json`
     c'è (il guasto è avvenuto) ma lo script esce con un codice diverso da 0, per esempio perché il container non è
     ripartito entro l'attesa (back-off di Kubernetes) o in V4 il failover non è finito entro l'attesa, la misura è valida: il run
     continua e l'avviso va in `meta.json` (`avvisi`). Se il run si interrompe con un errore, lo script del guasto
     ancora in attesa del suo istante si ferma: non deve mandare il segnale a run finito;
  5. osserva fino al ripristino più `run.osservazione_dopo_ripristino_min`, con il tetto `run.tetto_min`
     (`run.tetto_min_f6_e_w2` per F6 e per W2). Il ripristino si riconosce *durante* il run: si legge
     `jmeter.jtl` mentre JMeter lo scrive e si applica la regola di analysis/fermo.py (5 secondi di fila
     disponibili, a partire da ogni richiesta). Senza questo ogni run durerebbe fino al tetto. È il ripristino
     dell'accettazione. In V3 e V5 l'accettazione non si ferma con il database o i worker fermi: il run finisce
     solo quando, oltre ai 2 minuti, nessun ordine aspetta più nella coda `ordini` (sempre entro il tetto):
     se il carico si fermasse con l'arretrato ancora in coda, gli ultimi ordini ricevuti sarebbero tutti in ritardo
     e il completamento risulterebbe «non ripristinato» solo perché non arrivano altri ordini a provarlo. Si
     contano gli ordini *in attesa* (`messages_ready`), non quelli in lavorazione: con il carico acceso ci sono
     sempre, e la coda «vuota» del tutto non arriva mai (visto in un run vero). La coda si
     guarda solo da quando i 2 minuti sono passati, ogni 5 s: `rabbitmqctl` avvia una macchina virtuale Erlang
     dentro il pod del broker e farlo di continuo durante il run lo disturberebbe. Il fermo del completamento
     si calcola a fine run, con db.csv. Senza guasto il run dura `run.senza_guasti_min`;
  6. ferma JMeter, poi esporta (harness/esporta: db.csv, falliti.csv, duplicati.csv, events.csv, prometheus.csv e
     categorie.py), poi lancia analysis/fermo.py e analysis/ritmo.py e ne salva l'uscita in `fermo.txt` e
     `ritmo.txt`. Infine analysis/validita.py (#125) controlla i criteri di validità, scrive l'esito di ognuno in
     `criteri_di_validita` di `meta.json` e l'uscita in `validita.txt`. Se uno di questi esce con un codice diverso da 0
     (esportazione con anomalie, fermo che non si calcola, ritmo fuori tolleranza, un criterio di validità non
     rispettato) il run è `completato con problemi` e il codice di uscita è 1. Un run vale se il suo `stato` è
     `completato` e `criteri_di_validita.valido` è vero: va scartato e ripetuto altrimenti.


Il Mac non deve andare in stop durante il run (limite del 10/11): lo script si fa tenere sveglio con `caffeinate -i`
se c'è. Vale per V1, V2, V3, V4a, V4s e V5. Il ritmo di W1 e W3 e la capacità μ1
per W2 non hanno un valore predefinito: vengono dalle misure delle #127 e #128.
"""

import argparse
import csv
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

RADICE = Path(__file__).resolve().parents[2]
for sottocartella in ("analysis", "harness/reset", "harness/jmeter", "harness/esporta", "harness/capacita"):
    sys.path.insert(0, str(RADICE / sottocartella))

import carico as modulo_carico  # noqa: E402
import esporta  # noqa: E402
import fermo  # noqa: E402
import reset as modulo_reset  # noqa: E402
import scalata  # noqa: E402
from categorie import ErroreDati, esito_positivo  # noqa: E402

PARAMETRI = RADICE / "config" / "parametri.yaml"
ANTICIPO_GUASTO_S = 20  # lo script del guasto parte così presto prima del minuto: apre le shell e cerca i PID
ATTESA_PRIME_RICHIESTE_S = 90
CON_CODA = {"V3", "V5"}  # le versioni dove l'accettazione non basta: gli ordini accettati stanno nella coda `ordini`
INTERVALLO_CONTROLLO_CODA_S = 5
MARGINE_LETTURA_S = 1.0  # una richiesta finita da meno di così può non essere ancora nel jtl (JMeter scrive a fine richiesta)
LIMITE_RECORD_JTL_B = 1 << 20  # una riga del jtl più lunga è rotta: si scarta invece di aspettarne la fine
CAMPIONI_RIPOSO_MINIMI = 3  # con meno valori della CPU a riposo (top che non risponde) non si sa: il run non parte
CPU_ALTA_A_RIPOSO = 4  # il codice di uscita quando il run non parte per la CPU del Mac
SONDE_NON_VERIFICATE = 5  # il codice di uscita quando sul cluster non ci sono le sonde dichiarate
RISPARMIO_NON_SPENTO = 6  # il codice di uscita quando il run non parte per il risparmio energetico del Mac
GRAFANA_NON_SPENTA = 7  # il codice di uscita quando il run non parte perché sul cluster c'è Grafana (D0019)
# dove `make grafana` mette i suoi pod (deploy/k8s/grafana/): namespace ed etichetta
CERCA_GRAFANA = ["-n", "osservabilita", "get", "pods", "-l", "app=grafana", "-o", "name"]
# le configurazioni delle sonde dell'API (D0007) -> il nome in `sonde.sonda_<nome>_*` di config/parametri.yaml
SONDE = {"veloci": "veloce", "standard": "standard"}

# guasto -> (script in harness/faults, versioni in cui ha senso)
GUASTI = {
    "F1": ("arresto", {"V1", "V2", "V3"}), "F2": ("arresto", {"V3"}), "F3": ("arresto", {"V3"}),
    "F4": ("arresto", {"V1", "V2", "V3", "V4a", "V4s"}), "F5": ("latenza", {"V2", "V3"}), "F7": ("arresto", {"V2"}),
}
VERSIONI = ("V1", "V2", "V3", "V4a", "V4s", "V5")  # scritte come nella matrice di config/parametri.yaml

Richiesta = tuple[float, bool, float]  # come in analysis/fermo.py


def nome_versione(testo: str) -> str:
    """La versione come la scrive la matrice, comunque la si digiti (v4A → V4a), così nome del run, meta.json e
    risultati.csv usano un modo solo; se non è una versione, com'è."""
    return next((v for v in VERSIONI if v.lower() == testo.lower()), testo)


class ErroreRun(RuntimeError):
    """Il run non si può eseguire."""


@dataclass(frozen=True)
class Piano:
    versione: str
    carico: str  # W1, W3 o W2
    guasto: str | None
    ripetizione: int
    ritmo: float | None
    mu1: float | None
    run: dict  # la sezione `run` di config/parametri.yaml
    soglia_percentuale: float
    timeout_client_s: float  # una richiesta partita da più di così è già nel jtl, riuscita o scaduta
    worker: int | None = None  # solo V3: worker fissi diversi da versioni.worker_v3 (D0025); None: quelli della versione
    sonde: str = "veloci"  # le sonde dell'API accese per il run (D0007): "standard" solo con F7

    @property
    def id(self) -> str:
        """«V3-nessuno-W2-r1»; con una variante dei worker «V3-1w-nessuno-W2-r1», con F7 le sonde
        («V2-standard-F7-W1-r1»). La campagna trova la cartella del run dalla fine del nome: due configurazioni diverse
        non devono avere lo stesso id."""
        versione = self.versione
        if self.worker is not None:
            versione = f"{self.versione}-{self.worker}w"
        elif self.guasto == "F7":
            versione = f"{self.versione}-{self.sonde}"
        return "-".join([versione, self.guasto or "nessuno", self.carico, f"r{self.ripetizione}"])

    @property
    def variante(self) -> str | None:
        """Come la scrive la matrice di config/parametri.yaml («W2 V3 1 worker», «F7 V2 sonde standard»): «1 worker»,
        «sonde standard»; None senza variante."""
        if self.worker is not None:
            return f"{self.worker} worker"
        return f"sonde {self.sonde}" if self.guasto == "F7" else None

    @property
    def tetto_s(self) -> float:
        lungo = self.carico == "W2" or self.guasto == "F6"
        return 60 * (self.run["tetto_min_f6_e_w2"] if lungo else self.run["tetto_min"])


def controlla_piano(piano: Piano) -> None:
    if piano.versione not in VERSIONI:
        raise ErroreRun(f"versione {piano.versione}: scegli tra V1, V2, V3, V4a, V4s e V5")
    if piano.worker is not None:
        if piano.versione != "V3":
            raise ErroreRun(f"--worker vale solo per V3 (worker fissi), non per {piano.versione}")
        if piano.worker < 1:
            raise ErroreRun(f"--worker {piano.worker}: serve almeno un worker")
    if piano.guasto is not None:
        if piano.guasto not in GUASTI:
            raise ErroreRun(f"guasto {piano.guasto}: scegli tra {', '.join(sorted(GUASTI))}")
        if piano.versione not in GUASTI[piano.guasto][1]:
            raise ErroreRun(f"il guasto {piano.guasto} non si fa su {piano.versione}: solo su {', '.join(sorted(GUASTI[piano.guasto][1]))}")
    if piano.sonde not in SONDE:
        raise ErroreRun(f"sonde {piano.sonde}: scegli tra {' e '.join(SONDE)}")
    if piano.sonde != "veloci" and piano.guasto != "F7":
        raise ErroreRun(f"le sonde {piano.sonde} si usano solo con il guasto F7 (D0007)")
    if piano.carico in ("W1", "W3") and not piano.ritmo:
        raise ErroreRun(f"il carico {piano.carico} vuole --ritmo (ordini al secondo): il valore viene dalla misura della capacità (#127)")
    if piano.carico == "W2" and not piano.mu1:
        raise ErroreRun("il carico W2 vuole --mu1, la capacità di un worker (#128)")
    if piano.carico not in ("W1", "W3", "W2"):
        raise ErroreRun(f"carico {piano.carico}: W1, W3 o W2")


def quando_fermarsi(piano: Piano, ora: float, t0: float, t_ripristino: float | None, in_attesa: int | None = 0) -> str | None:
    """Il motivo per cui il run finisce adesso, o None se continua.

    `t0` è la prima richiesta del carico, `t_ripristino` l'istante di ripristino dell'accettazione (None se non
    c'è ancora, o senza guasto). Senza guasto il run dura `senza_guasti_min` (con W2, quanto dura il suo profilo);
    con il guasto, fino al ripristino più `osservazione_dopo_ripristino_min`, ma mai oltre il tetto. `in_attesa` sono
    gli ordini della coda `ordini` che nessun worker ha ancora preso (V3 e V5): finché non sono 0 il run continua,
    anche passati i 2 minuti. Gli ordini in lavorazione non contano: con il carico acceso ce ne sono sempre alcuni.
    Va passato solo da quando i 2 minuti sono finiti; None vuol dire «non so» (broker che non risponde) e conta
    come ordini ancora in attesa. Dove non c'è la coda, 0.
    """
    if piano.guasto is None:
        if piano.carico == "W2":  # il profilo W2 ha la sua durata: il carico finisce da solo, o si arriva al tetto
            return "tetto raggiunto" if ora >= t0 + piano.tetto_s else None
        if ora >= t0 + 60 * piano.run["senza_guasti_min"]:
            return "durata senza guasti"
        return None
    if t_ripristino is not None and ora >= t_ripristino + 60 * piano.run["osservazione_dopo_ripristino_min"] and in_attesa == 0:
        return "ripristino più osservazione"
    if ora >= t0 + piano.tetto_s:
        return "tetto raggiunto: ripristino non avvenuto" if t_ripristino is None else "tetto raggiunto"
    return None


def richieste_mature(richieste: list[Richiesta], ora: float, timeout_client_s: float) -> list[Richiesta]:
    """Le richieste partite da abbastanza tempo da essere già nel jtl, riuscite o scadute, in ordine di invio."""
    return sorted(r for r in richieste if r[0] <= ora - timeout_client_s - MARGINE_LETTURA_S)


def fine_ultimo_record(dati: bytes) -> int:
    """Indice dell'ultimo `\\n` che chiude una riga completa del CSV, o -1. Un `\\n` dentro un campo tra virgolette
    (un `failureMessage` su più righe) non chiude niente: lì il numero di virgolette prima è dispari."""
    fine = dati.rfind(b"\n")
    while fine >= 0 and dati.count(b'"', 0, fine) % 2:
        fine = dati.rfind(b"\n", 0, fine)
    return fine


class LettoreJtl:
    """Legge jmeter.jtl mentre JMeter lo scrive: ogni chiamata dà le righe complete arrivate dall'ultima volta.

    Si legge a byte e si decodifica solo fino all'ultima riga completa: una lettura che cade a metà di un carattere
    UTF-8 non rompe niente, e un campo tra virgolette che va a capo resta intero (si dà a `csv.reader` il testo, non
    le righe separate).
    """

    def __init__(self, percorso: Path):
        self.percorso = percorso
        self.posizione = 0
        self.intestazione: list[str] | None = None
        self.resto = b""

    def nuove(self) -> list[Richiesta]:
        if not self.percorso.is_file():
            return []
        with open(self.percorso, "rb") as f:
            f.seek(self.posizione)
            dati = self.resto + f.read()
            self.posizione = f.tell()
        fine = fine_ultimo_record(dati)
        if fine < 0:
            self.resto = dati if len(dati) <= LIMITE_RECORD_JTL_B else b""
            return []
        self.resto = dati[fine + 1:]
        richieste = []
        for campi in csv.reader(io.StringIO(dati[:fine + 1].decode("utf-8", errors="replace"), newline="")):
            if not campi:
                continue
            if self.intestazione is None:
                self.intestazione = campi
                continue
            riga = dict(zip(self.intestazione, campi))
            try:
                richieste.append((int(riga["timeStamp"]) / 1000, esito_positivo(modulo_carico.esito(riga["responseCode"])),
                                  int(riga["elapsed"]) / 1000))
            except (KeyError, ValueError):
                continue  # una riga che non si legge non ferma il run: a fine run la conversione la ricontrolla
        return richieste


def info_host() -> dict:
    def comando(*argomenti) -> str:
        try:
            return subprocess.run(argomenti, capture_output=True, text=True, timeout=20).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    memoria = comando("sysctl", "-n", "hw.memsize")
    docker = comando("docker", "info", "--format", "{{.MemTotal}}")
    return {"nome": socket.gethostname(), "sistema": comando("uname", "-sr"), "cpu": comando("sysctl", "-n", "machdep.cpu.brand_string"),
            "core": os.cpu_count(), "memoria_gib": round(int(memoria) / 2**30, 1) if memoria.isdigit() else None,
            "docker_memoria_gib": round(int(docker) / 2**30, 1) if docker.isdigit() else None}


def info_commit() -> dict:
    def git(*argomenti) -> str:
        return subprocess.run(["git", "-C", str(RADICE), *argomenti], capture_output=True, text=True).stdout.strip()
    return {"hash": git("rev-parse", "HEAD"), "modificato": bool(git("status", "--porcelain"))}


def leggi_risparmio_energetico() -> bool | None:
    """Se il risparmio energetico del Mac è acceso, da `pmset -g`; None se `pmset` non risponde: «non si sa»."""
    pmset = scalata.comando("pmset", "-g")
    return scalata.risparmio_energetico(pmset) if pmset else None


def giudica_risparmio(acceso: bool | None) -> str | None:
    """Perché il run non parte per il risparmio energetico (#159), o None se è spento e il run va avanti."""
    if acceso is False:
        return None
    if acceso:
        cosa = ("il risparmio energetico del Mac è acceso: il processore rallenta e il run verrebbe scartato; "
                "spegnilo (Impostazioni di Sistema, Batteria, Modalità risparmio energetico: Mai)")
    else:
        cosa = ("non si riesce a leggere il risparmio energetico del Mac (`pmset -g` non risponde): controlla che "
                "sia spento")
    return f"{cosa} e attacca il caricatore, perché a batteria macOS può riaccenderlo da solo"


def stato_computer() -> dict:
    """Swap, carico e risparmio energetico del Mac, per `meta.json`. Il testo di `sysctl` resta com'è; accanto ci sono i
    numeri (None se il testo non è quello atteso). `risparmio_energetico` è None se `pmset` non risponde: per
    analysis/validita.py vuol dire «non si sa», quindi il run non vale."""
    swap = scalata.comando("sysctl", "-n", "vm.swapusage")
    carico = scalata.comando("sysctl", "-n", "vm.loadavg")
    usata = re.search(r"used = ([\d.,]+)M", swap)
    numeri = [float(x.replace(",", ".")) for x in re.findall(r"\d+[.,]\d+", carico)]
    return {"swap": swap, "swap_usata_mib": float(usata.group(1).replace(",", ".")) if usata else None,
            "carico": carico, "carico_1_5_15_min": numeri if len(numeri) == 3 else None,
            "risparmio_energetico": leggi_risparmio_energetico()}


def leggi_criteri(cartella: Path) -> dict | None:
    """`criteri_di_validita` scritto da analysis/validita.py in meta.json; None se non c'è."""
    try:
        return json.loads((cartella / "meta.json").read_text(encoding="utf-8")).get("criteri_di_validita")
    except (OSError, ValueError, AttributeError):
        return None


def giudica_cpu_a_riposo(campioni: list[float], secondi: float, soglia_percentuale: float) -> dict:
    """La CPU del Mac a riposo, prima del reset (#154): la media dei campioni contro la soglia. Alla soglia il run non
    parte, come per il criterio `cpu` di validita.py («un run che la raggiunge»). Pochi campioni vogliono dire che `top`
    non ha risposto: non si sa, e il run non parte."""
    esito = {"campioni": len(campioni), "secondi": secondi, "soglia_percentuale": soglia_percentuale,
             "media_percentuale": round(sum(campioni) / len(campioni), 1) if campioni else None}
    if len(campioni) < CAMPIONI_RIPOSO_MINIMI:
        return {**esito, "parte": False,
                "motivo": f"la CPU del Mac a riposo non si è potuta misurare: {len(campioni)} valori in {secondi:g} s "
                          f"(ne servono almeno {CAMPIONI_RIPOSO_MINIMI}; vedi riposo.csv)"}
    if esito["media_percentuale"] >= soglia_percentuale:
        return {**esito, "parte": False,
                "motivo": f"CPU del Mac a riposo al {esito['media_percentuale']:g} % (media di {len(campioni)} valori in "
                          f"{secondi:g} s), non sotto il {soglia_percentuale:g} %: chiudi le altre applicazioni e riprova "
                          "(`top -l 3 | grep \"CPU usage\"` mostra la CPU)"}
    return {**esito, "parte": True}


def giudica_sonde(deployment: dict, versione: str, configurazione: str, sonde: dict) -> dict:
    """I periodi di readiness e liveness del Deployment `api` acceso contro quelli di `configurazione` (#161): le due
    configurazioni di D0007 differiscono solo in questi. `problemi` vuoto: sono quelli del run."""
    nome = SONDE[configurazione]
    attesi = (sonde[f"sonda_{nome}_pronta_periodo_s"], sonde[f"sonda_{nome}_viva_periodo_s"])
    contenitori = deployment.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])
    api = next((c for c in contenitori if c.get("name") == "api"), {})
    accesi = tuple(api.get(s, {}).get("periodSeconds") for s in ("readinessProbe", "livenessProbe"))
    esito = {"configurazione": configurazione, "pronta_periodo_s": accesi[0], "viva_periodo_s": accesi[1], "problemi": []}
    if accesi != attesi:
        comando = f"make {versione.lower()}" + ("-sonde-standard" if configurazione == "standard" else "")
        letti = " e ".join("nessuno" if x is None else f"{x} s" for x in accesi)
        esito["problemi"] = [f"le sonde dell'API accese non sono quelle {configurazione}: periodi di readiness e liveness "
                             f"{letti} invece di {attesi[0]} s e {attesi[1]} s; ricrea la versione con `{comando}`"]
    return esito


def come_testo(secondi: float | None) -> str | None:
    return None if secondi is None else datetime.fromtimestamp(secondi, timezone.utc).isoformat(timespec="milliseconds")


class Ambiente:
    """Tutto quello che tocca il mondo: orologio, processi, cluster. In produzione `AmbienteReale`; nelle prove un finto."""

    def orologio(self) -> float: ...
    def dormi(self, secondi: float) -> None: ...
    def reset(self, piano: Piano) -> dict: ...
    def controlla_sonde(self, piano: Piano) -> dict: ...  # le sonde dell'API accese sul cluster contro quelle del run
    def risparmio_energetico(self) -> bool | None: ...  # prima di tutto; None: `pmset` non risponde
    def grafana_accesa(self) -> bool: ...  # c'è un pod di Grafana sul cluster; prima del reset
    def cpu_a_riposo(self, cartella: Path, secondi: float) -> list[float]: ...  # la CPU del Mac prima del reset (riposo.csv)
    def stato_computer(self) -> dict: ...  # swap, carico e risparmio energetico del Mac, all'inizio e alla fine del carico
    def avvia_campionamento(self, cartella: Path): ...  # la CPU del computer in host.csv; .ferma()
    def avvia_carico(self, piano: Piano, cartella: Path): ...  # .nuove() .vivo() .ferma() .attendi()
    def avvia_guasto(self, piano: Piano, cartella: Path, alle: float): ...  # .vivo() .attendi() (il codice di uscita) .ferma()
    def ts_guasto(self, cartella: Path) -> float | None: ...
    def ordini_in_attesa(self) -> int | None: ...  # gli ordini pronti nella coda `ordini`; None se non si riesce a saperlo
    def dopo_il_run(self, piano: Piano, cartella: Path) -> dict: ...

    def note(self) -> tuple[dict, list[str]]:
        """Quello che l'ambiente aggiunge a meta.json a fine run (su AWS: nodi, orologi, CPU) e i suoi avvisi."""
        return {}, []


class Run:
    def __init__(self, piano: Piano, ambiente: Ambiente, cartella: Path, host: dict | None = None, commit: dict | None = None,
                 controllo_cpu: bool = True):
        self.p, self.a, self.cartella = piano, ambiente, cartella
        self.controllo_cpu = controllo_cpu  # False solo nelle prove (--senza-controllo-cpu)
        self.meta: dict = {}
        self.host, self.commit = host or {}, commit or {}
        self.guasto = None  # lo script del guasto, quando è stato lanciato
        self.campionamento = None  # il campionamento della CPU del computer (host.csv), finché è acceso
        self.avvisi: list[str] = []  # cose che non fermano il run ma vanno lette (finiscono in meta.json)

    def scrivi_meta(self, **campi) -> None:
        self.meta.update(campi)
        (self.cartella / "meta.json").write_text(json.dumps(self.meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def esegui(self) -> int:
        p, a = self.p, self.a
        self.cartella.mkdir(parents=True, exist_ok=True)
        inizio = a.orologio()
        self.scrivi_meta(run_id=self.cartella.name, ambiente=self.cartella.parent.name, versione=p.versione,
                         variante=p.variante, carico={"nome": p.carico, "ritmo": p.ritmo, "mu1": p.mu1}, guasto=p.guasto,
                         ripetizione=p.ripetizione, commit=self.commit, host=self.host, parametri_run=p.run,
                         ts_inizio=come_testo(inizio), stato="avviato")
        # 1. il Mac è nelle condizioni di misura? Prima del reset: il risparmio energetico (immediato) e poi la CPU
        motivo = giudica_risparmio(a.risparmio_energetico())
        if motivo:
            self.scrivi_meta(stato="risparmio energetico non spento", motivo=motivo, ts_fine=come_testo(a.orologio()))
            return RISPARMIO_NON_SPENTO
        try:
            motivo = ("Grafana è accesa: toglila con `make grafana-togli` (deploy/k8s)" if a.grafana_accesa() else None)
        except (subprocess.SubprocessError, OSError) as errore:
            motivo = f"non riesco a sapere se Grafana è accesa: {getattr(errore, 'stderr', None) or errore}"
        if motivo:
            self.scrivi_meta(stato="Grafana non spenta", motivo=motivo, ts_fine=come_testo(a.orologio()))
            return GRAFANA_NON_SPENTA
        if self.controllo_cpu:
            secondi = float(p.run["cpu_riposo_misura_s"])
            riposo = giudica_cpu_a_riposo(a.cpu_a_riposo(self.cartella, secondi), secondi,
                                          float(p.run["cpu_riposo_massima_percentuale"]))
            self.scrivi_meta(cpu_a_riposo=riposo)
            if not riposo["parte"]:
                self.scrivi_meta(stato="CPU alta a riposo", motivo=riposo["motivo"], ts_fine=come_testo(a.orologio()))
                return CPU_ALTA_A_RIPOSO
        else:
            self.scrivi_meta(cpu_a_riposo={"saltato": True})
        # 2. il reset: se non riesce, il run non parte
        try:
            esito_reset = a.reset(p)
        except (modulo_reset.ErroreReset, subprocess.SubprocessError, OSError) as errore:
            esito_reset = {"durata_s": None, "problemi": [str(getattr(errore, "stderr", None) or errore)]}
        self.scrivi_meta(reset=esito_reset)
        if esito_reset["problemi"]:
            self.scrivi_meta(stato="reset fallito", motivo="; ".join(esito_reset["problemi"]), ts_fine=come_testo(a.orologio()))
            return 2
        # le sonde dell'API: dopo il reset, che ricrea i pod ma non cambia le sonde del Deployment
        try:
            sonde = a.controlla_sonde(p)
        except (subprocess.SubprocessError, OSError, ValueError) as errore:
            sonde = {"configurazione": p.sonde, "problemi": ["non riesco a leggere le sonde dell'API: "
                                                             f"{getattr(errore, 'stderr', None) or errore}"]}
        self.scrivi_meta(sonde=sonde)
        if sonde["problemi"]:
            self.scrivi_meta(stato="sonde non verificate", motivo="; ".join(sonde["problemi"]), ts_fine=come_testo(a.orologio()))
            return SONDE_NON_VERIFICATE
        # 3. il Mac, il campionamento della sua CPU e il carico; qualunque cosa succeda da qui in poi, JMeter e il
        # campionamento non devono restare accesi
        self.scrivi_meta(computer_all_inizio=a.stato_computer())
        self.campionamento = a.avvia_campionamento(self.cartella)
        try:
            carico = a.avvia_carico(p, self.cartella)
            try:
                return self.dal_carico_in_poi(carico, inizio)
            except BaseException as errore:
                try:
                    carico.ferma()
                finally:
                    guasto_fermato = self.ferma_guasto()
                self.scrivi_meta(stato="errore", motivo=f"{type(errore).__name__}: {errore}", guasto_fermato=guasto_fermato,
                                 ts_fine=come_testo(a.orologio()))
                raise
        finally:
            self.ferma_campionamento()

    def ferma_campionamento(self) -> None:
        """Il campionamento della CPU finisce con il carico, prima dell'esportazione: dopo non c'è più niente da misurare."""
        campionamento, self.campionamento = self.campionamento, None
        if campionamento is not None:
            campionamento.ferma()

    def ferma_guasto(self) -> bool:
        """Lo script del guasto aspetta il suo `--alle` e manda il segnale da solo: se il run si interrompe prima, deve
        fermarsi, o il segnale partirebbe a run finito (magari durante il reset del run dopo). True se era ancora vivo."""
        if self.guasto is None or not self.guasto.vivo():
            return False
        self.guasto.ferma()
        return True

    def dal_carico_in_poi(self, carico, inizio: float) -> int:
        p, a = self.p, self.a
        richieste: list[Richiesta] = []
        t0 = None
        scadenza = a.orologio() + ATTESA_PRIME_RICHIESTE_S
        while t0 is None:
            richieste += carico.nuove()
            if richieste:
                t0 = min(r[0] for r in richieste)
            elif not carico.vivo() or a.orologio() > scadenza:
                carico.ferma()
                self.scrivi_meta(stato="errore", motivo="JMeter non ha inviato nessuna richiesta", ts_fine=come_testo(a.orologio()))
                return 1
            else:
                a.dormi(0.5)
        self.scrivi_meta(carico_t0=come_testo(t0))
        # 4. e 5. il guasto e l'osservazione
        t_guasto_previsto = None
        t_guasto = t_ripristino = codice_guasto = None
        motivo = None
        in_attesa = ultimo_controllo_coda = None  # gli ordini in attesa in `ordini` (V3, V5) e quando li abbiamo contati
        while motivo is None:
            a.dormi(1.0)
            nuove = carico.nuove()
            richieste += nuove
            if nuove and min(r[0] for r in nuove) < t0:
                # JMeter scrive una riga quando la richiesta finisce: se la prima partita è lenta (avvio a freddo dell'API)
                # alla prima lettura ne mancava una più vecchia, e t0 (e il minuto del guasto) sarebbero in ritardo
                t0 = min(r[0] for r in nuove)
                self.scrivi_meta(carico_t0=come_testo(t0))
            ora = a.orologio()
            if p.guasto and self.guasto is None:
                t_guasto_previsto = t0 + 60 * p.run["guasto_al_minuto"]
                if ora >= t_guasto_previsto - ANTICIPO_GUASTO_S:
                    self.guasto = a.avvia_guasto(p, self.cartella, t_guasto_previsto)
            guasto = self.guasto
            if guasto is not None and t_guasto is None:
                t_guasto = a.ts_guasto(self.cartella)
                if t_guasto is not None:
                    self.scrivi_meta(guasto_ts=come_testo(t_guasto))
            if guasto is not None and codice_guasto is None and not guasto.vivo():
                # Lo script del guasto è finito. Senza guasto.json il segnale non è partito: non c'è nulla da misurare.
                # Con guasto.json il guasto è avvenuto, anche se lo script è uscito male (il container non è ripartito
                # entro l'attesa, o in V4 il failover non è finito): la misura è valida e il run continua.
                codice_guasto = guasto.attendi()
                t_guasto = t_guasto if t_guasto is not None else a.ts_guasto(self.cartella)
                if t_guasto is None:
                    motivo = "guasto fallito"
                    continue
                if codice_guasto != 0:
                    self.avvisi.append(f"lo script del guasto è uscito con codice {codice_guasto} dopo aver provocato il "
                                       "guasto (guasto.json ha l'istante, il run continua): vedi guasto.txt e guasto.json")
            if t_guasto is not None and t_ripristino is None:
                # Solo le richieste finite: quelle degli ultimi secondi che scadranno per timeout non sono ancora nel jtl,
                # mentre quelle riuscite sì, e un fermo intermittente sembrerebbe finito.
                mature = richieste_mature(richieste, ora, p.timeout_client_s)
                try:
                    t_ripristino = fermo.ripristino(mature, t_guasto, p.run["ripristino_secondi_consecutivi"],
                                                    p.soglia_percentuale)
                except ErroreDati:
                    t_ripristino = None
                if t_ripristino is not None:
                    self.scrivi_meta(ripristino_accettazione=come_testo(t_ripristino))
            # In V3 e V5 la coda si guarda solo da quando i minuti di osservazione sono passati, ogni pochi secondi
            if (p.versione in CON_CODA and t_ripristino is not None
                    and ora >= t_ripristino + 60 * p.run["osservazione_dopo_ripristino_min"]):
                if ultimo_controllo_coda is None or ora - ultimo_controllo_coda >= INTERVALLO_CONTROLLO_CODA_S:
                    in_attesa, ultimo_controllo_coda = a.ordini_in_attesa(), ora
            else:
                in_attesa = 0 if p.versione not in CON_CODA else None
            motivo = quando_fermarsi(p, ora, t0, t_ripristino, in_attesa)
            if motivo is None and not carico.vivo():
                motivo = "il carico è finito da solo"
        # 6. si ferma il carico, si esporta e si analizza
        carico.ferma()
        carico.attendi()
        self.ferma_campionamento()
        guasto = self.guasto
        if guasto is not None and codice_guasto is None:
            codice_guasto = guasto.attendi()
        fine_carico = a.orologio()
        fine = {"motivo": motivo, "ts": come_testo(fine_carico)}
        if p.versione in CON_CODA and p.guasto:
            fine["ordini_in_attesa"] = in_attesa  # None: non si è guardato (ripristino non avvenuto) o il broker non rispondeva
        # di nuovo lo stato del Mac: il risparmio energetico può accendersi durante il run (macOS lo fa da solo a batteria
        # bassa), e validita.py lo guarda all'inizio e alla fine, come le misure di capacità
        self.scrivi_meta(fine_osservazione=fine, guasto_codice_uscita=codice_guasto, computer_a_fine=a.stato_computer())
        analisi = a.dopo_il_run(p, self.cartella)
        note, avvisi = a.note()
        self.avvisi += avvisi
        criteri = leggi_criteri(self.cartella)  # lo ha scritto validita.py in meta.json: va tenuto, il file si riscrive da qui
        con_problemi = {nome: codice for nome, codice in analisi.items() if codice != 0}
        stato = {"stato": "completato"}
        if motivo == "guasto fallito":
            stato = {"stato": "guasto fallito", "motivo": f"lo script del guasto è uscito con codice {codice_guasto} e "
                                                          "guasto.json non c'è (vedi guasto.txt)"}
        elif con_problemi:
            motivi = [f"{nome} è uscito con codice {codice} (vedi {nome}.txt)" for nome, codice in con_problemi.items() if nome != "validita"]
            if "validita" in con_problemi:
                motivi.append("run non valido: " + "; ".join((criteri or {}).get("motivi") or ["vedi validita.txt"]))
            stato = {"stato": "completato con problemi", "motivo": "; ".join(motivi)}
        self.scrivi_meta(analisi=analisi, avvisi=self.avvisi, ts_fine=come_testo(a.orologio()),
                         durata_s=round(a.orologio() - inizio, 1), criteri_di_validita=criteri, **note, **stato)
        if motivo == "guasto fallito":
            return 3
        return 1 if con_problemi else 0


class AmbienteReale(Ambiente):
    per_zona = False  # dove il reset vuole le copie dell'API: sul nodo `calcolo` (D0006); su AWS una per zona (aws.py)
    argomenti_arresto: tuple[str, ...] = ()  # come arresto.py arriva al nodo: di suo, con docker exec nel nodo di kind

    def __init__(self, contesto: str = "kind-kintsugi", ingresso: str = "http://localhost:8080", *,
                 tempo_massimo_kubectl_s: float):
        self.contesto, self.ingresso = contesto, ingresso
        self.tempo_massimo_kubectl_s = tempo_massimo_kubectl_s  # per i comandi che il run lancia da solo (la coda)

    def orologio(self) -> float:
        return time.time()

    def dormi(self, secondi: float) -> None:
        time.sleep(secondi)

    def kubectl(self, parametri: list[str], tempo_massimo_s: float | None = None) -> str:
        """Con `tempo_massimo_s` un comando appeso (broker che non risponde) ferma quel controllo e non il run. Il reset
        no: i suoi `rollout status` hanno già il loro `--timeout`, più lungo."""
        return subprocess.run(["kubectl", "--context", self.contesto, *parametri], check=True, capture_output=True,
                              text=True, timeout=tempo_massimo_s).stdout

    def reset(self, piano: Piano) -> dict:
        parametri = leggi_parametri()
        versione = modulo_reset.versione_attesa(piano.versione.lower(), parametri, piano.worker)
        r = modulo_reset.Reset(self.kubectl, versione, self.ingresso, per_zona=self.per_zona)
        return r.esegui()

    def controlla_sonde(self, piano: Piano) -> dict:
        testo = self.kubectl(["get", "deployment", "api", "-o", "json"], self.tempo_massimo_kubectl_s)
        return giudica_sonde(json.loads(testo), piano.versione, piano.sonde, leggi_parametri()["sonde"])

    def grafana_accesa(self) -> bool:
        return bool(self.kubectl(CERCA_GRAFANA, self.tempo_massimo_kubectl_s).strip())

    def info_host(self) -> dict:
        return info_host()

    def stato_computer(self) -> dict:
        return stato_computer()

    def risparmio_energetico(self) -> bool | None:
        return leggi_risparmio_energetico()

    def cpu_a_riposo(self, cartella: Path, secondi: float) -> list[float]:
        """Lo stesso campionatore di host.csv, per `secondi`, in riposo.csv: i valori della CPU di tutti i core."""
        campionatore = scalata.Campionatore(cartella / "riposo.csv")
        campionatore.avvia()
        time.sleep(secondi)
        campionatore.ferma()
        return valori_cpu(cartella / "riposo.csv")

    def avvia_campionamento(self, cartella: Path):
        campionatore = scalata.Campionatore(cartella / "host.csv")
        campionatore.avvia()
        return campionatore

    def avvia_carico(self, piano: Piano, cartella: Path):
        porta = porta_udp_libera()  # JMeter ascolta Shutdown e StopTestNow solo qui: non un altro JMeter rimasto acceso
        argomenti = [sys.executable, str(RADICE / "harness/jmeter/carico.py"), "--uscita", str(cartella / "client.csv"),
                     "--porta-comandi", str(porta), "--url", self.ingresso.rstrip("/") + "/ordini"]
        if piano.carico == "W2":
            argomenti += ["--profilo", "w2", "--mu1", f"{piano.mu1:g}"]
        else:
            argomenti += ["--profilo", "costante", "--ritmo", f"{piano.ritmo:g}", "--durata",
                          f"{piano.tetto_s if piano.guasto else 60 * piano.run['senza_guasti_min']:g}"]
        return CaricoReale(argomenti, cartella, porta)

    def avvia_guasto(self, piano: Piano, cartella: Path, alle: float):
        script = GUASTI[piano.guasto][0]
        argomenti = [sys.executable, str(RADICE / f"harness/faults/{script}.py"), "--cartella", str(cartella),
                     "--contesto", self.contesto, "--alle", come_testo(alle)]
        if script == "arresto":
            argomenti += ["--guasto", piano.guasto, *self.argomenti_arresto]
        return ProcessoReale(argomenti, cartella / "guasto.txt")

    def ts_guasto(self, cartella: Path) -> float | None:
        try:
            return fermo.istante(json.loads((cartella / "guasto.json").read_text(encoding="utf-8"))["ts_guasto"], "guasto.json")
        except (OSError, ValueError, KeyError, ErroreDati):
            return None

    def ordini_in_attesa(self) -> int | None:
        try:
            return esporta.elenco_code(self.kubectl(esporta.COMANDO_CODE, self.tempo_massimo_kubectl_s)).get("ordini", (None, None))[0]
        except (subprocess.SubprocessError, OSError):
            return None

    def dopo_il_run(self, piano: Piano, cartella: Path) -> dict:
        def lancia(nome: str, *argomenti: str) -> int:
            r = subprocess.run([sys.executable, *argomenti], capture_output=True, text=True)
            (cartella / f"{nome}.txt").write_text(r.stdout + r.stderr, encoding="utf-8")
            return r.returncode
        esito = {"esportazione": lancia("esportazione", str(RADICE / "harness/esporta/esporta.py"), str(cartella),
                                        "--contesto", self.contesto)}
        if piano.guasto and (cartella / "guasto.json").is_file():
            esito["fermo"] = lancia("fermo", str(RADICE / "analysis/fermo.py"), str(cartella))
        esito["ritmo"] = lancia("ritmo", str(RADICE / "analysis/ritmo.py"), str(cartella))
        esito["validita"] = lancia("validita", str(RADICE / "analysis/validita.py"), str(cartella))  # dopo l'esportazione: legge eventi e Prometheus
        return esito


def valori_cpu(percorso: Path) -> list[float]:
    """La colonna `cpu_percentuale` di un file del campionatore (host.csv, riposo.csv); vuota se il file non c'è."""
    try:
        with open(percorso, newline="", encoding="utf-8") as f:
            return [float(r["cpu_percentuale"]) for r in csv.DictReader(f) if r.get("cpu_percentuale")]
    except (OSError, ValueError, KeyError):
        return []


def porta_udp_libera() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ProcessoReale:
    """Uno script lanciato dal run, in una sessione sua: lo script può lanciare altri processi (JMeter, le shell nei
    nodi) e `termina` li ferma tutti. `terminate()` fermerebbe solo lo script e lascerebbe JMeter acceso a mandare ordini."""

    def __init__(self, argomenti: list[str], uscita: Path):
        self.f = open(uscita, "w", encoding="utf-8")
        self.p = subprocess.Popen(argomenti, stdout=self.f, stderr=subprocess.STDOUT, start_new_session=True)

    def vivo(self) -> bool:
        return self.p.poll() is None

    def gruppo_vivo(self) -> bool:
        """C'è ancora un processo del gruppo (anche se lo script è già uscito)."""
        self.p.poll()  # lo script che è uscito non resti uno zombie, che conterebbe come vivo
        try:
            os.killpg(self.p.pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def termina(self, attesa_s: float = 5.0) -> None:
        """SIGTERM a tutto il gruppo, poi SIGKILL a chi resta dopo `attesa_s`."""
        for segnale, attesa in ((signal.SIGTERM, attesa_s), (signal.SIGKILL, 2.0)):
            try:
                os.killpg(self.p.pid, segnale)
            except ProcessLookupError:
                break
            scadenza = time.monotonic() + attesa
            while self.gruppo_vivo() and time.monotonic() < scadenza:
                time.sleep(0.05)
            if not self.gruppo_vivo():
                break
        self.f.close()

    def ferma(self) -> None:
        self.termina()

    def attendi(self, secondi: float = 180) -> int | None:
        try:
            codice = self.p.wait(timeout=secondi)
        except subprocess.TimeoutExpired:
            self.termina()
            codice = None
        self.f.close()
        return codice


class CaricoReale(ProcessoReale):
    # i comandi a JMeter e quanto aspettare dopo ciascuno
    COMANDI = ((b"Shutdown", 4.0), (b"StopTestNow", 10.0))

    def __init__(self, argomenti: list[str], cartella: Path, porta_comandi: int):
        super().__init__(argomenti, cartella / "carico.txt")
        self.porta = porta_comandi
        self.lettore = LettoreJtl(cartella / "jmeter.jtl")

    def nuove(self) -> list[Richiesta]:
        return self.lettore.nuove()

    def ferma(self) -> None:
        """Niente nuovi arrivi (`Shutdown`), si lasciano finire le richieste in volo; poi `StopTestNow`.

        Dopo `Shutdown` il processo di JMeter resta acceso a lungo (provato: oltre 2 minuti): `StopTestNow` lo
        chiude in un secondo e i risultati restano scritti. I comandi vanno alla porta scelta da questo run. Se non
        bastano, o se `carico.py` è già morto e JMeter no, si ferma tutto il gruppo di processi.
        """
        if self.vivo():
            for comando, attesa_s in self.COMANDI:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.sendto(comando, ("127.0.0.1", self.porta))
                scadenza = time.monotonic() + attesa_s
                while self.vivo() and time.monotonic() < scadenza:
                    time.sleep(0.2)
                if not self.vivo():
                    break
        if self.gruppo_vivo():
            self.termina()


def leggi_parametri() -> dict:
    try:
        import yaml
    except ImportError:
        sys.exit("serve PyYAML per leggere config/parametri.yaml: pip install pyyaml")
    with open(PARAMETRI, encoding="utf-8") as f:
        return yaml.safe_load(f)


def crea_ambiente(piattaforma: str, contesto: str | None, ingresso: str | None, tempo_massimo_kubectl_s: float) -> AmbienteReale:
    scelti = {k: v for k, v in (("contesto", contesto), ("ingresso", ingresso)) if v is not None}
    if piattaforma == "aws":
        import aws  # solo lì: in locale non serve
        return aws.AmbienteAWS(**scelti, tempo_massimo_kubectl_s=tempo_massimo_kubectl_s)
    return AmbienteReale(**scelti, tempo_massimo_kubectl_s=tempo_massimo_kubectl_s)


def id_del_run(piano: Piano, ora: datetime) -> str:
    return f"{ora.strftime('%Y%m%d-%H%M%S')}-{piano.id}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--versione", required=True, type=nome_versione, choices=VERSIONI)
    parser.add_argument("--worker", type=int, default=None,
                        help="solo V3: worker fissi al posto di versioni.worker_v3 (le varianti 1 e 10 worker, D0025)")
    parser.add_argument("--sonde", default="veloci", type=str.lower, choices=list(SONDE),
                        help="le sonde dell'API accese sul cluster: standard solo con F7, dopo make v2-sonde-standard")
    parser.add_argument("--carico", required=True, type=str.upper, choices=["W1", "W3", "W2"])
    parser.add_argument("--guasto", default=None, type=str.upper, help="F1, F2, F3, F4, F5 o F7; senza: nessun guasto")
    parser.add_argument("--ritmo", type=float, default=None, help="ordini al secondo (W1 e W3)")
    parser.add_argument("--mu1", type=float, default=None, help="capacità di un worker in ordini/s (W2)")
    parser.add_argument("--ripetizione", type=int, default=1)
    parser.add_argument("--ambiente", default="locale", help="cartella di data/ (predefinita: locale)")
    parser.add_argument("--piattaforma", choices=["locale", "aws"], default="locale",
                        help="aws: i run dalla macchina di JMeter del cluster di deploy/aws (harness/run/aws.py)")
    parser.add_argument("--contesto", default=None, help="contesto di kubectl (predefinito: quello della piattaforma)")
    parser.add_argument("--ingresso", default=None, help="indirizzo dell'API (predefinito: quello della piattaforma)")
    parser.add_argument("--senza-controllo-cpu", action="store_true",
                        help="non misura la CPU del Mac a riposo prima del reset (solo per le prove: meta.json lo dice)")
    a = parser.parse_args()
    parametri = leggi_parametri()
    # `--worker 3` è V3 com'è: stesso id e stessa riga dei run di sempre, non una variante.
    worker = None if a.versione == "V3" and a.worker == parametri["versioni"]["worker_v3"] else a.worker
    piano = Piano(a.versione, a.carico, a.guasto, a.ripetizione, a.ritmo, a.mu1, parametri["run"],
                  float(parametri["tempi"]["soglia_secondo_disponibile_percentuale"]),
                  float(parametri["tempi"]["timeout_client_s"]), worker, a.sonde)
    try:
        controlla_piano(piano)
        modulo_reset.versione_attesa(piano.versione.lower(), parametri, piano.worker)  # i limiti di --worker
    except (ErroreRun, modulo_reset.ErroreReset) as errore:
        sys.exit(f"errore: {errore}")
    cartella = RADICE / "data" / a.ambiente / id_del_run(piano, datetime.now(timezone.utc))
    if shutil.which("caffeinate"):  # il Mac non va in stop finché questo processo è vivo (limite del 10/11)
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    try:
        ambiente = crea_ambiente(a.piattaforma, a.contesto, a.ingresso, float(parametri["run"]["tempo_massimo_kubectl_s"]))
    except (RuntimeError, subprocess.SubprocessError, OSError) as errore:
        sys.exit(f"errore: {getattr(errore, 'stderr', None) or errore}")
    run = Run(piano, ambiente, cartella, ambiente.info_host(), info_commit(), controllo_cpu=not a.senza_controllo_cpu)
    codice = run.esegui()
    stato = run.meta.get("stato")
    print(f"run {cartella.name}: {stato}" + (f" ({run.meta.get('motivo')})" if run.meta.get("motivo") else "")
          + f"; file in {cartella}")
    for avviso in run.meta.get("avvisi", []):
        print(f"avviso: {avviso}")
    sys.exit(codice)


if __name__ == "__main__":
    main()
