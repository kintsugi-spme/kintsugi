"""Ripetibilità del banco di prova (issue #131, D0026): due run della stessa configurazione danno lo stesso risultato
entro la tolleranza di `ripetibilita` in config/parametri.yaml.

    python analysis/ripetibilita.py data/ripetibilita/<run-a> data/ripetibilita/<run-b>

I numeri sono quelli di risultati.csv (analysis/risultati.py), calcolati allo stesso modo:

    senza guasto    le mediane del minuto di riferimento: tempo end-to-end e latenza del client. La differenza relativa
                    |a − b| / media(a, b) deve stare entro `tolleranza_mediane_percentuale`.
    con un guasto   il fermo dell'accettazione e quello del completamento. La differenza |a − b| deve stare entro
                    `tolleranza_fermo_s` più le due incertezze di guasto.json (`incertezza_s`): ogni fermo può essere
                    più lungo del vero fino alla sua incertezza (harness/faults/arresto.py). Se un run torna disponibile
                    e l'altro no, i due run non sono ripetibili.

I due run devono avere la stessa versione, la stessa variante (worker di V3, sonde di F7), lo stesso carico e lo
stesso guasto, ed essere validi (stato `completato` e criteri di validità rispettati): un run scartato non dice nulla
sulla ripetibilità.

Stampa una tabella in Markdown, da copiare nel diario. Codici di uscita: 0 ripetibili, 1 non ripetibili,
2 non confrontabili (configurazioni diverse, un run non valido, dati che mancano).
"""

import argparse
import json
import sys
from pathlib import Path

import risultati
from categorie import ErroreDati

MEDIANE = ("mediana_end_to_end_s", "mediana_latenza_client_s")
FERMI = (("fermo_accettazione_s", "ripristinato_accettazione"), ("fermo_completamento_s", "ripristinato_completamento"))
NOMI = {"mediana_end_to_end_s": "mediana end-to-end (s)", "mediana_latenza_client_s": "mediana latenza del client (s)",
        "fermo_accettazione_s": "fermo dell'accettazione (s)", "fermo_completamento_s": "fermo del completamento (s)"}


class NonConfrontabili(Exception):
    """I due run non si possono confrontare: il messaggio dice perché."""


def leggi_run(cartella: Path, parametri: dict) -> tuple[dict, dict]:
    """meta.json e la riga di risultati.csv del run."""
    try:
        meta = json.loads((cartella / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as errore:
        raise NonConfrontabili(f"{cartella.name}: meta.json non si legge ({errore})") from None
    if not risultati.e_un_run(meta):
        raise NonConfrontabili(f"{cartella.name}: non è un run di harness/run/run.py")
    return meta, risultati.riga_del_run(cartella, meta, parametri)


def incertezza(cartella: Path) -> float:
    """`incertezza_s` di guasto.json: quanto il fermo misurato può superare quello vero."""
    try:
        valore = json.loads((cartella / "guasto.json").read_text(encoding="utf-8"))["incertezza_s"]
    except (OSError, ValueError, KeyError, TypeError) as errore:
        raise NonConfrontabili(f"{cartella.name}: guasto.json non ha incertezza_s ({errore})") from None
    if isinstance(valore, bool) or not isinstance(valore, (int, float)) or valore < 0:
        raise NonConfrontabili(f"{cartella.name}: incertezza_s di guasto.json non è un numero di secondi ({valore!r})")
    return float(valore)


def differenza_relativa(a: float, b: float) -> float:
    """|a − b| / media(a, b), in percentuale: non dipende da quale run viene prima."""
    media = (a + b) / 2
    return 0.0 if media == 0 else 100 * abs(a - b) / media


def confronta_mediane(ra: dict, rb: dict, tolleranza_percentuale: float) -> list[dict]:
    confronti = []
    for colonna in MEDIANE:
        a, b = ra[colonna], rb[colonna]
        if a is None or b is None:
            raise NonConfrontabili(f"{colonna}: manca in {ra['run_id'] if a is None else rb['run_id']}")
        differenza = differenza_relativa(a, b)
        confronti.append({"grandezza": colonna, "a": a, "b": b, "differenza": differenza, "unita": "%",
                          "limite": tolleranza_percentuale, "entro": differenza <= tolleranza_percentuale})
    return confronti


def confronta_fermi(ra: dict, rb: dict, incertezza_a: float, incertezza_b: float, tolleranza_s: float) -> list[dict]:
    confronti = []
    limite = tolleranza_s + incertezza_a + incertezza_b
    for colonna, ripristinato in FERMI:
        if ra[ripristinato] is None or rb[ripristinato] is None:
            if confronti and not all(c["entro"] for c in confronti):
                break  # già non ripetibili (es. un run senza ripristino: nessun ordine dopo il guasto, il completamento non si calcola)
            run_id = ra["run_id"] if ra[ripristinato] is None else rb["run_id"]
            raise NonConfrontabili(f"{colonna}: non si calcola in {run_id}")
        a, b = ra[colonna], rb[colonna]  # None se il run non torna disponibile
        if a is None or b is None:
            # entrambi senza ripristino: stesso esito; uno solo: il guasto ha avuto due esiti diversi
            confronti.append({"grandezza": colonna, "a": a, "b": b, "differenza": None, "unita": "s", "limite": limite,
                              "entro": a is None and b is None})
            continue
        differenza = abs(a - b)
        confronti.append({"grandezza": colonna, "a": a, "b": b, "differenza": differenza, "unita": "s", "limite": limite,
                          "entro": differenza <= limite})
    return confronti


def confronta(cartella_a: Path, cartella_b: Path, parametri: dict) -> dict:
    """Il confronto dei due run: {"a", "b", "guasto", "confronti", "ripetibili"}; NonConfrontabili se non si può."""
    if cartella_a.resolve() == cartella_b.resolve():
        raise NonConfrontabili("è lo stesso run due volte")
    (meta_a, ra), (meta_b, rb) = leggi_run(cartella_a, parametri), leggi_run(cartella_b, parametri)
    for chiave in ("versione", "variante", "carico", "guasto"):
        if ra[chiave] != rb[chiave]:
            raise NonConfrontabili(f"configurazioni diverse: {chiave} {ra[chiave] or 'nessuno'} e {rb[chiave] or 'nessuno'}")
    for r in (ra, rb):
        if not r["valido"]:
            raise NonConfrontabili(f"{r['run_id']} non è valido ({r['stato']}: {r['motivo'] or 'senza motivo'})")
    tolleranze = parametri["ripetibilita"]
    if ra["guasto"]:
        confronti = confronta_fermi(ra, rb, incertezza(cartella_a), incertezza(cartella_b),
                                    float(tolleranze["tolleranza_fermo_s"]))
    else:
        confronti = confronta_mediane(ra, rb, float(tolleranze["tolleranza_mediane_percentuale"]))
    return {"a": ra["run_id"], "b": rb["run_id"], "guasto": ra["guasto"], "confronti": confronti,
            "ripetibili": all(c["entro"] for c in confronti)}


def numero(x: float | None, cifre: int) -> str:
    return "—" if x is None else f"{x:.{cifre}f}".replace(".", ",")


def tabella(esito: dict) -> str:
    """Il confronto in Markdown, per il diario."""
    righe = [f"| Grandezza | {esito['a']} | {esito['b']} | Differenza | Tolleranza | Entro |", "|---|---|---|---|---|---|"]
    for c in esito["confronti"]:
        if c["unita"] == "%":
            differenza, limite = f"{numero(c['differenza'], 1)} %", f"{numero(c['limite'], 0)} %"
        else:
            differenza = "—" if c["differenza"] is None else f"{numero(c['differenza'], 3)} s"
            limite = f"{numero(c['limite'], 3)} s"
        cifre = 4 if c["grandezza"] in MEDIANE else 3
        righe.append(f"| {NOMI[c['grandezza']]} | {numero(c['a'], cifre)} | {numero(c['b'], cifre)} | {differenza} | "
                     f"{limite} | {'sì' if c['entro'] else 'no'} |")
    return "\n".join(righe)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("run_a", type=Path, help="la cartella del primo run")
    parser.add_argument("run_b", type=Path, help="la cartella del secondo run")
    a = parser.parse_args(argv)
    try:
        esito = confronta(a.run_a, a.run_b, risultati.leggi_parametri())
    except (NonConfrontabili, ErroreDati) as errore:
        print(f"non confrontabili: {errore}", file=sys.stderr)
        sys.exit(2)
    print(tabella(esito))
    print(f"\n{'ripetibili' if esito['ripetibili'] else 'NON ripetibili'} entro la tolleranza di config/parametri.yaml")
    sys.exit(0 if esito["ripetibili"] else 1)


if __name__ == "__main__":
    main()
