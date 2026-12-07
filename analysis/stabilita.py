"""Dopo quanti secondi di carico il sistema è stabile, e se il riscaldamento basta (issue #132, D0027).

    python analysis/stabilita.py data/<ambiente> [altre cartelle]     cartelle di run, o cartelle che ne contengono

Per ogni run valido guarda il riscaldamento a finestre di `--finestra` secondi dalla prima richiesta (`carico_t0`) e le
confronta con le finestre del minuto di riferimento dello stesso run (i tempi sono quelli di `meta.json`,
`parametri_run`: prima di ogni guasto). In ogni finestra: mediana e 95° percentile della latenza del client (richieste
accettate) e del tempo end-to-end (ricezione → scrittura, db.csv). Una finestra è «come il riferimento» se:

  - nessuna richiesta è rifiutata;
  - le due mediane distano da quella del riferimento al più della tolleranza tra run di D0026 (10 %) e comunque 1 ms
    (JMeter misura in millisecondi interi: su una latenza di 6 ms il 10 % sarebbe meno di un millisecondo);
  - i due 95° percentili non superano il peggiore delle finestre del riferimento, con la stessa tolleranza.

Il run è stabile dal secondo in cui finisce l'ultima finestra del riscaldamento che non è come il riferimento (0 se lo
sono tutte). Esce con codice 1 se non c'è nessun run valido o un run non si legge.
"""

import argparse
import json
import statistics
import sys
from pathlib import Path

import fermo
import risultati
from capacita import percentile
from categorie import ErroreDati, esito_positivo, leggi_colonne, normalizza

RISOLUZIONE_S = 0.001  # JMeter scrive i tempi di risposta in millisecondi interi


def leggi_richieste(cartella: Path, t0: float) -> list[tuple[float, bool, float, float | None]]:
    """(secondi dalla prima richiesta, accettata, latenza del client, tempo end-to-end o None se l'ordine non è salvato)."""
    end_to_end = {normalizza(r["id"]): fermo.istante(r["ts_scrittura"], "db.csv, ts_scrittura")
                  - fermo.istante(r["ts_ricezione"], "db.csv, ts_ricezione")
                  for r in leggi_colonne(cartella / "db.csv", ["id", "ts_ricezione", "ts_scrittura"])}
    return [(fermo.istante(r["ts_invio"], "client.csv, ts_invio") - t0, esito_positivo(r["esito"]),
             fermo.durata(r["tempo_risposta_s"]), end_to_end.get(normalizza(r["id"])))
            for r in leggi_colonne(cartella / "client.csv", ["ts_invio", "id", "esito", "tempo_risposta_s"])]


def finestre(richieste: list, da: float, a: float, passo_s: float) -> list[dict]:
    """Mediana e 95° percentile di latenza ed end-to-end, finestra per finestra, tra `da` e `a` secondi."""
    uscita = []
    for k in range(int((a - da) / passo_s)):
        inizio = da + k * passo_s
        dentro = [r for r in richieste if inizio <= r[0] < inizio + passo_s]
        latenza = [r[2] for r in dentro if r[1]]
        e2e = [r[3] for r in dentro if r[3] is not None]
        if not latenza or not e2e:
            raise ErroreDati(f"nessuna richiesta salvata tra {inizio:g} e {inizio + passo_s:g} s")
        uscita.append({"fine_s": inizio + passo_s, "rifiutate": sum(not r[1] for r in dentro),
                       "latenza_mediana": statistics.median(latenza), "latenza_p95": percentile(latenza, 95),
                       "e2e_mediana": statistics.median(e2e), "e2e_p95": percentile(e2e, 95)})
    return uscita


def limite(valore: float, tolleranza_percentuale: float) -> float:
    return max(valore * tolleranza_percentuale / 100, RISOLUZIONE_S) + 1e-9


def come_il_riferimento(finestra: dict, mediane: dict, peggiori: dict, tolleranza: float) -> bool:
    return (finestra["rifiutate"] == 0
            and all(abs(finestra[c] - v) <= limite(v, tolleranza) for c, v in mediane.items())
            and all(finestra[c] - v <= limite(v, tolleranza) for c, v in peggiori.items()))


def stabile_dal_secondo(cartella: Path, meta: dict, passo_s: float, tolleranza_percentuale: float) -> dict:
    t0 = fermo.istante(meta.get("carico_t0"), "meta.json, carico_t0")
    run = meta["parametri_run"]
    inizio_rif = 60 * float(run["riscaldamento_min"])
    fine_rif = inizio_rif + 60 * float(run["riferimento_min"])
    richieste = leggi_richieste(cartella, t0)
    riferimento = finestre(richieste, inizio_rif, fine_rif, passo_s)
    nel_minuto = [r for r in richieste if inizio_rif <= r[0] < fine_rif]
    mediane = {"latenza_mediana": statistics.median(r[2] for r in nel_minuto if r[1]),
               "e2e_mediana": statistics.median(r[3] for r in nel_minuto if r[3] is not None)}
    peggiori = {c: max(f[c] for f in riferimento) for c in ("latenza_p95", "e2e_p95")}
    riscaldamento = finestre(richieste, 0, inizio_rif, passo_s)
    diverse = [f for f in riscaldamento if not come_il_riferimento(f, mediane, peggiori, tolleranza_percentuale)]
    return {"stabile_dal_s": diverse[-1]["fine_s"] if diverse else 0.0, "riscaldamento_s": inizio_rif,
            "prima": riscaldamento[0], "mediane": mediane, "peggiori": peggiori}


def cartelle_dei_run(percorsi: list[Path]) -> list[Path]:
    trovate = []
    for p in percorsi:
        trovate += [p] if (p / "meta.json").exists() else sorted(c.parent for c in p.glob("*/meta.json"))
    return trovate


def valido(meta: dict) -> bool:
    criteri = meta.get("criteri_di_validita")
    return meta.get("stato") == "completato" and isinstance(criteri, dict) and criteri.get("valido") is True


def main(argomenti: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("cartelle", nargs="+", type=Path)
    parser.add_argument("--finestra", type=float, default=5.0, help="secondi di ogni finestra (predefiniti: 5)")
    parser.add_argument("--tolleranza", type=float, default=None,
                        help="percentuale (predefinita: ripetibilita.tolleranza_mediane_percentuale)")
    a = parser.parse_args(argomenti)
    tolleranza = a.tolleranza
    if tolleranza is None:
        tolleranza = float(risultati.leggi_parametri()["ripetibilita"]["tolleranza_mediane_percentuale"])
    letti, errori = 0, 0
    print("run | carico | stabile dal s | prime richieste: latenza mediana/p95 (riferimento mediana/peggiore p95), "
          "end-to-end mediana/p95 (idem), ms")
    for cartella in cartelle_dei_run(a.cartelle):
        try:
            meta = json.loads((cartella / "meta.json").read_text(encoding="utf-8"))
            if not risultati.e_un_run(meta) or not valido(meta):
                continue
            r = stabile_dal_secondo(cartella, meta, a.finestra, tolleranza)
        except (ErroreDati, OSError, ValueError, KeyError, statistics.StatisticsError) as errore:
            print(f"{cartella.name}: non si legge: {errore}", file=sys.stderr)
            errori += 1
            continue
        letti += 1
        p, m, w = r["prima"], r["mediane"], r["peggiori"]
        ms = lambda x: f"{1000 * x:.0f}"
        print(f"{cartella.name} | {meta['carico']['nome']} | {r['stabile_dal_s']:g} di {r['riscaldamento_s']:g} | "
              f"{ms(p['latenza_mediana'])}/{ms(p['latenza_p95'])} ({ms(m['latenza_mediana'])}/{ms(w['latenza_p95'])}), "
              f"{ms(p['e2e_mediana'])}/{ms(p['e2e_p95'])} ({ms(m['e2e_mediana'])}/{ms(w['e2e_p95'])})")
    print(f"{letti} run validi letti" + (f", {errori} non leggibili" if errori else ""))
    return 1 if errori or not letti else 0


if __name__ == "__main__":
    sys.exit(main())
