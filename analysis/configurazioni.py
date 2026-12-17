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
vuoto non entra nel conto: un fermo senza ripristino, per esempio, resta fuori, e «valori» lo dice.

Stampa le tabelle in Markdown, una per gruppo della matrice, con le sole grandezze che nel gruppo hanno un valore.
Sotto i gruppi con meno ripetizioni del massimo (5 contro 10: i run senza guasti con W1 e W3) c'è la nota che con
quelle ripetizioni non si traggono conclusioni su differenze piccole. Il bootstrap è della fase F7.

Due run validi con la stessa configurazione e la stessa ripetizione (succede nelle prove a mano, non nella campagna)
contano una volta: vale l'ultimo, cioè quello con il run-id più recente. Codici di uscita: 0 tutto a posto; 1 ci sono
run doppi o run validi fuori dalla matrice, elencati sullo standard error; 2 risultati.csv non si legge.
"""

import argparse
import csv
import statistics
import sys
from pathlib import Path

import risultati
from ripetibilita import numero

# (colonna di risultati.csv, nome nella tabella, cifre dopo la virgola)
GRANDEZZE = (("fermo_accettazione_s", "fermo dell'accettazione (s)", 2),
             ("fermo_completamento_s", "fermo del completamento (s)", 2),
             ("ordini_falliti", "ordini falliti", 0),
             ("ordini_persi", "ordini persi", 0),
             ("mediana_end_to_end_s", "end-to-end (s)", 4),
             ("mediana_latenza_client_s", "latenza del client (s)", 4),
             ("worker_secondi_w2", "worker-secondi", 0),
             ("coda_massima", "coda massima", 0))
COLONNE = ["gruppo", "configurazione", "grandezza", "run", "valori", "mediana", "q1", "q3", "iqr"]
CARICHI = ("W1", "W2", "W3")
VARIANTI_SENZA_NOME = {"3 worker"}  # V3 com'è: run.py non scrive una variante (harness/run/run.py, `--worker 3`)


class ErroreRisultati(Exception):
    """risultati.csv non si legge o non ha le colonne che servono."""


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
            righe = list(csv.DictReader(f))
    except OSError as errore:
        raise ErroreRisultati(f"{percorso} non si legge ({errore})") from errore
    servono = {"run_id", "versione", "variante", "guasto", "carico", "ripetizione", "valido"} | {g for g, _, _ in GRANDEZZE}
    mancano = servono - set(righe[0]) if righe else set()
    if mancano:
        raise ErroreRisultati(f"{percorso} non ha le colonne {', '.join(sorted(mancano))}: va rifatto con "
                              "analysis/risultati.py di questo commit")
    return righe


def run_validi(righe: list[dict], elenco: list[dict]) -> tuple[dict[str, list[dict]], list[str]]:
    """I run validi della matrice per configurazione (uno per ripetizione, l'ultimo) e le anomalie da guardare."""
    per_chiave = {c["chiave"]: c["configurazione"] for c in elenco}
    scelti: dict[tuple[str, int], dict] = {}
    anomalie = []
    for r in sorted(righe, key=lambda r: r["run_id"]):
        if r["valido"] != "1" or int(r["ripetizione"]) < 1:
            continue
        nome = per_chiave.get(chiave(r["versione"], r["carico"], r["guasto"], r["variante"]))
        if nome is None:
            anomalie.append(f"{r['run_id']}: valido ma fuori dalla matrice")
            continue
        posto = (nome, int(r["ripetizione"]))
        if posto in scelti:
            anomalie.append(f"{nome}, ripetizione {posto[1]}: due run validi, conta {r['run_id']} e non "
                            f"{scelti[posto]['run_id']}")
        scelti[posto] = r
    gruppi: dict[str, list[dict]] = {c["configurazione"]: [] for c in elenco}
    for (nome, _), r in scelti.items():
        gruppi[nome].append(r)
    return gruppi, anomalie


def riassunto(valori: list[float]) -> dict:
    """Mediana, primo e terzo quartile e intervallo interquartile; quartili vuoti con meno di due valori."""
    if not valori:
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
            valori = [float(r[colonna]) for r in run if r[colonna] != ""]
            righe.append({"gruppo": c["gruppo"], "configurazione": c["configurazione"], "grandezza": colonna,
                          "run": len(run), "valori": len(valori), **riassunto(valori)})
    return righe


def scrivi(righe: list[dict], uscita: Path) -> None:
    with open(uscita, "w", newline="", encoding="utf-8") as f:
        scrittore = csv.DictWriter(f, fieldnames=COLONNE)
        scrittore.writeheader()
        for r in righe:
            scrittore.writerow({k: "" if r[k] is None else round(r[k], 4) if isinstance(r[k], float) else r[k]
                                for k in COLONNE})


def cella(r: dict, cifre: int) -> str:
    """«4,31 [4,20–4,45]»; con meno valori che run, quanti sono («(8 su 10)»)."""
    if r["mediana"] is None:
        return "—"
    testo = numero(r["mediana"], cifre)
    if r["q1"] is not None:
        testo += f" [{numero(r['q1'], cifre)}–{numero(r['q3'], cifre)}]"
    return testo + (f" ({r['valori']} su {r['run']})" if r["valori"] < r["run"] else "")


def markdown(elenco: list[dict], righe: list[dict]) -> str:
    """Una tabella per gruppo della matrice, con le grandezze che nel gruppo hanno almeno un valore."""
    per_posto = {(r["configurazione"], r["grandezza"]): r for r in righe}
    massimo = max(c["ripetizioni"] for c in elenco)
    testo = ["## Risultati per configurazione", "",
             "Run validi della matrice. In ogni cella: mediana [primo quartile–terzo quartile]; tra parentesi quanti "
             "run hanno il valore, se non tutti. «—»: nessun valore."]
    for gruppo in dict.fromkeys(c["gruppo"] for c in elenco):
        nel_gruppo = [c for c in elenco if c["gruppo"] == gruppo]
        colonne = [(g, nome, cifre) for g, nome, cifre in GRANDEZZE
                   if any(per_posto[(c["configurazione"], g)]["valori"] for c in nel_gruppo)]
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
