"""La capacità di una versione, dalla scalata a gradini (issue #127, decisione D0022).

    python analysis/capacita.py data/<ambiente>/<cartella-della-scalata>

Legge la cartella che scrive harness/capacita/scalata.py: `client.csv` e `carico.json` (i gradini), `host.csv` (la CPU del
computer, un valore ogni 1,25 s circa) e `prometheus.csv` (CPU dei pod, throttling, coda), e per ogni gradino stampa se la
versione ha retto quel ritmo.

**Un gradino regge** se, nella parte del gradino dopo l'assestamento (capacita.assestamento_gradino_s), valgono tutte:

    ritmo         il ritmo inviato dal client resta entro carichi.ritmo_tolleranza_percentuale da quello chiesto: se non
                  tiene, a cedere è il generatore (JMeter sul computer) e il gradino non misura la versione;
    disponibilità ogni secondo è «disponibile»: almeno tempi.soglia_secondo_disponibile_percentuale % delle richieste
                  inviate in quel secondo riesce (la stessa regola con cui fermo.py riconosce il ripristino);
    coda          solo con la coda (V3): la coda `ordini` non cresce più di capacita.crescita_coda_massima_percentuale del
                  ritmo, cioè i worker salvano quasi tutto quello che arriva; senza dati di Prometheus il controllo non
                  si applica.

**La capacità** è il ritmo dell'ultimo gradino che regge, contando dal più basso fino al primo che cede: i gradini sopra
quello che cede non contano, perché partono da un sistema già in affanno (la coda di V3 non si è ancora svuotata). Se nel
primo gradino che non regge a cedere è il generatore (il ritmo inviato non tiene), quel gradino non misura la versione, che
potrebbe reggere di più: la scalata non dà una capacità e va rifatta.

**Chi cede per primo** si cerca nel primo gradino che non regge, con regole in quest'ordine (D0022):
il generatore non tiene il ritmo; un componente con la CPU al limite del pod (throttling di Kubernetes: i periodi in cui il
pod ha dovuto aspettare); il computer, se la CPU media su una finestra di capacita.cpu_finestra_s secondi arriva a
capacita.soglia_cpu_computer_percentuale; la coda cresce con i pod sotto
il limite, cioè i worker (un ordine alla volta ciascuno, 1/S: D0018); richieste respinte con 503 con i pod sotto il limite,
cioè il pool delle 5 connessioni al database di ogni copia dell'API (D0010); altrimenti «non determinato».

**La scalata non vale** se `meta.json` dice che è una prova dello strumento (`--prova`, che parte anche con il risparmio
energetico acceso) o che il risparmio energetico si è acceso durante la scalata: sono le condizioni per cui scalata.py
rifiuta di partire. I numeri si stampano lo stesso, con il motivo.

Scrive anche `capacita.json` nella cartella, con tutti i numeri. Esce con codice 1 se i dati non tornano, se la scalata va
rifatta o se non vale.
"""

import argparse
import json
import math
import statistics
import sys
from bisect import bisect_left
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

import fermo
import ritmo
from categorie import ErroreDati, esito_positivo, leggi_colonne

PARAMETRI = Path(__file__).resolve().parents[1] / "config" / "parametri.yaml"
# Un pod a cui Kubernetes toglie almeno un periodo di CPU su cinque ha raggiunto il suo limite di CPU.
SOGLIA_THROTTLING_PERCENTUALE = 20.0
# Il prefisso del nome del pod dice di che componente è (anche i pod di PostgreSQL di V4: db-1, db-2).
PREFISSI_COMPONENTI = (("api-", "api"), ("worker-", "worker"), ("coda-", "coda"), ("toxiproxy-", "toxiproxy"), ("db-", "db"))
CODA_DEGLI_ORDINI = "ordini"

Richiesta = tuple[float, str, bool, float]  # (istante di invio, esito come scritto nel log, riuscita, secondi alla risposta)
Serie = dict[tuple[str, str], list[tuple[float, float]]]  # (metrica, etichette) -> [(istante, valore)]


@dataclass
class Gradino:
    ritmo_chiesto: float
    da_s: float  # inizio e fine del gradino, in secondi dallo zero del profilo
    a_s: float
    inviate: int  # nella finestra misurata (dopo l'assestamento)
    attese: float
    scarto_percentuale: float
    riuscite_percentuale: float
    secondi: int
    secondi_disponibili: int
    errori: dict[str, int]
    mediana_s: float | None  # delle richieste riuscite
    p99_s: float | None
    cpu_computer_media: float | None  # media su tutto il gradino misurato
    cpu_computer_picco: float | None  # la media più alta su una finestra mobile di capacita.cpu_finestra_s secondi
    cpu_core: dict[str, float] = field(default_factory=dict)  # per componente: core usati, somma dei pod
    throttling_percentuale: dict[str, float] = field(default_factory=dict)  # per componente: il massimo tra i pod
    coda_crescita_al_s: float | None = None  # ordini al secondo che si aggiungono alla coda `ordini`
    coda_alla_fine: float | None = None
    ritmo_ok: bool = True
    disponibile_ok: bool = True
    coda_ok: bool | None = None  # None: non si applica

    @property
    def regge(self) -> bool:
        return self.ritmo_ok and self.disponibile_ok and self.coda_ok is not False


def componente(pod: str) -> str:
    for prefisso, nome in PREFISSI_COMPONENTI:
        if pod.startswith(prefisso):
            return nome
    return pod


def leggi_parametri() -> dict:
    try:
        import yaml
    except ImportError:
        sys.exit("serve PyYAML per leggere config/parametri.yaml: pip install pyyaml")
    with open(PARAMETRI, encoding="utf-8") as f:
        return yaml.safe_load(f)


def leggi_richieste(cartella: Path) -> list[Richiesta]:
    """Le richieste di client.csv in ordine di invio, con l'esito come scritto («201», «503», «timeout»…)."""
    righe = leggi_colonne(cartella / "client.csv", ["ts_invio", "esito", "tempo_risposta_s"])
    richieste = [(fermo.istante(r["ts_invio"], "client.csv, ts_invio"), r["esito"].strip(), esito_positivo(r["esito"]),
                  fermo.durata(r["tempo_risposta_s"])) for r in righe]
    richieste.sort(key=lambda r: r[0])
    return richieste


def leggi_host(cartella: Path) -> list[tuple[float, float]]:
    """La CPU del computer: (istante, % occupata di tutti i core). Vuota se `host.csv` non c'è."""
    if not (cartella / "host.csv").is_file():
        return []
    righe = leggi_colonne(cartella / "host.csv", ["ts", "cpu_percentuale"])
    try:
        return sorted((fermo.istante(r["ts"], "host.csv, ts"), float(r["cpu_percentuale"])) for r in righe)
    except ValueError as errore:
        raise ErroreDati(f"host.csv: {errore}") from errore


def leggi_prometheus(cartella: Path) -> Serie:
    """Le serie di `prometheus.csv`. Vuota se il file non c'è."""
    if not (cartella / "prometheus.csv").is_file():
        return {}
    serie: Serie = {}
    for r in leggi_colonne(cartella / "prometheus.csv", ["ts", "metrica", "etichette", "valore"]):
        try:
            valore = float(r["valore"])
        except ValueError:
            continue
        if not math.isfinite(valore):  # «NaN», «+Inf»: una misura mancante, non un errore del file
            continue
        serie.setdefault((r["metrica"], r["etichette"]), []).append((fermo.istante(r["ts"], "prometheus.csv, ts"), valore))
    for punti in serie.values():
        punti.sort()
    return serie


def etichette(testo: str) -> dict[str, str]:
    """«container=api;pod=api-x;queue=ordini» diventa un dizionario."""
    return dict(parte.split("=", 1) for parte in testo.split(";") if "=" in parte)


def variazione(punti: list[tuple[float, float]], da: float, a: float) -> tuple[float, float] | None:
    """(aumento del contatore, secondi) tra il primo e l'ultimo campione in [da, a]; None con meno di due campioni
    o se il contatore è ripartito da zero (il pod è stato riavviato)."""
    dentro = [(t, v) for t, v in punti if da <= t <= a]
    if len(dentro) < 2 or dentro[-1][0] <= dentro[0][0] or dentro[-1][1] < dentro[0][1]:
        return None
    return dentro[-1][1] - dentro[0][1], dentro[-1][0] - dentro[0][0]


def risorse(serie: Serie, da: float, a: float) -> tuple[dict[str, float], dict[str, float]]:
    """CPU (core, somma dei pod) e throttling (%, il massimo tra i container) di ogni componente nella finestra."""
    core: dict[str, float] = {}
    periodi: dict[tuple[str, str], float] = {}
    soffocati: dict[tuple[str, str], float] = {}
    for (metrica, testo), punti in serie.items():
        pod = etichette(testo).get("pod")
        v = variazione(punti, da, a) if pod else None
        if v is None:
            continue
        nome = componente(pod)
        if metrica == "container_cpu_usage_seconds_total":
            core[nome] = core.get(nome, 0.0) + v[0] / v[1]
        elif metrica == "container_cpu_cfs_periods_total":
            periodi[(nome, testo)] = v[0]
        elif metrica == "container_cpu_cfs_throttled_periods_total":
            soffocati[(nome, testo)] = v[0]
    throttling: dict[str, float] = {}
    for (nome, testo), totale in periodi.items():
        if totale > 0:
            throttling[nome] = max(throttling.get(nome, 0.0), 100.0 * soffocati.get((nome, testo), 0.0) / totale)
    return core, throttling


def coda_degli_ordini(serie: Serie, da: float, a: float) -> tuple[float | None, float | None]:
    """(ordini al secondo che si aggiungono alla coda, ordini in coda alla fine), dagli ordini «pronti» di `ordini`."""
    punti = []
    for (metrica, testo), valori in serie.items():
        if metrica.endswith("messages_ready") and etichette(testo).get("queue") == CODA_DEGLI_ORDINI:
            punti += [(t, v) for t, v in valori if da <= t <= a]
    if len(punti) < 3 or len({t for t, _ in punti}) < 2:
        return None, None
    punti.sort()
    pendenza = statistics.linear_regression([t for t, _ in punti], [v for _, v in punti]).slope
    return pendenza, punti[-1][1]


def secondi_disponibili(richieste: list[Richiesta], da: float, secondi: int, soglia_percentuale: float) -> int:
    """Quanti dei `secondi` secondi da `da` sono disponibili: almeno `soglia_percentuale` % delle richieste riesce."""
    istanti = [r[0] for r in richieste]
    buoni = 0
    for i in range(secondi):
        a, b = bisect_left(istanti, da + i), bisect_left(istanti, da + i + 1)
        riuscite = sum(1 for r in richieste[a:b] if r[2])
        # In interi: il confronto con 0,99 in virgola mobile sbaglierebbe sul 99% esatto.
        if b > a and riuscite * 100 >= soglia_percentuale * (b - a):
            buoni += 1
    return buoni


def percentile(valori: list[float], p: float) -> float | None:
    if not valori:
        return None
    ordinati = sorted(valori)
    return ordinati[min(len(ordinati) - 1, int(p / 100 * len(ordinati)))]


def picco_cpu(punti: list[tuple[float, float]], finestra_s: float) -> float | None:
    """La media più alta della CPU su una finestra mobile di `finestra_s` secondi: un picco di un secondo (un'altra app che si
    sveglia) non conta, una CPU alta per qualche secondo di fila sì. Se i campioni coprono meno di una finestra, la
    media di tutti."""
    if not punti:
        return None
    if punti[-1][0] - punti[0][0] < finestra_s:
        return statistics.fmean(v for _, v in punti)
    picco, somma, inizio = 0.0, 0.0, 0
    for fine, (t, v) in enumerate(punti):
        somma += v
        while t - punti[inizio][0] >= finestra_s:
            somma -= punti[inizio][1]
            inizio += 1
        if t - punti[0][0] >= finestra_s:  # solo finestre intere
            picco = max(picco, somma / (fine - inizio + 1))
    return picco


def misura_gradino(tratto: ritmo.Tratto, zero: float, richieste: list[Richiesta], host: list[tuple[float, float]], serie: Serie,
                   assestamento_s: float, tolleranza: float, soglia_disponibile: float, crescita_coda_massima: float,
                   cpu_finestra_s: float) -> Gradino:
    da, a = zero + tratto[0] + assestamento_s, zero + tratto[1]
    secondi = int(a - da)
    if secondi < 1:
        raise ErroreDati(f"il gradino da {tratto[0]:g} a {tratto[1]:g} s è più corto dell'assestamento ({assestamento_s:g} s)")
    qui = [r for r in richieste if da <= r[0] < a]
    attese = ritmo.attese([tratto], da - zero, a - zero)
    scarto = ritmo.scarto_percentuale(len(qui), attese)
    riuscite = [r for r in qui if r[2]]
    cpu = [(t, v) for t, v in host if da <= t < a]
    g = Gradino(
        ritmo_chiesto=tratto[2], da_s=tratto[0], a_s=tratto[1], inviate=len(qui), attese=attese, scarto_percentuale=scarto,
        riuscite_percentuale=100.0 * len(riuscite) / len(qui) if qui else 0.0, secondi=secondi,
        secondi_disponibili=secondi_disponibili(richieste, da, secondi, soglia_disponibile),
        errori=dict(Counter(r[1] for r in qui if not r[2])),
        mediana_s=statistics.median(r[3] for r in riuscite) if riuscite else None,
        p99_s=percentile([r[3] for r in riuscite], 99),
        cpu_computer_media=statistics.fmean(v for _, v in cpu) if cpu else None, cpu_computer_picco=picco_cpu(cpu, cpu_finestra_s))
    g.cpu_core, g.throttling_percentuale = risorse(serie, da, a)
    g.coda_crescita_al_s, g.coda_alla_fine = coda_degli_ordini(serie, da, a)
    g.ritmo_ok = abs(scarto) <= tolleranza
    g.disponibile_ok = g.secondi_disponibili == g.secondi
    if g.coda_crescita_al_s is not None:
        g.coda_ok = g.coda_crescita_al_s <= tratto[2] * crescita_coda_massima / 100
    return g


def capacita(gradini: list[Gradino]) -> tuple[float | None, Gradino | None]:
    """(ritmo dell'ultimo gradino che regge prima del primo che cede, quel primo gradino che cede)."""
    ultimo = None
    for g in gradini:
        if not g.regge:
            return ultimo, g
        ultimo = g.ritmo_chiesto
    return ultimo, None


def problemi_del_mac(meta: dict) -> list[str]:
    """Perché una misura non vale per come stava il Mac, da `meta.json` (scritto da scalata.py o da svuotamento.py): una prova
    dello strumento (`--prova`, che parte anche con il risparmio energetico acceso) o il risparmio energetico acceso durante la
    misura. Sono le condizioni per cui gli script rifiutano di partire. Un `meta.json` senza questi campi non dà problemi."""
    problemi = []
    if meta.get("prova"):
        problemi.append("è una prova dello strumento (--prova): i numeri non valgono")
    if meta.get("risparmio_energetico_a_fine"):
        problemi.append("il risparmio energetico del Mac si è acceso durante la misura: i numeri non valgono")
    return problemi


def da_rifare(primo_che_cede: Gradino | None) -> bool:
    """Vero se nel primo gradino che non regge cede il generatore: quel gradino non misura la versione (D0022), che potrebbe
    reggere di più, quindi la scalata non dà una capacità e va rifatta."""
    return primo_che_cede is not None and not primo_che_cede.ritmo_ok


def chi_cede(g: Gradino, soglia_cpu: float | None) -> str:
    """Il componente che cede per primo nel gradino `g`, con le regole di D0022 (nell'ordine)."""
    if not g.ritmo_ok:
        return "il generatore: il ritmo inviato non segue quello chiesto (JMeter o il computer), il gradino non misura la versione"
    al_limite = sorted(((t, n) for n, t in g.throttling_percentuale.items() if t >= SOGLIA_THROTTLING_PERCENTUALE), reverse=True)
    if al_limite:
        t, n = al_limite[0]
        return f"{n}: la CPU del pod è al limite (throttling {t:.0f} %)"
    if soglia_cpu is not None and g.cpu_computer_picco is not None and g.cpu_computer_picco >= soglia_cpu:
        return f"il computer: CPU {g.cpu_computer_picco:.0f} % in media su una finestra, soglia {soglia_cpu:g} %"
    if g.coda_ok is False:
        return "i worker: la coda cresce con i pod sotto il limite di CPU (un ordine alla volta ciascuno, 1/S, D0018)"
    if not g.disponibile_ok:
        respinte = g.errori.get("503", 0)
        if respinte and respinte >= sum(g.errori.values()) / 2:
            return "il pool delle 5 connessioni al database di ogni copia dell'API (D0010): richieste respinte con 503, pod sotto il limite di CPU"
    return "non determinato"


def leggi_gradini_misurati(cartella: Path, assestamento_s: float, tolleranza: float, soglia_disponibile: float,
                           crescita_coda_massima: float, cpu_finestra_s: float) -> tuple[str, list[Gradino]]:
    """Il nome del profilo e i gradini misurati. I cinque numeri vengono da config/parametri.yaml (li passa `main`):
    qui non hanno un predefinito, riscriverli li farebbe restare indietro."""
    nome, tratti = ritmo.leggi_profilo(cartella)
    richieste = leggi_richieste(cartella)
    if not richieste:
        raise ErroreDati("client.csv non ha nessuna richiesta")
    zero = min(ritmo.zero([r[0] for r in richieste], tratti), richieste[0][0])
    host, serie = leggi_host(cartella), leggi_prometheus(cartella)
    return nome, [misura_gradino(t, zero, richieste, host, serie, assestamento_s, tolleranza, soglia_disponibile,
                                      crescita_coda_massima, cpu_finestra_s) for t in tratti]


INTESTAZIONE = ("chiesto inviato scarto%  ok%  disp.   p50ms p99ms Mac%m/pk  api   db   wrk  coda  coda/s  errori        esito")


def riga(g: Gradino) -> str:
    def cpu(nome: str) -> str:
        return f"{g.cpu_core[nome]:4.2f}" if nome in g.cpu_core else "   -"
    errori = " ".join(f"{k}:{v}" for k, v in sorted(g.errori.items())) or "-"
    mac = f"{g.cpu_computer_media:3.0f}/{g.cpu_computer_picco:3.0f}" if g.cpu_computer_media is not None else "      -"
    coda = f"{g.coda_crescita_al_s:+7.1f}" if g.coda_crescita_al_s is not None else "      -"
    mediana = f"{g.mediana_s * 1000:5.0f}" if g.mediana_s is not None else "    -"
    p99 = f"{g.p99_s * 1000:5.0f}" if g.p99_s is not None else "    -"
    perche = ", ".join(n for n, ok in (("ritmo", g.ritmo_ok), ("disponibilità", g.disponibile_ok), ("coda", g.coda_ok is not False)) if not ok)
    return (f"{g.ritmo_chiesto:7g} {g.inviate / g.secondi:7.1f} {ritmo.con_segno(g.scarto_percentuale):>6} "
            f"{g.riuscite_percentuale:5.1f} {g.secondi_disponibili:3d}/{g.secondi:<3d} {mediana} {p99} {mac:>8} "
            f"{cpu('api')} {cpu('db')} {cpu('worker')} {cpu('coda')} {coda}  {errori:<12} {'regge' if g.regge else 'CEDE: ' + perche}")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("cartella", type=Path, help="cartella della scalata (data/<ambiente>/<cartella>)")
    argomenti = parser.parse_args()
    parametri = leggi_parametri()
    try:
        nome, gradini = leggi_gradini_misurati(
            argomenti.cartella, float(parametri["capacita"]["assestamento_gradino_s"]),
            float(parametri["carichi"]["ritmo_tolleranza_percentuale"]),
            float(parametri["tempi"]["soglia_secondo_disponibile_percentuale"]),
            float(parametri["capacita"]["crescita_coda_massima_percentuale"]), float(parametri["capacita"]["cpu_finestra_s"]))
    except ErroreDati as errore:
        sys.exit(f"errore: {errore}")
    meta = {}
    if (argomenti.cartella / "meta.json").is_file():
        meta = json.loads((argomenti.cartella / "meta.json").read_text(encoding="utf-8"))
    ultima, primo_che_cede = capacita(gradini)
    rifare = da_rifare(primo_che_cede)
    non_vale = problemi_del_mac(meta)
    print(f"scalata {meta.get('versione', '?')}  (profilo {nome}, {len(gradini)} gradini)")
    print("per gradino, dopo l'assestamento: ritmo inviato (richieste/s), scarto dal chiesto, richieste riuscite, secondi disponibili,")
    print(f"latenza mediana e al 99° percentile delle riuscite, CPU del Mac (media / picco: la media più alta su {parametri['capacita']['cpu_finestra_s']:g} s),")
    print("CPU in core di api, db, worker e coda,")
    print("crescita della coda `ordini` (ordini/s), errori")
    print(INTESTAZIONE)
    for g in gradini:
        print(riga(g))
    soglia_cpu = float(parametri["capacita"]["soglia_cpu_computer_percentuale"])
    cede = chi_cede(primo_che_cede, soglia_cpu) if primo_che_cede is not None else None
    print()
    if rifare:
        print(f"capacità     non misurata: a {primo_che_cede.ritmo_chiesto:g} ordini/s cede il generatore, non la versione, "
              "che potrebbe reggere di più")
    else:
        print("capacità     " + ("nessun gradino regge: il primo ritmo provato è già troppo alto" if ultima is None
                                  else f"{ultima:g} ordini/s (ultimo gradino che regge)"))
    print("cede         " + ("nessun gradino: la scalata non è arrivata al limite, la capacità è almeno quella dell'ultimo provato"
                              if primo_che_cede is None else f"{primo_che_cede.ritmo_chiesto:g} ordini/s: {cede}"))
    for problema in non_vale:
        print(f"non vale     {problema}")
    (argomenti.cartella / "capacita.json").write_text(json.dumps({
        "versione": meta.get("versione"), "capacita_ordini_s": None if rifare else ultima, "scalata_da_rifare": rifare,
        "valida": not non_vale, "problemi": non_vale,
        "primo_gradino_che_cede_ordini_s": primo_che_cede.ritmo_chiesto if primo_che_cede else None, "chi_cede": cede,
        "soglia_cpu": soglia_cpu, "gradini": [asdict(g) | {"regge": g.regge} for g in gradini]},
        indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if rifare:
        sys.exit("scalata da rifare: nel primo gradino che non regge ha ceduto il generatore, non la versione (D0022)")
    if non_vale:
        sys.exit("la scalata non vale: " + "; ".join(non_vale))


if __name__ == "__main__":
    main()
