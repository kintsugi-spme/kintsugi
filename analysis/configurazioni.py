"""Una riga per configurazione della matrice (issue #176): quanti run validi e, per ogni grandezza, mediana e intervallo
interquartile, come chiede il capitolo «Protocollo di misura» (sezione «Statistica»).

    python analysis/configurazioni.py data/campagna                 legge data/campagna/risultati.csv
    python analysis/configurazioni.py data/campagna --uscita x.csv

Legge `risultati.csv` (analysis/risultati.py) e tiene solo i run validi della matrice: `valido` 1 e ripetizione da 1 in
su (la ripetizione 0 è il run di controllo dei blocchi, D0025). Le configurazioni, il loro ordine e le ripetizioni
attese vengono da `matrice` in config/parametri.yaml: una riga di risultati.csv appartiene a una configurazione se ha la
stessa versione, carico, guasto e variante (i guasti si provocano sotto W1; «3 worker» è V3 com'è, con la variante
vuota, come in harness/run/run.py).

Per ogni configurazione e ogni grandezza scrive in `configurazioni.csv` (accanto a risultati.csv) una riga con il
numero di run validi, quanti di questi hanno il valore, la mediana, il primo e il terzo quartile e la loro differenza
(l'intervallo interquartile). I quartili sono quelli di `statistics.quantiles(method="inclusive")`, l'interpolazione
lineare tra i valori ordinati (la stessa di numpy e del tipo 7 di R); con un solo valore restano vuoti. Un valore
vuoto non entra nel conto, e «valori» dice quanti sono rimasti. Se il valore c'è in metà dei run o meno, mediana e
quartili restano vuoti: descriverebbero i pochi run che ce l'hanno (W3 su V1: nel minuto di riferimento quattro run su
cinque non hanno accettato nessun ordine, il quinto uno solo). Per i fermi `non_ripristinati` conta i run che non sono
tornati disponibili (`ripristinato_*` a 0): non hanno un fermo, e senza dirlo la configurazione sembrerebbe migliore.

`ordini_falliti_percento` si calcola qui, run per run: falliti su inviati. Con W3 ogni versione riceve il suo ritmo (una
percentuale della sua capacità), quindi fra versioni si confronta la percentuale e non il numero.

Stampa le tabelle in Markdown, una per gruppo della matrice, con le sole grandezze che nel gruppo hanno un valore.
Sotto i gruppi con meno ripetizioni del massimo (5 contro 10: i run senza guasti con W1 e W3) c'è la nota che con
quelle ripetizioni non si traggono conclusioni su differenze piccole. Il bootstrap è della fase F7.

Due run validi con la stessa configurazione e la stessa ripetizione (succede nelle prove a mano, non nella campagna)
contano una volta: vale l'ultimo, cioè quello con il run-id più recente. Un run valido con una ripetizione oltre quelle
della matrice non conta. Codici di uscita: 0 ogni configurazione ha i suoi run e non c'è altro; 1 ci sono run doppi, run
validi fuori dalla matrice o oltre le ripetizioni attese, o configurazioni incomplete (normale a campagna in corso),
elencati sullo standard error; le tabelle si scrivono lo stesso; 2 risultati.csv non si legge, non ha run o non ha le
colonne che servono.
"""

import argparse
import csv
import statistics
import sys
from pathlib import Path

import risultati
from ripetibilita import numero

FALLITI_PERCENTO = "ordini_falliti_percento"  # l'unica grandezza che non è una colonna di risultati.csv
# (colonna di risultati.csv, nome nella tabella, cifre dopo la virgola)
GRANDEZZE = (("fermo_accettazione_s", "fermo dell'accettazione (s)", 2),
             ("fermo_completamento_s", "fermo del completamento (s)", 2),
             ("ordini_falliti", "ordini falliti", 0),
             (FALLITI_PERCENTO, "ordini falliti (% degli inviati)", 2),
             ("ordini_persi", "ordini persi", 0),
             ("mediana_end_to_end_s", "end-to-end nel minuto di riferimento (s)", 4),
             ("mediana_latenza_client_s", "latenza del client nel minuto di riferimento (s)", 4),
             ("worker_secondi_w2", "worker-secondi", 0),
             ("coda_massima", "coda massima", 0))
RIPRISTINATO = {"fermo_accettazione_s": "ripristinato_accettazione", "fermo_completamento_s": "ripristinato_completamento"}
SERVONO = ({"run_id", "versione", "variante", "guasto", "carico", "ripetizione", "valido", "ordini_inviati"}
           | set(RIPRISTINATO.values()) | {g for g, _, _ in GRANDEZZE} - {FALLITI_PERCENTO})
COLONNE = ["gruppo", "configurazione", "grandezza", "run", "valori", "non_ripristinati", "mediana", "q1", "q3", "iqr"]
CARICHI = ("W1", "W2", "W3")
VARIANTI_SENZA_NOME = {"3 worker"}  # V3 com'è: run.py non scrive una variante (harness/run/run.py, `--worker 3`)


class ErroreRisultati(Exception):
    """risultati.csv non si legge, non ha run o non ha le colonne che servono."""


def chiave(versione: str, carico: str, guasto: str, variante: str) -> tuple[str, str, str, str]:
    return versione, carico, guasto, "" if variante in VARIANTI_SENZA_NOME else variante


def chiave_della_configurazione(testo: str) -> tuple[str, str, str, str]:
    """«F1 V2» → (V2, W1, F1, ""); «W2 V3 1 worker» → (V3, W2, "", «1 worker»), come leggi_configurazione di campagna.py."""
    primo, versione, *resto = testo.split()
    variante = " ".join(resto)
    if primo in CARICHI:
        return chiave(versione, primo, "", variante)
    return chiave(versione, "W1", primo, variante)  # i guasti si provocano sotto W1


def configurazioni(matrice: list[dict]) -> list[dict]:
    """Le configurazioni nell'ordine della matrice, con il gruppo e le ripetizioni attese."""
    return [{"gruppo": g["gruppo"], "configurazione": c, "ripetizioni": int(g["ripetizioni"]),
             "chiave": chiave_della_configurazione(c)} for g in matrice for c in g["configurazioni"]]


def leggi_risultati(percorso: Path) -> list[dict]:
    try:
        with open(percorso, newline="", encoding="utf-8") as f:
            lettore = csv.DictReader(f)
            colonne, righe = set(lettore.fieldnames or ()), list(lettore)
    except OSError as errore:
        raise ErroreRisultati(f"{percorso} non si legge ({errore})") from errore
    mancano = SERVONO - colonne
    if mancano:
        raise ErroreRisultati(f"{percorso} non ha le colonne {', '.join(sorted(mancano))}: va rifatto con "
                              "analysis/risultati.py di questo commit")
    if not righe:
        raise ErroreRisultati(f"{percorso} non ha nessun run")
    return righe


def run_validi(righe: list[dict], elenco: list[dict]) -> tuple[dict[str, list[dict]], list[str]]:
    """I run validi della matrice per configurazione (uno per ripetizione, l'ultimo) e le anomalie da guardare."""
    per_chiave = {c["chiave"]: c for c in elenco}
    scelti: dict[tuple[str, int], dict] = {}
    anomalie = []
    for r in sorted(righe, key=lambda r: r["run_id"]):
        if r["valido"] != "1" or int(r["ripetizione"]) < 1:
            continue
        configurazione = per_chiave.get(chiave(r["versione"], r["carico"], r["guasto"], r["variante"]))
        if configurazione is None:
            anomalie.append(f"{r['run_id']}: valido ma fuori dalla matrice")
            continue
        nome, attese = configurazione["configurazione"], configurazione["ripetizioni"]
        posto = (nome, int(r["ripetizione"]))
        if posto[1] > attese:
            anomalie.append(f"{r['run_id']}: ripetizione {posto[1]} di {nome}, la matrice ne chiede {attese}: non conta")
            continue
        if posto in scelti:
            anomalie.append(f"{nome}, ripetizione {posto[1]}: due run validi, conta {r['run_id']} e non "
                            f"{scelti[posto]['run_id']}")
        scelti[posto] = r
    gruppi: dict[str, list[dict]] = {c["configurazione"]: [] for c in elenco}
    for (nome, _), r in scelti.items():
        gruppi[nome].append(r)
    return gruppi, anomalie


def incomplete(elenco: list[dict], gruppi: dict[str, list[dict]]) -> list[str]:
    """Le configurazioni con meno run validi di quelli che chiede la matrice."""
    return [f"{c['configurazione']}: {len(gruppi[c['configurazione']])} run validi su {c['ripetizioni']}"
            for c in elenco if len(gruppi[c["configurazione"]]) < c["ripetizioni"]]


def valore(r: dict, grandezza: str) -> float | None:
    """Il valore di un run, o None se in risultati.csv è vuoto."""
    if grandezza == FALLITI_PERCENTO:
        if r["ordini_falliti"] == "" or float(r["ordini_inviati"] or 0) == 0:
            return None
        return 100 * float(r["ordini_falliti"]) / float(r["ordini_inviati"])
    return None if r[grandezza] == "" else float(r[grandezza])


def riassunto(valori: list[float], run: int) -> dict:
    """Mediana, primo e terzo quartile e intervallo interquartile; tutti vuoti se il valore c'è in metà dei run o meno,
    quartili vuoti con meno di due valori."""
    if 2 * len(valori) <= run:
        return {"mediana": None, "q1": None, "q3": None, "iqr": None}
    if len(valori) < 2:
        return {"mediana": valori[0], "q1": None, "q3": None, "iqr": None}
    q1, _, q3 = statistics.quantiles(valori, n=4, method="inclusive")
    return {"mediana": statistics.median(valori), "q1": q1, "q3": q3, "iqr": q3 - q1}


def tabella(elenco: list[dict], gruppi: dict[str, list[dict]]) -> list[dict]:
    """Una riga per configurazione e grandezza, nell'ordine della matrice."""
    righe = []
    for c in elenco:
        run = gruppi[c["configurazione"]]
        for colonna, _, _ in GRANDEZZE:
            valori = [v for r in run if (v := valore(r, colonna)) is not None]
            esiti = [r[RIPRISTINATO[colonna]] for r in run if r[RIPRISTINATO[colonna]] != ""] if colonna in RIPRISTINATO else []
            fermati = esiti.count("0") if esiti else None  # senza guasto non c'è un ripristino da contare
            righe.append({"gruppo": c["gruppo"], "configurazione": c["configurazione"], "grandezza": colonna,
                          "run": len(run), "valori": len(valori), "non_ripristinati": fermati,
                          **riassunto(valori, len(run))})
    return righe


def scrivi(righe: list[dict], uscita: Path) -> None:
    with open(uscita, "w", newline="", encoding="utf-8") as f:
        scrittore = csv.DictWriter(f, fieldnames=COLONNE)
        scrittore.writeheader()
        for r in righe:
            scrittore.writerow({k: "" if r[k] is None else round(r[k], 4) if isinstance(r[k], float) else r[k]
                                for k in COLONNE})


def cella(r: dict, cifre: int) -> str:
    """«4,31 [4,20–4,45]»; con meno valori che run, quanti sono e quanti run non si sono ripristinati
    («4,31 [4,20–4,45] (8 su 10, non ripristinati: 2)»); «—» senza mediana."""
    testo = "—" if r["mediana"] is None else numero(r["mediana"], cifre)
    if r["q1"] is not None:
        testo += f" [{numero(r['q1'], cifre)}–{numero(r['q3'], cifre)}]"
    fermati = r["non_ripristinati"] or 0
    if r["valori"] == r["run"] or not (r["valori"] or fermati):
        return testo
    return testo + f" ({r['valori']} su {r['run']}" + (f", non ripristinati: {fermati})" if fermati else ")")


def markdown(elenco: list[dict], righe: list[dict]) -> str:
    """Una tabella per gruppo della matrice, con le grandezze che nel gruppo hanno almeno un valore (o un run mai
    ripristinato: il suo fermo non c'è, ma va detto)."""
    per_posto = {(r["configurazione"], r["grandezza"]): r for r in righe}
    massimo = max(c["ripetizioni"] for c in elenco)
    testo = ["## Risultati per configurazione", "",
             "Run validi della matrice. In ogni cella: mediana [primo quartile–terzo quartile]; tra parentesi quanti "
             "run hanno il valore, se non tutti. «—»: nessun valore, o troppo pochi per una mediana (metà dei run o meno).",
             "", "End-to-end e latenza del client sono misurate nel minuto di riferimento, prima del guasto e del picco: "
             "non dicono come va durante. Lì un run non ha il valore se in quel minuto nessun ordine è stato accettato.",
             "", "Con W3 ogni versione riceve il suo ritmo, una percentuale della sua capacità: fra versioni si confronta la "
             "percentuale degli ordini falliti, non il numero."]
    for gruppo in dict.fromkeys(c["gruppo"] for c in elenco):
        nel_gruppo = [c for c in elenco if c["gruppo"] == gruppo]
        colonne = [(g, nome, cifre) for g, nome, cifre in GRANDEZZE
                   if any(r["valori"] or r["non_ripristinati"] for r in (per_posto[(c["configurazione"], g)] for c in nel_gruppo))]
        testo += ["", f"### {gruppo}", "", "| " + " | ".join(["Configurazione", "Run validi", *(n for _, n, _ in colonne)]) + " |",
                  "|" + "---|" * (2 + len(colonne))]
        for c in nel_gruppo:
            run = per_posto[(c["configurazione"], GRANDEZZE[0][0])]["run"]
            celle = [cella(per_posto[(c["configurazione"], g)], cifre) for g, _, cifre in colonne]
            testo.append("| " + " | ".join([c["configurazione"], f"{run} su {c['ripetizioni']}", *celle]) + " |")
        if nel_gruppo[0]["ripetizioni"] < massimo:
            testo += ["", f"Con {nel_gruppo[0]['ripetizioni']} ripetizioni non si traggono conclusioni su differenze "
                          "piccole (capitolo «Protocollo di misura»)."]
    return "\n".join(testo)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("cartella", type=Path, help="la cartella di risultati.csv (data/<ambiente>)")
    parser.add_argument("--uscita", type=Path, default=None, help="predefinito: configurazioni.csv nella cartella")
    a = parser.parse_args(argv)
    elenco = configurazioni(risultati.leggi_parametri()["matrice"])
    try:
        righe_risultati = leggi_risultati(a.cartella / "risultati.csv")
    except ErroreRisultati as errore:
        print(f"errore: {errore}", file=sys.stderr)
        sys.exit(2)
    gruppi, anomalie = run_validi(righe_risultati, elenco)
    anomalie += incomplete(elenco, gruppi)
    righe = tabella(elenco, gruppi)
    uscita = a.uscita or a.cartella / "configurazioni.csv"
    scrivi(righe, uscita)
    print(markdown(elenco, righe))
    print(f"\n{sum(map(len, gruppi.values()))} run validi della matrice; una riga per configurazione e grandezza in {uscita}",
          file=sys.stderr)
    for anomalia in anomalie:
        print(f"ATTENZIONE {anomalia}", file=sys.stderr)
    sys.exit(1 if anomalie else 0)


if __name__ == "__main__":
    main()
