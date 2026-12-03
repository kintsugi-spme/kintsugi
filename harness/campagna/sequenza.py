"""La sequenza di ripetibilità su V2 sotto W1 (issue #131, D0026).

    python harness/campagna/sequenza.py                      ricrea V2 (make v2) e fa i cinque run in data/ripetibilita
    python harness/campagna/sequenza.py --ambiente prova     in un'altra cartella di data/

I cinque run, uno dopo l'altro, ognuno con il reset di harness/run/run.py:

    1  W1 V2   senza guasti
    2  F1 V2   arresto di una copia dell'API
    3  W1 V2   senza guasti
    4  F1 V2
    5  F1 V2

Poi due confronti con analysis/ripetibilita.py: il run 1 con il 3 (le mediane: il run con guasto in mezzo non lascia
tracce, è il compito del reset) e il 4 con il 5 (il fermo). Stampa le due tabelle, da copiare nel diario.

La sequenza si ferma al primo run che non vale: i run vanno uno dopo l'altro, quindi si rifà tutta, dopo aver guardato
la cartella del run e sistemato la causa. La cartella predefinita è data/ripetibilita, non data/campagna: questi run non sono della campagna
e non devono finire nel suo risultati.csv.

Codici di uscita: 0 ripetibili in entrambi i confronti; 1 almeno un confronto fuori tolleranza; 2 sequenza interrotta
o confronto impossibile.
"""

import argparse
import sys
from collections.abc import Callable

import campagna
from campagna import ErroreCampagna, Esecutore, RunDelPiano

import ripetibilita  # noqa: E402  (analysis/, nel percorso grazie a harness/run/run.py)
from categorie import ErroreDati  # noqa: E402

SEQUENZA = ("W1 V2", "F1 V2", "W1 V2", "F1 V2", "F1 V2")
CONFRONTI = ((1, 3, "senza guasti, prima e dopo un run con guasto F1: le mediane"),
             (4, 5, "due run con guasto F1: il fermo"))


def run_della_sequenza() -> list[RunDelPiano]:
    """I cinque run; la ripetizione conta i run della stessa configurazione (W1 V2 r1 e r2, F1 V2 r1, r2 e r3)."""
    run, quanti = [], {}
    for n, configurazione in enumerate(SEQUENZA, 1):
        quanti[configurazione] = quanti.get(configurazione, 0) + 1
        versione, carico, guasto, variante = campagna.leggi_configurazione(configurazione)
        run.append(RunDelPiano(n, "ripetibilità", configurazione, quanti[configurazione], versione, carico, guasto, variante))
    return run


def lancia(esecutore: Esecutore, parametri: dict, stampa: Callable[[str], None] = print) -> dict[int, str] | None:
    """Ricrea V2 e lancia i cinque run: {n: run-id}, o None se un run non vale (la sequenza si interrompe lì)."""
    run = run_della_sequenza()
    for r in run:
        motivo = campagna.perche_non_si_lancia(r, parametri)
        if motivo:
            raise ErroreCampagna(f"il run n. {r.n} «{r.configurazione}» non si può lanciare: {motivo}")
    esecutore.accendi(run[0].versione)
    fatti = {}
    for r in run:
        esito = esecutore.esegui(r)
        if not esito.valido:
            stampa(f"sequenza interrotta al run n. {r.n} «{r.configurazione}»: {esito.run_id or 'nessuna cartella'} non vale "
                   f"({esito.stato}, codice {esito.codice}: {esito.motivo}). Si guarda la cartella, si sistema la causa "
                   "e si rifà tutta la sequenza.")
            return None
        fatti[r.n] = esito.run_id
    return fatti


def confronta_coppie(fatti: dict[int, str], confronta: Callable[[str, str], dict],
                     stampa: Callable[[str], None] = print) -> int:
    """I due confronti di CONFRONTI, con le tabelle: 0 ripetibili, 1 almeno uno fuori tolleranza, 2 non confrontabili."""
    codice = 0
    for i, j, cosa in CONFRONTI:
        try:
            risultato = confronta(fatti[i], fatti[j])
        except (ripetibilita.NonConfrontabili, ErroreDati) as errore:
            stampa(f"\nRun {i} e {j} ({cosa}): non confrontabili, {errore}")
            codice = 2
            continue
        stampa(f"\nRun {i} e {j}, {cosa}: {'ripetibili' if risultato['ripetibili'] else 'NON ripetibili'}\n\n"
               f"{ripetibilita.tabella(risultato)}")
        if not risultato["ripetibili"]:
            codice = max(codice, 1)
    return codice


def esegui_sequenza(esecutore: Esecutore, confronta: Callable[[str, str], dict], parametri: dict,
                    stampa: Callable[[str], None] = print) -> int:
    """Lancia i cinque run e confronta; `confronta(run_id_a, run_id_b)` è analysis/ripetibilita.confronta."""
    fatti = lancia(esecutore, parametri, stampa)
    return 2 if fatti is None else confronta_coppie(fatti, confronta, stampa)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ambiente", default="ripetibilita", help="cartella di data/ (predefinita: ripetibilita)")
    a = parser.parse_args()
    parametri = campagna.leggi_parametri()
    esecutore = campagna.EsecutoreReale(parametri, a.ambiente)

    def confronta(run_a: str, run_b: str) -> dict:
        return ripetibilita.confronta(esecutore.cartella_dati / run_a, esecutore.cartella_dati / run_b, parametri)

    try:
        codice = esegui_sequenza(esecutore, confronta, parametri)
    except ErroreCampagna as errore:
        sys.exit(f"errore: {errore}")
    sys.exit(codice)


if __name__ == "__main__":
    main()
