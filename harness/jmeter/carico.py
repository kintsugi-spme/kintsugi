"""Il carico della campagna con JMeter (issue #116, #117): lancia carico.jmx e scrive client.csv.

    python harness/jmeter/carico.py --ritmo 50 --durata 180 --uscita data/locale/<run-id>/client.csv
    python harness/jmeter/carico.py --profilo w2 --mu1 17.7 --uscita data/locale/<run-id>/client.csv
    python harness/jmeter/carico.py --profilo gradini --gradini 20,40,60 --uscita data/locale/<run-id>/client.csv

Tre profili:

    costante   W1 e W3: `--ritmo` ordini al secondo per `--durata` secondi
    w2         base, picco e di nuovo base, rispetto alla capacità di un worker `--mu1` (capitolo «Protocollo di
               misura»): base al carichi.w2_base_percentuale_mu1 % di mu1, picco al carichi.w2_picco_percentuale_mu1 %
               per carichi.w2_durata_picco_s secondi dal minuto carichi.w2_inizio_picco_minuto. Durata predefinita: fino
               alla fine della finestra del costo (carichi.w2_finestra_costo_min dopo l'inizio del picco)
    gradini    un gradino per ogni ritmo di `--gradini`, ognuno di capacita.durata_gradino_s secondi: la scalata con cui
               si misura la capacità di una versione (#127, harness/capacita/scalata.py)

Il profilo diventa il programma degli arrivi dell'Open Model Thread Group (modello aperto, arrivi regolari) e si
scrive anche in `carico.json`, nella cartella del run: `analysis/ritmo.py` lo legge da lì per sapere quale ritmo
aspettarsi in ogni finestra. Così il profilo è scritto una volta sola, da chi lo genera.

I risultati di JMeter (`jmeter.jtl`) diventano `client.csv` con le colonne di `data/README.md`: le stesse di
harness/client/cliente.py, così `analysis/ritmo.py`, `fermo.py` e `categorie.py` restano uguali. Accanto restano
`jmeter.jtl` e `jmeter.log`. Serve JMeter 5.5 o più (l'Open Model Thread Group). Timeout e percentuali vengono
da config/parametri.yaml (tempi.timeout_client_s, D0008; carichi.w2_*), letto con PyYAML.
"""

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

QUI = Path(__file__).resolve().parent
PIANO = QUI / "carico.jmx"
PARAMETRI = QUI.parents[1] / "config" / "parametri.yaml"
COLONNE = ["ts_invio", "id", "esito", "tempo_risposta_s"]
HEAP_PREDEFINITO = "512m"
# JMeter usa un thread per ogni richiesta che aspetta ancora la risposta (Open Model Thread Group). macOS lascia a un
# processo al massimo 4096 thread (`sysctl kern.num_taskthreads`; anche un programma Python qualsiasi si ferma a 4095),
# compresa la trentina di JMeter stesso: arrivato lì, JMeter non riesce più a crearne, smette di inviare senza scrivere
# un errore e resta acceso a non fare niente. Provato su V2 satura (#127, 30/11/2026), gradino a 2500 ordini/s:
#   timeout 2 s    → 4094 thread dopo 6 s, invii fermi dopo 4 s, processo acceso e inattivo
#   timeout 0,5 s  → al massimo 3601 thread, tutte le 125 000 richieste inviate in 50 s, JMeter esce da solo
# Le richieste in attesa si stimano con ritmo × timeout (1250 nel secondo caso), ma il picco dei thread è stato 2,9 volte
# più alto. Non so perché: la durata media di una richiesta era 0,36 s, sotto il timeout, e i thread sono arrivati a
# raffiche (da qualche centinaio a quasi 2800 nel giro di pochi secondi); nella stessa prova il Mac ha anche finito le
# porte per le connessioni (49 000 richieste su 125 000 non sono partite: «Can't assign requested address»).
# Il limite 1200 è un margine su quel fattore: 1200 × 2,9 = 3480 thread, sotto 4096.
LIMITE_RICHIESTE_APERTE = 1200


@dataclass(frozen=True)
class Tratto:
    """Un tratto del profilo: da `inizio_s` a `fine_s` (secondi dall'inizio del carico) a `ritmo` ordini/s."""
    inizio_s: float
    fine_s: float
    ritmo: float


def profilo_costante(ritmo: float, durata_s: float) -> list[Tratto]:
    if ritmo <= 0 or durata_s <= 0:
        raise ValueError("ritmo e durata devono essere positivi")
    return [Tratto(0, durata_s, ritmo)]


def profilo_gradini(ritmi: list[float], durata_gradino_s: float) -> list[Tratto]:
    """Un gradino per ritmo, uno dopo l'altro, tutti della stessa durata: la scalata che misura la capacità (#127)."""
    if not ritmi or durata_gradino_s <= 0 or any(r <= 0 for r in ritmi):
        raise ValueError("servono ritmi positivi e una durata del gradino positiva")
    return [Tratto(i * durata_gradino_s, (i + 1) * durata_gradino_s, r) for i, r in enumerate(ritmi)]


def leggi_gradini(testo: str) -> list[float]:
    """«20,40,60» diventa [20.0, 40.0, 60.0]."""
    try:
        return [float(x) for x in testo.split(",")]
    except ValueError as errore:
        raise ValueError(f"--gradini vuole numeri separati da virgole (per esempio 20,40,60): {testo!r}") from errore


def profilo_w2(mu1: float, carichi: dict, durata_s: float | None = None) -> list[Tratto]:
    """Base, picco, base (W2), con le percentuali e i tempi di `carichi` (la sezione di parametri.yaml)."""
    if mu1 <= 0:
        raise ValueError("mu1 deve essere positiva")
    base = mu1 * carichi["w2_base_percentuale_mu1"] / 100
    picco = mu1 * carichi["w2_picco_percentuale_mu1"] / 100
    inizio_picco = carichi["w2_inizio_picco_minuto"] * 60
    fine_picco = inizio_picco + carichi["w2_durata_picco_s"]
    if durata_s is None:
        durata_s = inizio_picco + carichi["w2_finestra_costo_min"] * 60
    if durata_s <= fine_picco:
        raise ValueError(f"con W2 la durata deve superare la fine del picco ({fine_picco:g} s)")
    return [Tratto(0, inizio_picco, base), Tratto(inizio_picco, fine_picco, picco), Tratto(fine_picco, durata_s, base)]


def programma(tratti: list[Tratto], coda_s: float) -> str:
    """Il programma degli arrivi per l'Open Model Thread Group.

    Ogni tratto si apre e si chiude con lo stesso `rate(...)`: due `rate` di fila fanno un gradino. Con un `rate`
    solo tra due tratti JMeter passerebbe da un ritmo all'altro in modo graduale lungo tutto il tratto (provato:
    da 10 a 100 ordini/s salirebbe di circa 9 al secondo invece di saltare). Alla fine, una pausa senza arrivi
    lascia finire le richieste in volo: senza, JMeter le interromperebbe e le ultime non avrebbero un esito.
    """
    parti = []
    for t in tratti:
        r = f"rate({t.ritmo:g}/sec)"
        parti += [r, f"even_arrivals({t.fine_s - t.inizio_s:g} sec)", r]
    return " ".join(parti + [f"pause({coda_s:g} sec)"])


def proprieta(url: str, tratti: list[Tratto], timeout_s: float) -> dict[str, str]:
    """Le proprietà che carico.jmx legge (-Jnome=valore) e quelle che dicono a JMeter come salvare i risultati."""
    if timeout_s <= 0:
        raise ValueError("il timeout deve essere positivo")
    aperte = max(t.ritmo for t in tratti) * timeout_s
    if aperte > LIMITE_RICHIESTE_APERTE:
        raise ValueError(
            f"con un ritmo massimo di {max(t.ritmo for t in tratti):g} ordini/s e un timeout di {timeout_s:g} s possono "
            f"esserci fino a {aperte:g} richieste in volo insieme (stima), più di {LIMITE_RICHIESTE_APERTE}: JMeter usa un "
            "thread per richiesta e macOS ne lascia 4096 a un processo, poi JMeter smette di inviare in silenzio")
    parti = urlsplit(url)
    if parti.scheme != "http" or not parti.hostname:
        raise ValueError(f"indirizzo non valido: {url} (serve http://host:porta/percorso)")
    return {
        "host": parti.hostname,
        "porta": str(parti.port or 80),
        "percorso": parti.path or "/",
        "programma": programma(tratti, timeout_s + 1),
        "timeout_ms": str(round(timeout_s * 1000)),
        # Il codice dell'ordine (variabile `id`) finisce in una colonna dei risultati.
        "sample_variables": "id",
        "jmeter.save.saveservice.output_format": "csv",
        "jmeter.save.saveservice.print_field_names": "true",
        # Ogni riga si scrive subito: harness/run/run.py legge il file mentre JMeter gira, per riconoscere il ripristino.
        "jmeter.save.saveservice.autoflush": "true",
        # L'istante salvato è quello di invio, non quello della risposta.
        "sampleresult.timestamp.start": "true",
        # A fine test JMeter resterebbe acceso circa 60 s, finché un gruppo di thread interno non si spegne da solo:
        # un minuto perso a ogni run (circa 3,5 ore sulla campagna). Così esce appena il test è finito.
        "jmeterengine.force.system.exit": "true",
    }


def esito(codice: str) -> str:
    """Il codice HTTP, oppure «timeout» o «errore», come in cliente.py.

    Quando la risposta non arriva, JMeter scrive al posto del codice il nome dell'eccezione Java, per esempio
    «Non HTTP response code: java.net.SocketTimeoutException».
    """
    codice = codice.strip()
    if codice.isdigit():
        return codice
    return "timeout" if "Timeout" in codice else "errore"


def converti(righe_jtl) -> list[list[str]]:
    """Dalle righe di jmeter.jtl (dizionari) alle righe di client.csv, in ordine di invio."""
    righe = []
    for r in righe_jtl:
        istante = datetime.fromtimestamp(int(r["timeStamp"]) / 1000, tz=timezone.utc)
        righe.append((istante, [istante.isoformat(), r["id"], esito(r["responseCode"]),
                                f"{int(r['elapsed']) / 1000:.6f}"]))
    righe.sort(key=lambda x: x[0])
    return [riga for _, riga in righe]


def scrivi_client_csv(percorso_jtl: Path, percorso_csv: Path) -> Counter:
    with open(percorso_jtl, newline="", encoding="utf-8") as f:
        righe = converti(csv.DictReader(f))
    with open(percorso_csv, "w", newline="", encoding="utf-8") as f:
        scrittore = csv.writer(f)
        scrittore.writerow(COLONNE)
        scrittore.writerows(righe)
    return Counter(r[2] for r in righe)


def descrizione(nome: str, tratti: list[Tratto], mu1: float | None) -> dict:
    """Il contenuto di carico.json: il profilo chiesto, che analysis/ritmo.py confronta con gli invii."""
    return {"profilo": nome, "mu1": mu1, "tratti": [asdict(t) for t in tratti]}


def risultati_utilizzabili(percorso_jtl: Path) -> bool:
    """Il file di JMeter c'è e ha almeno una richiesta oltre l'intestazione."""
    try:
        with open(percorso_jtl, encoding="utf-8") as f:
            return sum(1 for _ in zip(f, range(2))) == 2
    except OSError:
        return False


def comando(jmeter: str, cartella: Path, props: dict[str, str], porta_comandi: int | None = None) -> list[str]:
    """Con `porta_comandi` JMeter ascolta i comandi (`Shutdown`, `StopTestNow`) solo su quella porta UDP: senza,
    usa la 4445 se è libera e se no la prima libera fino alla 4455, e chi lo ferma da fuori può parlare con un
    altro JMeter (per esempio uno rimasto acceso da un run precedente)."""
    porta = ([f"-Jjmeterengine.nongui.port={porta_comandi}", f"-Jjmeterengine.nongui.maxport={porta_comandi}"]
             if porta_comandi else [])
    return [jmeter, "-n", "-t", str(PIANO), "-l", str(cartella / "jmeter.jtl"), "-j", str(cartella / "jmeter.log"),
            *porta, *[f"-J{k}={v}" for k, v in props.items()]]


def leggi_parametri() -> dict:
    try:
        import yaml
    except ImportError:
        sys.exit("serve PyYAML per leggere config/parametri.yaml: pip install pyyaml")
    with open(PARAMETRI, encoding="utf-8") as f:
        return yaml.safe_load(f)


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--profilo", choices=["costante", "w2", "gradini"], default="costante")
    parser.add_argument("--ritmo", type=float, help="ordini al secondo (profilo costante)")
    parser.add_argument("--durata", type=float, help="secondi di carico (obbligatoria per il profilo costante)")
    parser.add_argument("--mu1", type=float, help="capacità di un worker in ordini/s (profilo w2)")
    parser.add_argument("--gradini", help="i ritmi dei gradini in ordini/s, separati da virgole (profilo gradini)")
    parser.add_argument("--durata-gradino", type=float, default=None,
                        help="secondi di ogni gradino (predefinito: capacita.durata_gradino_s)")
    parser.add_argument("--uscita", required=True, help="client.csv; carico.json, jmeter.jtl e jmeter.log vanno accanto")
    parser.add_argument("--url", default="http://localhost:8080/ordini")
    parser.add_argument("--timeout", type=float, default=None, help="secondi (predefinito: tempi.timeout_client_s)")
    parser.add_argument("--heap", default=HEAP_PREDEFINITO, help="memoria di JMeter, per esempio 512m")
    parser.add_argument("--jmeter", default="jmeter", help="il comando di JMeter")
    parser.add_argument("--porta-comandi", type=int, default=None,
                        help="porta UDP su cui JMeter ascolta Shutdown e StopTestNow (predefinita: la prima libera da 4445)")
    a = parser.parse_args()
    parametri = leggi_parametri()
    timeout_s = a.timeout if a.timeout is not None else float(parametri["tempi"]["timeout_client_s"])
    try:
        if a.profilo == "costante":
            if a.ritmo is None or a.durata is None:
                parser.error("il profilo costante vuole --ritmo e --durata")
            tratti = profilo_costante(a.ritmo, a.durata)
        elif a.profilo == "gradini":
            if a.gradini is None:
                parser.error("il profilo gradini vuole --gradini, per esempio 20,40,60")
            durata_gradino = (a.durata_gradino if a.durata_gradino is not None
                              else float(parametri["capacita"]["durata_gradino_s"]))
            tratti = profilo_gradini(leggi_gradini(a.gradini), durata_gradino)
        else:
            if a.mu1 is None:
                parser.error("il profilo w2 vuole --mu1, la capacità di un worker")
            tratti = profilo_w2(a.mu1, parametri["carichi"], a.durata)
        props = proprieta(a.url, tratti, timeout_s)
    except ValueError as errore:
        sys.exit(f"errore: {errore}")
    uscita = Path(a.uscita)
    uscita.parent.mkdir(parents=True, exist_ok=True)
    (uscita.parent / "carico.json").write_text(
        json.dumps(descrizione(a.profilo, tratti, a.mu1), indent=2) + "\n", encoding="utf-8")
    # Memoria fissa e uguale in ogni run: JMeter gira sul computer insieme al cluster.
    ambiente = {**os.environ, "HEAP": f"-Xms{a.heap} -Xmx{a.heap}"}
    inizio = time.monotonic()
    try:
        subprocess.run(comando(a.jmeter, uscita.parent, props, a.porta_comandi), check=True, env=ambiente,
                       stdout=subprocess.DEVNULL)
    except FileNotFoundError:
        sys.exit(f"errore: programma non trovato: {a.jmeter} (serve JMeter 5.5 o più)")
    except subprocess.CalledProcessError as errore:
        # Un run fermato da fuori (harness/run/run.py manda `StopTestNow` a JMeter) esce con un codice diverso da 0,
        # ma i risultati fino a quel momento ci sono: si convertono. Senza risultati è un errore vero.
        if not risultati_utilizzabili(uscita.parent / "jmeter.jtl"):
            sys.exit(f"errore: JMeter è uscito con codice {errore.returncode} (vedi {uscita.parent / 'jmeter.log'})")
        print(f"attenzione: JMeter è uscito con codice {errore.returncode} (fermato da fuori?): "
              "si convertono i risultati che ci sono", file=sys.stderr)
    esiti = scrivi_client_csv(uscita.parent / "jmeter.jtl", uscita)
    dettaglio = ", ".join(f"{k}: {v}" for k, v in sorted(esiti.items()))
    print(f"inviate {sum(esiti.values())} richieste in {time.monotonic() - inizio:.1f} s ({dettaglio}); log in {uscita}")


if __name__ == "__main__":
    main()
