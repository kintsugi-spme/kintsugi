"""La campagna di misura in ordine casuale, a blocchi (issue #126, D0025).

    python harness/campagna/campagna.py --piano                 l'elenco dei run nell'ordine in cui si faranno
    python harness/campagna/campagna.py --piano --seme 12345    lo stesso, con un seme scelto (senza salvarlo)
    python harness/campagna/campagna.py                         un blocco: crea la campagna se non c'è, poi lancia i run
    python harness/campagna/campagna.py --seme 12345            la prima volta: crea la campagna con questo seme

**Il piano.** Ogni gruppo di `matrice` (config/parametri.yaml) dà `ripetizioni` run per ogni sua configurazione: il
totale è `run_totali`, quello che calcola docs/scripts/parametri.py (regola 5 di parametri.yaml). Una configurazione
è «guasto versione» (sotto W1) o «carico versione» (senza guasto), con una variante dopo la versione dove serve
(«F7 V2 sonde standard», «W2 V3 1 worker»). L'elenco si mescola con `random.Random(seme)`: con lo stesso seme l'ordine
è lo stesso (capitolo «Protocollo di misura»: configurazioni e ripetizioni mescolate).

**Il file della campagna**, `data/<ambiente>/campagna.json` (predefinito `data/campagna/`, non `data/locale/`: lì ci
sono le prove fatte a mano, che finirebbero in `risultati.csv` accanto ai run della campagna): il seme, il piano, la
`coda` (i run ancora da fare, nell'ordine) e tutto quello che è stato eseguito, con il run-id, il codice di uscita di
run.py e se il run vale. Si riscrive dopo ogni run: una campagna interrotta riparte dal primo run della coda.

**Lo stesso codice per tutta la campagna.** La campagna si crea e ogni blocco parte solo con la copia di lavoro senza
modifiche, e un blocco solo dallo stesso commit con cui la campagna è stata creata (`commit` in `campagna.json`): ogni
`make vX` ricostruisce l'immagine dalla copia di lavoro, e run.py, l'analisi e config/parametri.yaml si leggono da lì.
Così un blocco lanciato da un altro branch non fa run con un altro codice.

**Un blocco** (D0025) è un lancio di questo script. Ricrea la versione del run di controllo (`make vX` in
deploy/k8s, che toglie quella accesa), fa il run di controllo (`campagna.run_di_controllo`, fuori dalla matrice,
ripetizione 0) e poi i run della coda, uno dopo l'altro, finché la coda è vuota o sono passate `campagna.blocco_ore`
ore: il run in corso finisce, quelli dopo aspettano il blocco seguente. Prima di ogni run, se la versione cambia, la
ricrea con `make`. Ogni run lo fa harness/run/run.py, con il suo reset e i suoi controlli.

**L'esito di ogni run**, da `meta.json`:

    valido                      stato `completato` e `criteri_di_validita.valido`: il run esce dalla coda;
    non valido, da ripetere     criteri non rispettati, reset fallito, guasto fallito: il run torna in fondo alla
                                coda (D0025); dopo `campagna.tentativi_massimi` tentativi di questo tipo dello stesso
                                run la campagna si ferma, perché qualcosa non va nell'ambiente (le fermate «da
                                esaminare» non contano: il run non è stato fatto, o non per colpa del run);
    da esaminare                risparmio energetico non spento (codice 6), Grafana non spenta (codice 7), CPU alta a
                                riposo (codice 4), sonde non verificate (codice 5), errore, esportazione o analisi con
                                anomalie e criteri rispettati, meta.json che non si legge: la campagna si ferma e il run
                                resta il primo della coda. Si guarda la cartella del run, si sistema e si rilancia.

Un run di controllo non valido ferma il blocco: l'ambiente non è quello degli altri blocchi. A fine blocco si
aggiorna `data/<ambiente>/risultati.csv` con analysis/risultati.py.

**Su AWS** (`--piattaforma aws`, #204; report/piano-sessioni-aws.md) si lancia dalla macchina di JMeter e cambiano il
piano e la fine del blocco, che lì si chiama sessione. Il piano è la sezione `aws` di config/parametri.yaml: a giri, con
le configurazioni in ordine casuale dentro ogni giro. Una sessione fa i primi `--giri` giri ancora in coda (di suo
`aws.aws_giri_per_sessione`); un run da ripetere torna in fondo ai giri della sessione; con `--ore` un giro nuovo comincia
solo se resta il tempo per finirlo.

    python harness/campagna/campagna.py --piattaforma aws --ambiente aws --ore 4.5
    python harness/campagna/campagna.py --piattaforma aws --ambiente aws-prova --giri 1     la prova generale

run.py fa tutte le versioni, V1-V5, e V3 con 1 e 10 worker fissi (`--worker`, #130): la versione resta V3, accesa
con `make v3`, e i worker li porta al numero giusto il reset di ogni run. F7 si fa con due configurazioni delle sonde
(D0007, #161): per le standard la versione si accende con `make v2-sonde-standard`, e al primo run dopo che vuole le
veloci si ricrea con `make v2`; run.py controlla sul cluster che le sonde accese siano quelle del run. `--piano` dice
se qualche run della matrice non si può lanciare, e un blocco si ferma prima di uno di questi.
"""

import argparse
import json
import random
import secrets
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

RADICE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RADICE / "harness" / "run"))

import run as modulo_run  # noqa: E402

PARAMETRI = RADICE / "config" / "parametri.yaml"
CARICHI = ("W1", "W2", "W3")
# Le varianti che run.py fa già: le sonde «veloci» sono quelle di tutti i run, 3 worker sono quelli di V3 (D0007, D0015)
VARIANTI_PREDEFINITE = {None, "sonde veloci", "3 worker"}


class ErroreCampagna(RuntimeError):
    """La campagna non può andare avanti: il messaggio dice perché e cosa fare."""


SONDE_STANDARD = "sonde standard"  # F7 con le sonde standard: stessa versione, un altro deploy (D0007, #161)


def sonde_della_variante(variante: str | None) -> str:
    """«sonde standard» → standard; ogni altro run ha le sonde veloci (D0007)."""
    return "standard" if variante == SONDE_STANDARD else "veloci"


def worker_della_variante(variante: str | None) -> int | None:
    """«1 worker» → 1, «10 worker» → 10 (V3 con worker fissi, D0025). None per «3 worker», che è V3 com'è
    (VARIANTI_PREDEFINITE), e per le varianti che non sono un numero di worker."""
    if variante in VARIANTI_PREDEFINITE:
        return None
    parti = variante.split()
    return int(parti[0]) if len(parti) == 2 and parti[0].isdigit() and parti[1] == "worker" else None


@dataclass(frozen=True)
class RunDelPiano:
    n: int  # posizione nella matrice, da 1: identifica il run anche dopo il mescolamento; 0 per il run di controllo
    gruppo: str
    configurazione: str
    ripetizione: int  # da 1; 0 per il run di controllo
    versione: str
    carico: str
    guasto: str | None
    variante: str | None

    @property
    def controllo(self) -> bool:
        return self.ripetizione == 0


def da_accendere(r: RunDelPiano) -> str:
    """Il `make` di deploy/k8s che accende la configurazione del run: la versione, o V2 con le sonde standard."""
    return f"{r.versione}-sonde-standard" if r.variante == SONDE_STANDARD else r.versione


def leggi_configurazione(testo: str) -> tuple[str, str, str | None, str | None]:
    """«F1 V2» → (V2, W1, F1, None); «W2 V3 1 worker» → (V3, W2, None, «1 worker»)."""
    parti = testo.split()
    if len(parti) < 2:
        raise ErroreCampagna(f"configurazione «{testo}»: servono almeno «guasto versione» o «carico versione»")
    primo, versione, variante = parti[0].upper(), parti[1], " ".join(parti[2:]) or None
    if primo in CARICHI:
        return versione, primo, None, variante
    if primo.startswith("F") and primo[1:].isdigit():
        return versione, "W1", primo, variante  # i guasti si iniettano sotto W1 (capitolo «Protocollo di misura»)
    raise ErroreCampagna(f"configurazione «{testo}»: «{parti[0]}» non è un carico (W1, W2, W3) né un guasto (F1…F7)")


def costruisci_piano(matrice: list[dict]) -> list[RunDelPiano]:
    """Tutti i run della matrice, nell'ordine in cui sono scritti: gruppo, configurazione, ripetizione."""
    piano = []
    for gruppo in matrice:
        for configurazione in gruppo["configurazioni"]:
            versione, carico, guasto, variante = leggi_configurazione(configurazione)
            for ripetizione in range(1, int(gruppo["ripetizioni"]) + 1):
                piano.append(RunDelPiano(len(piano) + 1, gruppo["gruppo"], configurazione, ripetizione, versione, carico,
                                         guasto, variante))
    return piano


def run_totali(matrice: list[dict]) -> int:
    """La stessa somma di docs/scripts/parametri.py (`run_totali`): ripetizioni × configurazioni, per gruppo."""
    return sum(int(g["ripetizioni"]) * len(g["configurazioni"]) for g in matrice)


def mescola(piano: list[RunDelPiano], seme: int) -> list[int]:
    """L'ordine dei run (i loro `n`): con lo stesso seme, lo stesso ordine."""
    ordine = [r.n for r in piano]
    random.Random(seme).shuffle(ordine)
    return ordine


def costruisci_piano_aws(aws: dict) -> list[RunDelPiano]:
    """I run delle sessioni AWS: ogni configurazione una volta per giro. La ripetizione è il giro."""
    piano = []
    for configurazione in aws["configurazioni"]:
        versione, carico, guasto, variante = leggi_configurazione(configurazione)
        for giro in range(1, int(aws["aws_giri"]) + 1):
            piano.append(RunDelPiano(len(piano) + 1, "AWS", configurazione, giro, versione, carico, guasto, variante))
    return piano


def mescola_a_giri(piano: list[RunDelPiano], seme: int) -> list[int]:
    """Un giro dopo l'altro, in ordine casuale dentro ogni giro: una sessione interrotta lascia giri interi."""
    caso, ordine = random.Random(seme), []
    for giro in sorted({r.ripetizione for r in piano}):
        del_giro = [r.n for r in piano if r.ripetizione == giro]
        caso.shuffle(del_giro)
        ordine += del_giro
    return ordine


def run_di_controllo(configurazione: str) -> RunDelPiano:
    versione, carico, guasto, variante = leggi_configurazione(configurazione)
    return RunDelPiano(0, "run di controllo", configurazione, 0, versione, carico, guasto, variante)


def ritmo_e_mu1(r: RunDelPiano, parametri: dict) -> tuple[float | None, float | None]:
    """Il ritmo di W1 e W3 e la μ1 di W2, da config/parametri.yaml (D0022, D0023)."""
    carichi = parametri["carichi"]
    if r.carico == "W1":
        return float(carichi["w1_ritmo_ordini_s"]), None
    if r.carico == "W3":
        chiave = f"w3_ritmo_{r.versione.lower()}_ordini_s"
        return (float(carichi[chiave]) if chiave in carichi else None), None
    return None, float(parametri["capacita"]["mu1_ordini_s"])


def piano_di_run(r: RunDelPiano, parametri: dict) -> "modulo_run.Piano":
    ritmo, mu1 = ritmo_e_mu1(r, parametri)
    return modulo_run.Piano(r.versione, r.carico, r.guasto, r.ripetizione, ritmo, mu1, parametri["run"],
                            float(parametri["tempi"]["soglia_secondo_disponibile_percentuale"]),
                            float(parametri["tempi"]["timeout_client_s"]), worker_della_variante(r.variante),
                            sonde_della_variante(r.variante))


def perche_non_si_lancia(r: RunDelPiano, parametri: dict) -> str | None:
    """None se run.py sa già fare questo run; altrimenti il motivo."""
    worker = worker_della_variante(r.variante)
    if r.variante not in VARIANTI_PREDEFINITE | {SONDE_STANDARD} and worker is None:
        return f"variante «{r.variante}»: run.py non la fa ancora"
    try:
        modulo_run.controlla_piano(piano_di_run(r, parametri))
        if worker is not None:  # i limiti di --worker, come li controlla run.py prima di partire
            modulo_run.modulo_reset.versione_attesa(r.versione.lower(), parametri, worker)
    except (modulo_run.ErroreRun, modulo_run.modulo_reset.ErroreReset) as errore:
        return str(errore)
    return None


def argomenti_di_run(r: RunDelPiano, parametri: dict, ambiente: str) -> list[str]:
    ritmo, mu1 = ritmo_e_mu1(r, parametri)
    argomenti = ["--versione", r.versione, "--carico", r.carico, "--ripetizione", str(r.ripetizione), "--ambiente", ambiente]
    if worker_della_variante(r.variante) is not None:
        argomenti += ["--worker", str(worker_della_variante(r.variante))]
    if r.guasto:
        argomenti += ["--guasto", r.guasto]
    if r.variante == SONDE_STANDARD:
        argomenti += ["--sonde", "standard"]
    if ritmo is not None:
        argomenti += ["--ritmo", f"{ritmo:g}"]
    if mu1 is not None:
        argomenti += ["--mu1", f"{mu1:g}"]
    return argomenti


@dataclass(frozen=True)
class Esito:
    run_id: str | None
    codice: int | None
    stato: str | None
    valido: bool
    criteri_rispettati: bool | None  # `criteri_di_validita.valido`; None se validita.py non l'ha scritto
    motivo: str | None


def esito_da_meta(run_id: str | None, codice: int | None, meta: dict | None) -> Esito:
    if meta is None:
        return Esito(run_id, codice, None, False, None, "meta.json non c'è o non si legge")
    criteri = meta.get("criteri_di_validita")
    rispettati = criteri.get("valido") if isinstance(criteri, dict) else None
    stato = meta.get("stato")
    return Esito(run_id, codice, stato, stato == "completato" and rispettati is True, rispettati, meta.get("motivo"))


def da_ripetere(e: Esito) -> bool:
    """Un run che non vale ma si può rifare così com'è: il run torna in fondo alla coda."""
    if e.valido:
        return False
    if e.stato in ("reset fallito", "guasto fallito"):
        return True
    return e.stato in ("completato", "completato con problemi") and e.criteri_rispettati is False


class Esecutore:
    """Quello che tocca il mondo: l'orologio, `make` e run.py. In produzione `EsecutoreReale`; nelle prove un finto."""

    def orologio(self) -> float: ...
    def accendi(self, versione: str) -> None: ...  # ricrea la versione da zero (make vX); ErroreCampagna se non riesce
    def esegui(self, r: RunDelPiano) -> Esito: ...
    def aggiorna_risultati(self) -> None: ...


class Campagna:
    def __init__(self, percorso: Path, parametri: dict, esecutore: Esecutore):
        self.percorso, self.parametri, self.e = percorso, parametri, esecutore
        self.piano = {r.n: r for r in self.costruisci()}
        self.stato: dict = {}

    # --- quello che cambia su AWS (CampagnaAWS) -------------------------------------------------------------------
    def costruisci(self) -> list[RunDelPiano]:
        return costruisci_piano(self.parametri["matrice"])

    def mescola(self, seme: int) -> list[int]:
        return mescola(list(self.piano.values()), seme)

    def perche_finire(self, inizio: float, durata_s: float) -> str | None:
        """Guardato prima di ogni run della coda: il motivo per cui il blocco finisce qui, o None."""
        if self.e.orologio() - inizio >= durata_s:
            return f"blocco finito: passate {durata_s / 3600:g} ore, {len(self.stato['coda'])} run in coda"
        return None

    def rimetti_in_coda(self) -> None:
        self.stato["coda"].append(self.stato["coda"].pop(0))  # in fondo alla coda (D0025)

    # --- il file della campagna ---------------------------------------------------------------------------------
    def crea(self, seme: int, commit: dict | None = None) -> None:
        if self.percorso.exists():
            raise ErroreCampagna(f"{self.percorso} c'è già: una campagna si crea una volta sola (il seme è quello salvato)")
        self.stato = {"seme": seme, "creata": come_testo(self.e.orologio()), "commit": commit or {},
                      "run_totali": len(self.piano), "piano": [asdict(r) for r in self.piano.values()],
                      "coda": self.mescola(seme), "eseguiti": [], "blocchi": []}
        self.salva()

    def apri(self) -> None:
        self.stato = json.loads(self.percorso.read_text(encoding="utf-8"))
        salvato = [RunDelPiano(**r) for r in self.stato["piano"]]
        if salvato != list(self.piano.values()):
            raise ErroreCampagna(f"la matrice di config/parametri.yaml non è più quella con cui è stata creata {self.percorso}: "
                                 "una campagna cominciata non cambia piano (se serve, se ne crea una nuova con un altro file)")

    def controlla_codice(self, commit: dict) -> None:
        """Si lanciano run solo con la copia di lavoro senza modifiche e, se la campagna c'è già, dallo stesso commit."""
        if commit.get("modificato") is not False:
            raise ErroreCampagna("la copia di lavoro ha modifiche (git status): la campagna lancia run solo da un commit, "
                                 "perché make ricostruisce l'immagine da qui; salva o metti da parte le modifiche e rilancia")
        creata = (self.stato.get("commit") or {}).get("hash")
        if self.stato and creata != commit.get("hash"):
            raise ErroreCampagna(f"la campagna è stata creata dal commit {creata}, ora la copia di lavoro è a "
                                 f"{commit.get('hash')}: torna a quel commit (git switch --detach {creata}) e rilancia")

    def salva(self) -> None:
        self.percorso.parent.mkdir(parents=True, exist_ok=True)
        provvisorio = self.percorso.with_suffix(".json.nuovo")
        provvisorio.write_text(json.dumps(self.stato, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        for tentativo in range(5):  # mai un file a metà, anche se il computer si ferma mentre scrive
            try:
                provvisorio.replace(self.percorso)
                return
            except PermissionError:  # su Windows un antivirus può tenere aperto il file per un attimo
                if tentativo == 4:
                    raise
                time.sleep(0.1)

    # --- lo stato ------------------------------------------------------------------------------------------------
    def fatti(self) -> list[int]:
        """I run della matrice che valgono, nell'ordine in cui sono stati fatti (il run di controllo non c'è)."""
        return [e["n"] for e in self.stato["eseguiti"] if e["valido"] and e["n"]]

    def tentativi(self, n: int) -> int:
        """I tentativi di `n` da ripetere (non validi per i criteri, reset o guasto falliti): le fermate da esaminare,
        come la CPU alta a riposo, non contano, perché il run non è stato fatto o non è stato colpa del run."""
        campi = Esito.__dataclass_fields__
        return sum(1 for e in self.stato["eseguiti"] if e["n"] == n and da_ripetere(Esito(**{k: e.get(k) for k in campi})))

    def annota(self, r: RunDelPiano, esito: Esito, blocco: int, inizio: float) -> None:
        self.stato["eseguiti"].append({"n": r.n, "configurazione": r.configurazione, "ripetizione": r.ripetizione,
                                       "blocco": blocco, "inizio": come_testo(inizio), "fine": come_testo(self.e.orologio()),
                                       **asdict(esito)})
        self.salva()

    # --- un blocco -----------------------------------------------------------------------------------------------
    def blocco(self) -> str:
        """Esegue un blocco e dice perché è finito."""
        c = self.parametri["campagna"]
        inizio = self.e.orologio()
        numero = len(self.stato["blocchi"]) + 1
        self.stato["blocchi"].append({"blocco": numero, "inizio": come_testo(inizio), "fine": None, "motivo": None})
        self.salva()
        try:
            motivo = self.corpo_del_blocco(numero, inizio, float(c["blocco_ore"]) * 3600, int(c["tentativi_massimi"]),
                                           run_di_controllo(c["run_di_controllo"]))
        except ErroreCampagna as errore:
            motivo = f"fermata: {errore}"
        self.stato["blocchi"][-1].update(fine=come_testo(self.e.orologio()), motivo=motivo)
        self.salva()
        self.e.aggiorna_risultati()
        return motivo

    def corpo_del_blocco(self, numero: int, inizio: float, durata_s: float, tentativi_massimi: int,
                         controllo: RunDelPiano) -> str:
        if not self.stato["coda"]:
            return "campagna finita: la coda è vuota"
        # il run di controllo: la stessa configurazione all'inizio di ogni blocco, con la versione ricreata da zero
        accesa = da_accendere(controllo)
        self.e.accendi(accesa)
        partenza = self.e.orologio()
        esito = self.e.esegui(controllo)
        self.annota(controllo, esito, numero, partenza)
        if not esito.valido:
            raise ErroreCampagna(f"il run di controllo {esito.run_id} non vale ({esito.stato}: {esito.motivo}): l'ambiente "
                                 "non è quello degli altri blocchi, va guardato prima di continuare")
        while self.stato["coda"]:
            finito = self.perche_finire(inizio, durata_s)
            if finito is not None:
                return finito
            r = self.piano[self.stato["coda"][0]]
            motivo = perche_non_si_lancia(r, self.parametri)
            if motivo is not None:
                raise ErroreCampagna(f"il prossimo run della coda (n. {r.n}, «{r.configurazione}», ripetizione "
                                     f"{r.ripetizione}) non si può ancora lanciare: {motivo}")
            if da_accendere(r) != accesa:
                accesa = da_accendere(r)
                self.e.accendi(accesa)
            partenza = self.e.orologio()
            esito = self.e.esegui(r)
            self.annota(r, esito, numero, partenza)
            if esito.valido:
                self.stato["coda"].pop(0)
            elif da_ripetere(esito):
                if self.tentativi(r.n) >= tentativi_massimi:
                    raise ErroreCampagna(f"il run n. {r.n} («{r.configurazione}», ripetizione {r.ripetizione}) non vale "
                                         f"da {self.tentativi(r.n)} tentativi, l'ultimo {esito.run_id} ({esito.stato}: "
                                         f"{esito.motivo}): qualcosa non va nell'ambiente")
                self.rimetti_in_coda()
            else:
                raise ErroreCampagna(f"il run {esito.run_id} va esaminato ({esito.stato}, codice {esito.codice}: "
                                     f"{esito.motivo}); resta il primo della coda")
            self.salva()
        return "campagna finita: la coda è vuota"


class CampagnaAWS(Campagna):
    """Una sessione su AWS: i primi `giri` giri ancora in coda, più il run di controllo."""

    STIMA_GIRO_S = 47 * 60  # 39,4 minuti in locale più 1 minuto a run (report/piano-sessioni-aws.md); poi conta il più lungo fatto

    def __init__(self, percorso: Path, parametri: dict, esecutore: Esecutore, giri: int | None = None, ore: float | None = None):
        super().__init__(percorso, parametri, esecutore)
        self.quanti = giri or int(parametri["aws"]["aws_giri_per_sessione"])
        self.ore = ore
        self.giri: list[int] = []  # quelli di questa sessione
        self.cominciati: dict[int, float] = {}  # giro -> quando è cominciato

    def costruisci(self) -> list[RunDelPiano]:
        return costruisci_piano_aws(self.parametri["aws"])

    def mescola(self, seme: int) -> list[int]:
        return mescola_a_giri(list(self.piano.values()), seme)

    def giro(self, n: int) -> int:
        return self.piano[n].ripetizione

    def corpo_del_blocco(self, *argomenti) -> str:
        self.giri = sorted({self.giro(n) for n in self.stato["coda"]})[:self.quanti]
        self.cominciati = {}
        return super().corpo_del_blocco(*argomenti)

    def perche_finire(self, inizio: float, durata_s: float) -> str | None:
        giro, ora, restano = self.giro(self.stato["coda"][0]), self.e.orologio(), len(self.stato["coda"])
        if giro not in self.giri:
            return f"sessione finita: fatti i giri {', '.join(map(str, self.giri))}, {restano} run in coda"
        if giro not in self.cominciati:
            inizi = [*self.cominciati.values(), ora]
            giro_s = max((b - a for a, b in zip(inizi, inizi[1:])), default=self.STIMA_GIRO_S)
            if self.ore is not None and ora - inizio + giro_s > self.ore * 3600:
                return (f"sessione finita: non resta il tempo per il giro {giro} (ne servono circa {giro_s / 60:.0f} minuti), "
                        f"{restano} run in coda")
            self.cominciati[giro] = ora
        return None

    def rimetti_in_coda(self) -> None:
        """In fondo ai giri di questa sessione, prima di quelli della prossima."""
        n = self.stato["coda"].pop(0)
        self.stato["coda"].insert(sum(1 for m in self.stato["coda"] if self.giro(m) in self.giri), n)


class EsecutoreReale(Esecutore):
    def __init__(self, parametri: dict, ambiente: str, piattaforma: str = "locale"):
        self.parametri, self.ambiente, self.piattaforma = parametri, ambiente, piattaforma
        self.deploy = RADICE / "deploy" / ("aws" if piattaforma == "aws" else "k8s")
        self.cartella_dati = RADICE / "data" / ambiente

    def orologio(self) -> float:
        return time.time()

    def accendi(self, versione: str) -> None:
        print(f"campagna: ricreo {versione} (make {versione.lower()})", flush=True)
        r = subprocess.run(["make", "-C", str(self.deploy), versione.lower(), f"PYTHON={sys.executable}"])
        if r.returncode != 0:
            raise ErroreCampagna(f"make {versione.lower()} è uscito con codice {r.returncode}")

    def esegui(self, r: RunDelPiano) -> Esito:
        """Lancia run.py (la sua uscita va sul terminale) e legge il meta.json della cartella nuova che ha creato."""
        piano = piano_di_run(r, self.parametri)
        prima = set(self.cartella_dati.iterdir()) if self.cartella_dati.is_dir() else set()
        print(f"campagna: run n. {r.n} «{r.configurazione}», ripetizione {r.ripetizione}", flush=True)
        codice = subprocess.run([sys.executable, str(RADICE / "harness" / "run" / "run.py"),
                                 *argomenti_di_run(r, self.parametri, self.ambiente),
                                 *(["--piattaforma", "aws"] if self.piattaforma == "aws" else [])]).returncode
        nuove = sorted(c for c in (set(self.cartella_dati.iterdir()) if self.cartella_dati.is_dir() else set()) - prima
                       if c.is_dir() and c.name.endswith(piano.id))
        if not nuove:
            return Esito(None, codice, None, False, None, f"run.py è uscito con codice {codice} senza creare la cartella del run")
        cartella = nuove[-1]
        try:
            meta = json.loads((cartella / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = None
        return esito_da_meta(cartella.name, codice, meta)

    def aggiorna_risultati(self) -> None:
        subprocess.run([sys.executable, str(RADICE / "analysis" / "risultati.py"), str(self.cartella_dati)])


def come_testo(secondi: float) -> str:
    return datetime.fromtimestamp(secondi, timezone.utc).isoformat(timespec="seconds")


def leggi_parametri() -> dict:
    try:
        import yaml
    except ImportError:
        sys.exit("serve PyYAML per leggere config/parametri.yaml: pip install pyyaml")
    with open(PARAMETRI, encoding="utf-8") as f:
        return yaml.safe_load(f)


def stampa_piano(piano: dict[int, RunDelPiano], ordine: list[int], parametri: dict, seme: int, fatti: set[int],
                 totale: str = "run_totali") -> None:
    print(f"seme {seme}; {len(ordine)} run nell'ordine in cui si faranno (n = posizione nella matrice)")
    print(f"{'pos':>4} {'n':>4}  {'configurazione':<24} {'rip':>3}  note")
    per_motivo: dict[str, int] = {}
    for posizione, n in enumerate(ordine, 1):
        r = piano[n]
        motivo = perche_non_si_lancia(r, parametri)
        if motivo:
            per_motivo[motivo] = per_motivo.get(motivo, 0) + 1
        nota = "fatto" if n in fatti else (f"non ancora lanciabile: {motivo}" if motivo else "")
        print(f"{posizione:>4} {n:>4}  {r.configurazione:<24} {r.ripetizione:>3}  {nota}")
    sys.path.insert(0, str(RADICE / "docs" / "scripts"))
    import parametri as script_dei_parametri  # quello dei documenti: run_totali si calcola lì (regola 5 di parametri.yaml)
    atteso = script_dei_parametri.valori()[totale]
    print(f"\ntotale: {len(piano)} run; {totale} di docs/scripts/parametri.py: {atteso}"
          + ("" if atteso == len(piano) else "  ATTENZIONE: non coincidono"))
    for motivo, quanti in sorted(per_motivo.items()):
        print(f"non ancora lanciabili, {quanti} run: {motivo}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--piano", action="store_true", help="stampa l'elenco dei run e il totale, senza lanciare nulla")
    parser.add_argument("--seme", type=int, default=None, help="il seme del mescolamento (solo per una campagna nuova)")
    parser.add_argument("--ambiente", default="campagna", help="cartella di data/ (predefinita: campagna)")
    parser.add_argument("--piattaforma", choices=["locale", "aws"], default="locale",
                        help="aws: i run di report/piano-sessioni-aws.md, dalla macchina di JMeter")
    parser.add_argument("--giri", type=int, default=None, help="solo aws: giri della sessione (predefinito: aws.aws_giri_per_sessione)")
    parser.add_argument("--ore", type=float, default=None, help="solo aws: ore a disposizione per i run della sessione")
    a = parser.parse_args()
    aws = a.piattaforma == "aws"
    if not aws and (a.giri is not None or a.ore is not None):
        parser.error("--giri e --ore valgono solo con --piattaforma aws")
    if aws and a.ambiente == "campagna":
        parser.error("con --piattaforma aws serve --ambiente (aws, aws-prova): data/campagna è la campagna locale")
    parametri = leggi_parametri()
    percorso = RADICE / "data" / a.ambiente / "campagna.json"
    esecutore = EsecutoreReale(parametri, a.ambiente, a.piattaforma)
    campagna = CampagnaAWS(percorso, parametri, esecutore, a.giri, a.ore) if aws else Campagna(percorso, parametri, esecutore)
    totale = "aws_run_totali" if aws else "run_totali"
    try:
        if percorso.exists():
            campagna.apri()
            if a.seme is not None and a.seme != campagna.stato["seme"]:
                raise ErroreCampagna(f"{percorso} ha già il seme {campagna.stato['seme']}: --seme vale solo per una campagna nuova")
        if a.piano:
            if campagna.stato:
                fatti = campagna.fatti()
                stampa_piano(campagna.piano, [*fatti, *campagna.stato["coda"]], parametri, campagna.stato["seme"], set(fatti), totale)
            else:
                seme = a.seme if a.seme is not None else secrets.randbelow(2**32)
                stampa_piano(campagna.piano, campagna.mescola(seme), parametri, seme, set(), totale)
                print(f"\ncampagna non ancora creata ({percorso}): il primo blocco la crea con il seme dato con --seme, o uno nuovo")
            return
        commit = modulo_run.info_commit()
        campagna.controlla_codice(commit)
        if not campagna.stato:
            campagna.crea(a.seme if a.seme is not None else secrets.randbelow(2**32), commit)
            print(f"campagna creata in {percorso}, seme {campagna.stato['seme']}")
    except ErroreCampagna as errore:
        sys.exit(f"errore: {errore}")
    motivo = campagna.blocco()
    print(f"campagna: {motivo}")
    sys.exit(1 if motivo.startswith("fermata") else 0)


if __name__ == "__main__":
    main()
