"""Esportazione di fine run (issue #123): salva nella cartella del run i file di data/README.md che stanno nel cluster.

    python harness/esporta/esporta.py data/locale/<run-id>
    python harness/esporta/esporta.py data/locale/<run-id> --da 2026-11-27T09:00:00+00:00 --a 2026-11-27T09:12:00+00:00

Nell'ordine, che conta:

  0. In V3 e V5, **si aspetta che la coda `ordini` sia vuota** (tempo massimo `run.attesa_coda_vuota_s`): un ordine
     accettato e ancora in coda non è né in `db.csv` né in `falliti.csv`, e `categorie.py` lo direbbe «perso»
     mentre è solo in attesa (succede, per esempio, con W3 su V3, che accumula coda per costruzione). Quanti
     erano in coda all'inizio e alla fine dell'attesa si scrive in `esportazione.json` (`coda_ordini`); se alla
     fine non sono 0 c'è un problema e l'esportazione esce con codice 1.
  1. `db.csv`, `falliti.csv` e `duplicati.csv`, **prima della rielaborazione dei falliti**: se si esporta dopo,
     gli ordini della coda dei falliti sono già nel database e risultano «completato in tempo», senza anomalie
     e con un run che sembra buono (avvertenza di data/README.md). `falliti.csv` si legge senza consumare la
     coda; vale per V3 (e V5), in V1 e V2 ha solo l'intestazione.
  2. La rielaborazione degli ordini nella coda dei falliti (D0002: «a fine esperimento vengono rielaborati e
     contati a parte»): tornano nella coda `ordini`, i worker li riprovano, e quanti ne sono stati salvati si
     scrive in `esportazione.json`. Si salta con --senza-rielaborazione.
  3. `events.csv`: gli eventi di Kubernetes del run. Kubernetes li tiene per poco tempo, quindi si salvano
     subito, non a fine campagna.
  4. `prometheus.csv`: le serie del run lette dall'API di Prometheus (#114, D0019), una riga per misura.
  5. `analysis/categorie.py` e il suo controllo di coerenza: se esce con codice 1 il run va esaminato.

L'intervallo del run (per eventi e serie) è quello di `client.csv`, con 5 minuti prima (il reset e i pod
ricreati) e 1 minuto dopo; si cambia con --da e --a. Si scrive anche `esportazione.json`, con i secondi di ogni
passo: il tempo dell'esportazione entra nella durata di ogni run.

**Esportare di nuovo lo stesso run.** Si può (per esempio perché Prometheus non rispondeva), ma i passi 0-2 non si
ripetono se la rielaborazione è già iniziata: i falliti sono nel database, e riscrivere `db.csv` e `falliti.csv`
farebbe sembrare buono un run sbagliato. Restano quelli della prima volta (e i loro problemi); si ripetono solo
eventi, Prometheus e `categorie.py`. Un run da rifare dall'inizio è un run nuovo. Se `esportazione.json` esiste
ma non si legge, non si fa nulla: non si sa se i falliti sono già stati rielaborati.

Ogni comando `kubectl` ha un tempo massimo (`run.tempo_massimo_kubectl_s`): un pod bloccato o un proxy che non
risponde non tengono ferma l'esportazione, e con lei il run, per sempre.

Il database si legge direttamente, non da Toxiproxy: il guasto F5 non rallenta l'esportazione. In V4 (database
replicato) si legge dal primario di CloudNativePG di quel momento, anche dopo un failover (provato su V4a e V4s
cancellando il primario con il carico acceso). Tutti i comandi usano il contesto `kind-kintsugi`.
Esce con codice 1 se un passo non riesce o categorie.py trova un'anomalia.
"""

import argparse
import csv
import io
import json
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

RADICE = Path(__file__).resolve().parents[2]
CATEGORIE = RADICE / "analysis" / "categorie.py"
PARAMETRI = RADICE / "config" / "parametri.yaml"

COLONNE_DB = ["id", "ts_ricezione", "ts_scrittura"]
COLONNE_FALLITI = ["id", "ts_ricezione"]
COLONNE_DUPLICATI = ["id"]
COLONNE_EVENTI = ["ts", "tipo", "motivo", "oggetto", "messaggio", "volte", "ts_primo"]
COLONNE_PROMETHEUS = ["ts", "metrica", "etichette", "valore"]
JOB_PROMETHEUS = ("rabbitmq", "cadvisor", "kube-state-metrics")
PROXY_PROMETHEUS = "/api/v1/namespaces/osservabilita/services/prometheus:web/proxy"
MARGINE_PRIMA_S, MARGINE_DOPO_S = 300, 60
ATTESA_RIELABORAZIONE_S = 90
# I passi che una seconda esportazione non ripete se la rielaborazione dei falliti è già iniziata, e i loro risultati.
PASSI_DA_NON_RIFARE = ("coda", "db", "falliti", "rielaborazione")
RISULTATI_DA_TENERE = ("coda_ordini", "db", "duplicati", "falliti", "falliti_illeggibili", "rielaborati",
                       "rielaborazione_iniziata")


class ErroreEsportazione(RuntimeError):
    """Un passo dell'esportazione non è riuscito."""


# Gira dentro un pod con l'immagine dell'app (che ha aio_pika e BROKER_URL), passato da standard input.
# «leggi»: legge tutti i messaggi della coda dei falliti senza consumarli (a fine script tornano in coda);
# «sposta»: li rimette nella coda `ordini`. Stampa i corpi dei messaggi in una riga JSON.
SCRIPT_CODA = '''
import asyncio, json, os, sys
import aio_pika

async def main(modo):
    connessione = await aio_pika.connect_robust(os.environ["BROKER_URL"])
    async with connessione:
        canale = await connessione.channel()
        falliti = await canale.declare_queue("ordini.falliti", durable=True, passive=True)
        letti = []
        while True:
            messaggio = await falliti.get(fail=False, no_ack=False)
            if messaggio is None:
                break
            letti.append(messaggio)
        for messaggio in letti:
            if modo == "sposta":
                await canale.default_exchange.publish(
                    aio_pika.Message(body=messaggio.body, content_type="application/json",
                                     delivery_mode=aio_pika.DeliveryMode.PERSISTENT),
                    routing_key="ordini")
                await messaggio.ack()
            else:
                await messaggio.nack(requeue=True)
        print(json.dumps([m.body.decode("utf-8", "replace") for m in letti]))

asyncio.run(main(sys.argv[1]))
'''


def istante(testo: str) -> datetime:
    quando = datetime.fromisoformat(testo.strip().replace("Z", "+00:00"))
    return quando if quando.tzinfo else quando.replace(tzinfo=timezone.utc)


def come_testo(quando: datetime) -> str:
    return quando.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def scrivi_csv(percorso: Path, colonne: list[str], righe) -> int:
    """Scrive intestazione e righe; restituisce quante righe."""
    righe = list(righe)
    with open(percorso, "w", newline="", encoding="utf-8") as f:
        scrittore = csv.writer(f)
        scrittore.writerow(colonne)
        scrittore.writerows(righe)
    return len(righe)


def csv_di_psql(uscita: str, colonne: list[str]) -> list[list[str]]:
    """Le righe dell'uscita di `psql --csv` (la prima è l'intestazione, che deve essere quella attesa)."""
    righe = list(csv.reader(io.StringIO(uscita)))
    if not righe or righe[0] != colonne:
        raise ErroreEsportazione(f"psql ha dato un'intestazione inattesa: {righe[:1]} invece di {colonne}")
    return righe[1:]


def messaggi_falliti(corpi: list[str]) -> tuple[list[list[str]], int]:
    """Da corpi dei messaggi della coda dei falliti a righe (id, ts_ricezione); gli illeggibili si contano a parte."""
    righe, illeggibili = [], 0
    for corpo in corpi:
        try:
            dati = json.loads(corpo)
            righe.append([str(dati["id"]).strip().lower(), str(dati["ts_ricezione"])])
        except (ValueError, KeyError, TypeError):
            illeggibili += 1
    return righe, illeggibili


def righe_eventi(eventi: dict, pods: dict, da: datetime, a: datetime) -> list[list[str]]:
    """Gli eventi di Kubernetes e i passaggi a «pronto» dei pod nell'intervallo, in ordine di tempo.

    Gli eventi dicono creato, avviato e terminato (`Created`, `Started`, `Killing`…); «pronto» non è un evento ma
    una condizione del pod, e si aggiunge da lì per i pod che esistono ancora. Un evento ripetuto ha `ts` (l'ultima
    volta) e `ts_primo` (la prima): si tiene se l'intervallo tra le due tocca quello del run.
    """
    righe = []  # (ultimo istante, primo istante, colonne)
    for e in eventi.get("items", []):
        ultimo = istante(e.get("lastTimestamp") or e.get("eventTime") or e["metadata"]["creationTimestamp"])
        primo = istante(e["firstTimestamp"]) if e.get("firstTimestamp") else ultimo
        oggetto = e.get("involvedObject", {})
        righe.append((ultimo, min(primo, ultimo), [e.get("type", ""), e.get("reason", ""),
                                                   f"{oggetto.get('kind', '')}/{oggetto.get('name', '')}",
                                                   " ".join(str(e.get("message", "")).split()), str(e.get("count", 1))]))
    for pod in pods.get("items", []):
        for condizione in pod.get("status", {}).get("conditions", []):
            if condizione["type"] == "Ready" and condizione.get("lastTransitionTime"):
                pronto = condizione["status"] == "True"
                quando = istante(condizione["lastTransitionTime"])
                righe.append((quando, quando, ["Normal", "Ready" if pronto else "NotReady",
                                               f"Pod/{pod['metadata']['name']}", "", "1"]))
    # Un evento ripetuto (`count` > 1) va tenuto se [primo, ultimo] tocca il run, non solo se l'ultima volta ci cade.
    return [[come_testo(ultimo), *resto, come_testo(primo)]
            for ultimo, primo, resto in sorted(righe, key=lambda r: r[0]) if primo <= a and ultimo >= da]


def righe_prometheus(risposta: dict) -> list[list[str]]:
    """Da una risposta di `query_range` a righe (ts, metrica, etichette, valore), una per misura."""
    if risposta.get("status") != "success":
        raise ErroreEsportazione(f"Prometheus ha risposto: {risposta.get('error', risposta.get('status'))}")
    righe = []
    for serie in risposta["data"]["result"]:
        etichette = dict(serie["metric"])
        nome = etichette.pop("__name__", "")
        testo = ";".join(f"{k}={v}" for k, v in sorted(etichette.items()))
        for quando, valore in serie["values"]:
            righe.append([come_testo(datetime.fromtimestamp(float(quando), timezone.utc)), nome, testo, valore])
    return righe


def indirizzo_query(job: str, da: datetime, a: datetime, passo_s: float) -> str:
    parametri = urllib.parse.urlencode({"query": f'{{job="{job}"}}', "start": f"{da.timestamp():.3f}",
                                        "end": f"{a.timestamp():.3f}", "step": f"{passo_s:g}"})
    return f"{PROXY_PROMETHEUS}/api/v1/query_range?{parametri}"


COMANDO_CODE = ["exec", "deploy/coda", "--", "rabbitmqctl", "list_queues", "name", "messages_ready", "messages_unacknowledged"]


def elenco_code(uscita: str) -> dict[str, tuple[int, int]]:
    """Di ogni coda (in attesa, in lavorazione), dall'uscita di `rabbitmqctl list_queues name messages_ready messages_unacknowledged`.

    «In attesa» sono i messaggi pronti, che nessun worker ha ancora preso; «in lavorazione» quelli presi e non ancora
    confermati. Finché c'è carico ce ne sono sempre alcuni in lavorazione; a carico fermo, in attesa + in lavorazione
    è 0 solo quando tutto è stato lavorato.
    """
    code = {}
    for riga in uscita.splitlines():
        campi = riga.split()
        if len(campi) == 3 and campi[1].isdigit() and campi[2].isdigit():
            code[campi[0]] = (int(campi[1]), int(campi[2]))
    return code


def intervallo_del_run(cartella: Path) -> tuple[datetime, datetime]:
    """Dal primo all'ultimo `ts_invio` di client.csv, con i margini."""
    percorso = cartella / "client.csv"
    if not percorso.is_file():
        raise ErroreEsportazione(f"manca {percorso}: l'intervallo del run si ricava da lì (oppure --da e --a)")
    with open(percorso, newline="", encoding="utf-8") as f:
        istanti = [istante(r["ts_invio"]) for r in csv.DictReader(f)]
    if not istanti:
        raise ErroreEsportazione(f"{percorso} non ha nessuna richiesta")
    return min(istanti) - timedelta(seconds=MARGINE_PRIMA_S), max(istanti) + timedelta(seconds=MARGINE_DOPO_S)


class Esporta:
    """Un'esportazione. `kubectl(argomenti, input=None)` dà l'uscita del comando; `categorie(cartella)` dà (codice, testo)."""

    def __init__(self, kubectl, cartella: Path, da: datetime, a: datetime, *, passo_s: float, attesa_coda_s: float,
                 rielabora: bool = True, categorie=None):
        """`passo_s` e `attesa_coda_s` non hanno un predefinito: i valori stanno in config/parametri.yaml (vedi `main`)."""
        self.k = kubectl
        self.cartella = cartella
        self.da, self.a, self.passo_s = da, a, passo_s
        self.rielabora = rielabora
        self.attesa_coda_s = attesa_coda_s
        self.categorie = categorie or esegui_categorie
        self.tempi: dict[str, float] = {}
        self.esito: dict = {}

    # --- il cluster ---

    def ha(self, risorsa: str) -> bool:
        return bool(self.k(["get", risorsa, "-o", "name", "--ignore-not-found"]).strip())

    def comando_psql(self) -> list[str]:
        """Dove e come leggere il database: il primario di CloudNativePG (V4) o il Deployment `db` (V1-V3)."""
        primario = self.k(["get", "pods", "-l", "cnpg.io/instanceRole=primary", "-o", "name"]).split()
        if primario:
            return ["exec", primario[0], "-c", "postgres", "--", "env", "PGTZ=UTC", "psql", "-d", "kintsugi"]
        return ["exec", "deploy/db", "--", "env", "PGTZ=UTC", "psql", "-U", "kintsugi", "-d", "kintsugi"]

    def query(self, sql: str, colonne: list[str]) -> list[list[str]]:
        return csv_di_psql(self.k([*self.comando_psql(), "--csv", "-c", sql]), colonne)

    def coda(self, modo: str) -> list[str]:
        uscita = self.k(["exec", "-i", "deploy/worker", "--", "python", "-", modo], input=SCRIPT_CODA)
        try:
            return json.loads(uscita.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise ErroreEsportazione(f"la coda dei falliti non si legge: {uscita[-200:]!r}") from None

    def messaggi_in_coda(self) -> dict[str, int]:
        """Gli ordini di ogni coda, in attesa e in lavorazione."""
        return {nome: attesa + lavorazione for nome, (attesa, lavorazione) in elenco_code(self.k(COMANDO_CODE)).items()}

    def ordini_in_coda(self) -> int:
        """Gli ordini nella coda `ordini` (pronti e in lavorazione). Se la coda non compare nell'elenco è un errore,
        non una coda vuota: un elenco illeggibile non deve far passare un run con ordini ancora in coda."""
        code = self.messaggi_in_coda()
        if "ordini" not in code:
            raise ErroreEsportazione(f"rabbitmqctl non ha elencato la coda `ordini` (code viste: {sorted(code)})")
        return code["ordini"]

    def salva(self) -> None:
        """Scrive esportazione.json per intero e in un colpo solo (un file a metà farebbe perdere cosa è già successo)."""
        percorso = self.cartella / "esportazione.json"
        provvisorio = percorso.with_name("esportazione.json.tmp")
        provvisorio.write_text(json.dumps(self.esito, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        provvisorio.replace(percorso)

    def esportazione_precedente(self) -> dict | None:
        percorso = self.cartella / "esportazione.json"
        if not percorso.is_file():
            return None
        try:
            return json.loads(percorso.read_text(encoding="utf-8"))
        except ValueError as errore:
            raise ErroreEsportazione(f"{percorso} esiste ma non si legge ({errore}): non si sa se i falliti sono già stati "
                                     "rielaborati, e riesportare potrebbe far sembrare buono un run sbagliato. "
                                     "Controllalo a mano.") from None

    # --- i passi ---

    def passo(self, nome: str, funzione) -> None:
        inizio = time.monotonic()
        try:
            funzione()
        finally:
            self.tempi[nome] = round(time.monotonic() - inizio, 2)

    def coda_vuota(self) -> None:
        """V3 e V5: aspetta che gli ordini accettati siano stati lavorati (salvati o finiti nei falliti) prima di leggere."""
        if not self.ha("deployment/coda"):  # V1, V2, V4: nessuna coda
            return
        inizio = time.monotonic()
        all_inizio = rimasti = self.ordini_in_coda()
        while rimasti > 0 and time.monotonic() - inizio < self.attesa_coda_s:
            time.sleep(1)
            rimasti = self.ordini_in_coda()
        self.esito["coda_ordini"] = {"in_coda_all_inizio": all_inizio, "in_coda_alla_fine": rimasti,
                                     "attesa_s": round(time.monotonic() - inizio, 2)}
        if rimasti > 0:
            raise ErroreEsportazione(f"{rimasti} ordini sono ancora nella coda `ordini` dopo {self.attesa_coda_s:g} s: "
                                     "db.csv non li ha e categorie.py li direbbe «persi»")

    def database(self) -> None:
        sql = "select id, ts_ricezione, ts_scrittura from ordini order by ts_ricezione, id"
        self.esito["db"] = scrivi_csv(self.cartella / "db.csv", COLONNE_DB, self.query(sql, COLONNE_DB))
        self.esito["duplicati"] = scrivi_csv(self.cartella / "duplicati.csv", COLONNE_DUPLICATI,
                                             self.query("select id from duplicati order by n", COLONNE_DUPLICATI))

    def falliti(self) -> None:
        if self.ha("deployment/coda"):
            righe, illeggibili = messaggi_falliti(self.coda("leggi"))
            self.esito["falliti_illeggibili"] = illeggibili
        else:  # V1, V2, V4: nessuna coda
            righe = []
        self.esito["falliti"] = scrivi_csv(self.cartella / "falliti.csv", COLONNE_FALLITI, righe)

    def rielaborazione(self) -> None:
        """I falliti tornano in `ordini`; si aspetta che i worker li riprovino e si conta quanti si sono salvati."""
        if not self.ha("deployment/coda") or self.esito["falliti"] + self.esito.get("falliti_illeggibili", 0) == 0:
            self.esito["rielaborati"] = {"spostati": 0, "salvati": 0, "ancora_in_coda": 0}
            return
        rimasti = self.ordini_in_coda()
        if rimasti > 0:  # i salvati sono una differenza di righe: con ordini del run in coda si conterebbero anche loro
            raise ErroreEsportazione(f"{rimasti} ordini sono ancora nella coda `ordini`: i falliti rielaborati non si "
                                     "distinguerebbero dagli altri, non si rielabora")
        prima = int(self.query("select count(*) as n from ordini", ["n"])[0][0])
        self.esito["rielaborazione_iniziata"] = True  # da qui in poi i falliti possono essere nel database
        self.salva()
        spostati = len(self.coda("sposta"))
        scadenza = time.monotonic() + ATTESA_RIELABORAZIONE_S
        while time.monotonic() < scadenza:
            if self.ordini_in_coda() == 0:
                break
            time.sleep(1)
        dopo = int(self.query("select count(*) as n from ordini", ["n"])[0][0])
        self.esito["rielaborati"] = {"spostati": spostati, "salvati": dopo - prima,
                                     "ancora_in_coda": self.ordini_in_coda()}

    def eventi(self) -> None:
        eventi = json.loads(self.k(["get", "events", "-o", "json"]))
        pods = json.loads(self.k(["get", "pods", "-o", "json"]))
        self.esito["eventi"] = scrivi_csv(self.cartella / "events.csv", COLONNE_EVENTI,
                                          righe_eventi(eventi, pods, self.da, self.a))

    def prometheus(self) -> None:
        righe = []
        for job in JOB_PROMETHEUS:
            risposta = json.loads(self.k(["get", "--raw", indirizzo_query(job, self.da, self.a, self.passo_s)]))
            righe += righe_prometheus(risposta)
        righe.sort(key=lambda r: (r[0], r[1], r[2]))
        self.esito["prometheus"] = scrivi_csv(self.cartella / "prometheus.csv", COLONNE_PROMETHEUS, righe)

    def coerenza(self) -> None:
        codice, testo = self.categorie(self.cartella)
        self.esito["categorie"] = {"codice": codice}
        print(testo.rstrip())
        if codice != 0:
            raise ErroreEsportazione("categorie.py ha trovato delle anomalie: il run va esaminato")

    def esegui(self) -> dict:
        """Tutti i passi nell'ordine. Un passo che fallisce non ferma gli altri, ma l'esito dice quali non sono riusciti."""
        inizio = time.monotonic()
        precedente = self.esportazione_precedente()
        problemi: list[str] = []
        self.esito["esportazioni"] = precedente.get("esportazioni", 1) + 1 if precedente else 1
        passi = [("coda", self.coda_vuota), ("db", self.database), ("falliti", self.falliti)]
        if self.rielabora:
            passi.append(("rielaborazione", self.rielaborazione))
        passi += [("eventi", self.eventi), ("prometheus", self.prometheus), ("categorie", self.coerenza)]
        if precedente and precedente.get("rielaborazione_iniziata"):
            # I falliti sono già nel database: db.csv e falliti.csv della prima volta sono gli unici giusti.
            print("db.csv e falliti.csv non si riscrivono: la rielaborazione dei falliti è già avvenuta nella prima "
                  "esportazione (si ripetono solo eventi, Prometheus e categorie.py)")
            self.esito.update({k: precedente[k] for k in RISULTATI_DA_TENERE if k in precedente})
            self.tempi.update({k: v for k, v in precedente.get("secondi_per_passo", {}).items() if k in PASSI_DA_NON_RIFARE})
            problemi = [p for p in precedente.get("problemi", []) if p.split(":")[0] in PASSI_DA_NON_RIFARE]
            if "rielaborati" not in precedente:
                problemi.append("rielaborazione: la prima esportazione si è fermata durante la rielaborazione, "
                                "non si sa quanti falliti si siano salvati")
            passi = [(nome, funzione) for nome, funzione in passi if nome not in PASSI_DA_NON_RIFARE]
        non_si_puo_rielaborare = False
        for nome, funzione in passi:
            if nome == "rielaborazione" and non_si_puo_rielaborare:
                continue  # senza db.csv e falliti.csv, o con ordini del run in coda, la rielaborazione sporcherebbe il run
            try:
                self.passo(nome, funzione)
            except Exception as errore:  # il confine dell'esportazione: qualunque errore finisce nei problemi, non ferma il resto
                problemi.append(f"{nome}: {descrizione_errore(errore)}")
                non_si_puo_rielaborare = non_si_puo_rielaborare or nome in ("coda", "db", "falliti")
        self.esito.update({"durata_s": round(time.monotonic() - inizio, 2), "secondi_per_passo": self.tempi,
                           "da": come_testo(self.da), "a": come_testo(self.a), "problemi": problemi})
        self.salva()
        return self.esito


def descrizione_errore(errore: Exception) -> str:
    """Il testo di un problema: quelli nostri parlano da soli, gli altri dicono anche di che tipo di errore si tratta."""
    if isinstance(errore, ErroreEsportazione):
        return str(errore)
    dettaglio = getattr(errore, "stderr", None) or str(errore)
    return f"{type(errore).__name__}: {dettaglio}".strip()


def esegui_categorie(cartella: Path) -> tuple[int, str]:
    r = subprocess.run([sys.executable, str(CATEGORIE), str(cartella)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def crea_kubectl(contesto: str, tempo_massimo_s: float):
    """`kubectl(argomenti, input=None)` per `Esporta`: ogni comando ha un tempo massimo, oltre il quale
    `subprocess.TimeoutExpired` ferma quel passo (e solo quello)."""
    def kubectl(parametri: list[str], input: str | None = None) -> str:
        return subprocess.run(["kubectl", "--context", contesto, *parametri], check=True,
                              capture_output=True, text=True, input=input, timeout=tempo_massimo_s).stdout
    return kubectl


def parametro(sezione: str, chiave: str, passato: float | None, opzione: str) -> float:
    """Un numero di config/parametri.yaml, o quello passato da riga di comando. Niente valori di riserva nel codice:
    senza PyYAML, o con la chiave che manca, si esce con un messaggio (se parametri.yaml cambia, un valore scritto
    qui resterebbe quello vecchio senza che nessuno se ne accorga)."""
    if passato is not None:
        return float(passato)
    try:
        import yaml
    except ImportError:
        sys.exit(f"serve PyYAML per leggere {sezione}.{chiave} da config/parametri.yaml: "
                 f"pip install pyyaml, oppure passa {opzione}")
    with open(PARAMETRI, encoding="utf-8") as f:
        valori = yaml.safe_load(f)
    try:
        return float(valori[sezione][chiave])
    except (KeyError, TypeError):
        sys.exit(f"manca {sezione}.{chiave} in config/parametri.yaml: lo script ne ha bisogno (oppure passa {opzione})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("cartella", type=Path, help="cartella del run (data/<ambiente>/<run-id>)")
    parser.add_argument("--da", default=None, help="inizio dell'intervallo (ISO 8601): predefinito, 5 minuti prima del primo invio")
    parser.add_argument("--a", default=None, help="fine dell'intervallo: predefinito, 1 minuto dopo l'ultimo invio")
    parser.add_argument("--senza-rielaborazione", action="store_true", help="non rimette i falliti nella coda")
    parser.add_argument("--contesto", default="kind-kintsugi")
    parser.add_argument("--attesa-coda-s", type=float, default=None,
                        help="tempo massimo di attesa della coda `ordini` vuota (predefinito: run.attesa_coda_vuota_s)")
    parser.add_argument("--passo-s", type=float, default=None,
                        help="passo delle serie di Prometheus (predefinito: osservabilita.intervallo_raccolta_s)")
    parser.add_argument("--tempo-massimo-kubectl-s", type=float, default=None,
                        help="tempo massimo di ogni comando kubectl (predefinito: run.tempo_massimo_kubectl_s)")
    argomenti = parser.parse_args()
    attesa_coda_s = parametro("run", "attesa_coda_vuota_s", argomenti.attesa_coda_s, "--attesa-coda-s")
    passo_s = parametro("osservabilita", "intervallo_raccolta_s", argomenti.passo_s, "--passo-s")
    tempo_massimo_s = parametro("run", "tempo_massimo_kubectl_s", argomenti.tempo_massimo_kubectl_s, "--tempo-massimo-kubectl-s")

    try:
        da = istante(argomenti.da) if argomenti.da else None
        a = istante(argomenti.a) if argomenti.a else None
        if da is None or a is None:
            predefinito = intervallo_del_run(argomenti.cartella)
            da, a = da or predefinito[0], a or predefinito[1]
    except (ErroreEsportazione, ValueError) as errore:
        sys.exit(f"errore: {errore}")
    try:
        esito = Esporta(crea_kubectl(argomenti.contesto, tempo_massimo_s), argomenti.cartella, da, a, passo_s=passo_s, attesa_coda_s=attesa_coda_s,
                        rielabora=not argomenti.senza_rielaborazione).esegui()
    except ErroreEsportazione as errore:
        sys.exit(f"errore: {errore}")
    righe = ", ".join(f"{k} {esito[k]}" for k in ("db", "falliti", "duplicati", "eventi", "prometheus") if k in esito)
    print(f"esportato in {esito['durata_s']:g} s: {righe}")
    if esito["problemi"]:
        for problema in esito["problemi"]:
            print(f"FALLITO  {problema}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
