"""A che punto è la campagna (issue #169): run validi per configurazione, run scartati e confronto dei run di controllo.

    make -C deploy/k8s stato-campagna                              # data/campagna/
    python harness/campagna/stato_campagna.py --ambiente <nome>    # data/<nome>/

Legge `campagna.json` e le cartelle dei run di controllo: non lancia run, non scrive nulla e non guarda il commit, quindi
si usa da `main` anche se i blocchi partono dal commit della campagna. Il piano è quello salvato nel file, non la
`matrice` di oggi. Si lancia tra un blocco e l'altro: legge file e fa conti, e durante un run toglierebbe CPU alla misura.

Stampa in Markdown, da copiare nel diario:

  1. per ogni configurazione i run validi su quelli attesi. Un run rifatto conta una volta sola, perché lo identifica il
     suo numero `n`; un run tagliato (D0025: tolto dalla coda e annotato in `tagliati`) non è più atteso;
  2. i tentativi scartati, con il motivo; «conta» dice se vale per il limite di `campagna.tentativi_massimi`;
  3. i run di controllo validi, ognuno confrontato con il primo (analysis/ripetibilita.py, D0026) e con il precedente.

Codici di uscita: 0 niente da guardare; 1 un run di controllo è fuori tolleranza o non si può confrontare, oppure
`tagliati` non corrisponde ai run che mancano dalla coda o non ha il formato di D0025 (una lista di {n, data, motivo},
con la data scritta AAAA-MM-GG);
2 `campagna.json` non si legge. I run ancora da fare non sono un'anomalia.
"""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import campagna

import ripetibilita  # noqa: E402  (analysis/, nel percorso grazie a harness/run/run.py)
from categorie import ErroreDati  # noqa: E402


def validi(stato: dict) -> set[int]:
    """I numeri `n` dei run della matrice con un tentativo valido (il run di controllo, n = 0, non è della matrice)."""
    return {e["n"] for e in stato["eseguiti"] if e["valido"] and e["n"]}


def mancanti(stato: dict) -> set[int]:
    """I run del piano senza un tentativo valido e fuori dalla coda: li ha tolti qualcuno a mano."""
    return {r["n"] for r in stato["piano"]} - validi(stato) - set(stato["coda"])


def data_valida(testo) -> bool:
    """Un giorno che esiste, scritto AAAA-MM-GG come chiede D0025 (fromisoformat da solo accetta anche 20261214)."""
    try:
        return date.fromisoformat(testo).isoformat() == testo
    except (TypeError, ValueError):
        return False


def annotati(stato: dict) -> tuple[list[dict], bool]:
    """Le voci di `tagliati` nel formato di D0025, {n, data, motivo}, e se tutto il campo ha quel formato."""
    campo = stato.get("tagliati", [])
    if not isinstance(campo, list):
        return [], False
    voci = [v for v in campo if isinstance(v, dict) and type(v.get("n")) is int and data_valida(v.get("data"))
            and v.get("motivo")]
    return voci, len(voci) == len(campo)


def conta(stato: dict) -> list[dict]:
    """Una riga per configurazione, nell'ordine del piano: run del piano, validi, in coda, tagliati, mancanti
    (tolti dalla coda senza una voce in `tagliati`: restano attesi)."""
    fatti, coda = validi(stato), set(stato["coda"])
    scritti = {v["n"] for v in annotati(stato)[0]}
    righe: dict[str, dict] = {}
    for r in stato["piano"]:
        riga = righe.setdefault(r["configurazione"], {"configurazione": r["configurazione"], "piano": 0, "validi": 0,
                                                      "in_coda": 0, "tagliati": 0, "mancanti": 0})
        riga["piano"] += 1
        # un run appena riuscito resta in coda per un istante: conta come valido
        riga["validi" if r["n"] in fatti else "in_coda" if r["n"] in coda
             else "tagliati" if r["n"] in scritti else "mancanti"] += 1
    return list(righe.values())


def scartati(stato: dict) -> list[dict]:
    """I tentativi non validi, nell'ordine in cui sono stati fatti. `tentativo` e `conta` non valgono per il run di
    controllo: se non vale il blocco si ferma, e quello dopo ne fa un altro."""
    fatti = validi(stato)
    non_validi = [e for e in stato["eseguiti"] if not e["valido"]]
    quanti = {n: sum(e["n"] == n for e in non_validi) for n in {e["n"] for e in non_validi if e["n"]}}
    visti: dict[int, int] = {}
    righe = []
    for e in non_validi:
        riga = {k: e.get(k) for k in ("n", "configurazione", "ripetizione", "blocco", "run_id", "stato", "motivo")}
        if e["n"]:
            visti[e["n"]] = visti.get(e["n"], 0) + 1
            esito = campagna.Esito(**{k: e.get(k) for k in campagna.Esito.__dataclass_fields__})
            riga |= {"tentativo": f"{visti[e['n']]} di {quanti[e['n']]}", "conta": campagna.da_ripetere(esito),
                     "poi_valido": e["n"] in fatti}
        else:
            riga |= {"tentativo": None, "conta": None, "poi_valido": None}
        righe.append(riga)
    return righe


def controlli(stato: dict, cartella: Path, parametri: dict) -> tuple[list[dict], list[dict]]:
    """I run di controllo validi, e il confronto di ognuno (dal secondo) con il primo, che decide se è in tolleranza, e
    con il precedente (`precedente`, per grandezza), che dice da dove viene uno scarto."""
    fatti = [e for e in stato["eseguiti"] if e["n"] == 0 and e["valido"]]
    confronti = []
    for prima, e in zip(fatti, fatti[1:]):
        riga = {"blocco": e["blocco"], "run_id": e["run_id"], "grandezze": [], "entro": False, "errore": "",
                "precedente": {}}
        try:
            esito = ripetibilita.confronta(cartella / fatti[0]["run_id"], cartella / e["run_id"], parametri)
        except (ripetibilita.NonConfrontabili, ErroreDati) as errore:
            riga["errore"] = str(errore)
        else:
            riga |= {"grandezze": esito["confronti"], "entro": esito["ripetibili"]}
        try:
            esito = ripetibilita.confronta(cartella / prima["run_id"], cartella / e["run_id"], parametri)
        except (ripetibilita.NonConfrontabili, ErroreDati):
            pass  # nella tabella resta «—»
        else:
            riga["precedente"] = {c["grandezza"]: c for c in esito["confronti"]}
        confronti.append(riga)
    return fatti, confronti


def numeri(insieme: set[int]) -> str:
    return ", ".join(str(n) for n in sorted(insieme))


def nome_del_run(r: dict) -> str:
    return f"{r['configurazione']}, rip. {r['ripetizione']}"


def cella(valore) -> str:
    """Un testo libero dentro una cella di una tabella Markdown."""
    return " ".join(str(valore or "—").split()).replace("|", "\\|")


def si_no(valore: bool | None) -> str:
    return "—" if valore is None else "sì" if valore else "no"


def differenza(c: dict) -> str:
    if c["differenza"] is None:
        return "—"
    return f"{ripetibilita.numero(c['differenza'], 1 if c['unita'] == '%' else 3)} {c['unita']}"


def rapporto(stato: dict, cartella: Path, parametri: dict) -> tuple[str, list[str]]:
    """Il testo da stampare e le anomalie da guardare."""
    anomalie = []
    righe = conta(stato)
    totale = {k: sum(r[k] for r in righe) for k in ("piano", "validi", "in_coda", "tagliati", "mancanti")}
    commit = (stato.get("commit") or {}).get("hash") or "sconosciuto"
    blocchi = stato["blocchi"]
    testo = ["## Stato della campagna", "",
             f"Seme {stato['seme']}, commit `{commit[:7]}`, blocchi lanciati: {len(blocchi)}."]
    if blocchi:
        testo.append(f"Ultimo blocco ({blocchi[-1]['blocco']}): {blocchi[-1]['motivo'] or 'in corso, o interrotto'}.")
    testo += ["", f"**Validi: {totale['validi']} su {totale['piano'] - totale['tagliati']} attesi** "
                  f"({totale['piano']} nel piano, {totale['tagliati']} tagliati); in coda: {totale['in_coda']}."
                  + (f" Mancanti senza nota: {totale['mancanti']}." if totale["mancanti"] else ""), "",
              "| Configurazione | Validi su attesi | Tagliati |", "|---|---|---|"]
    testo += [f"| {r['configurazione']} | {r['validi']} su {r['piano'] - r['tagliati']} | {r['tagliati']} |"
              for r in righe]
    voci, in_formato = annotati(stato)
    tolti, scritti = mancanti(stato), {v["n"] for v in voci}
    if not in_formato:
        anomalie.append("`tagliati` in campagna.json non ha il formato di D0025: una lista di {n, data, motivo}, "
                        "con la data AAAA-MM-GG")
    if tolti - scritti:
        anomalie.append(f"run mancanti dalla coda e non annotati in `tagliati` (D0025): n. {numeri(tolti - scritti)}")
    if scritti - tolti:
        anomalie.append("run annotati in `tagliati` ma non tolti (ancora in coda, già validi o fuori dal piano): "
                        f"n. {numeri(scritti - tolti)}")
    piano = {r["n"]: r for r in stato["piano"]}
    if voci:
        testo += ["", f"### Run annotati in `tagliati`: {len(voci)}", "", "| Run | Data | Motivo |", "|---|---|---|"]
        testo += [f"| {nome_del_run(piano[v['n']]) if v['n'] in piano else v['n']} | {cella(v['data'])} | "
                  f"{cella(v['motivo'])} |" for v in voci]

    persi = scartati(stato)
    testo += ["", f"### Tentativi scartati: {len(persi)}"]
    if persi:
        testo += ["", "| Run | Tentativo | Blocco | Cartella | Stato | Motivo | Conta | Poi valido |",
                  "|---|---|---|---|---|---|---|---|"]
        for s in persi:
            nome = nome_del_run(s) if s["n"] else "controllo"
            testo.append(f"| {nome} | {cella(s['tentativo'])} | {s['blocco']} | {cella(s['run_id'])} | "
                         f"{cella(s['stato'])} | {cella(s['motivo'])} | {si_no(s['conta'])} | {si_no(s['poi_valido'])} |")

    fatti, confronti = controlli(stato, cartella, parametri)
    testo += ["", f"### Run di controllo validi: {len(fatti)}", ""]
    if not confronti:
        testo.append("Il confronto parte dal secondo run di controllo valido.")
    else:
        testo += [f"Ognuno è confrontato con il primo, `{fatti[0]['run_id']}` (blocco {fatti[0]['blocco']}): «Entro» "
                  "guarda quel confronto. «Dal precedente» è lo scarto dal controllo valido prima: se un blocco è lontano "
                  "dal primo ma vicino al precedente, il dubbio è sul primo.", "",
                  "| Blocco | Run di controllo | Grandezza | Primo | Questo | Differenza | Entro | Dal precedente |",
                  "|---|---|---|---|---|---|---|---|"]
        for r in confronti:
            if r["errore"]:
                testo.append(f"| {r['blocco']} | {r['run_id']} | non confrontabile: {cella(r['errore'])} | — | — | — | no "
                             "| — |")
                anomalie.append(f"il run di controllo del blocco {r['blocco']} non si può confrontare")
                continue
            for c in r["grandezze"]:
                cifre = 4 if c["grandezza"] in ripetibilita.MEDIANE else 3
                p = r["precedente"].get(c["grandezza"])
                dal_precedente = "—" if p is None else differenza(p) + ("" if p["entro"] else " (fuori)")
                testo.append(f"| {r['blocco']} | {r['run_id']} | {ripetibilita.NOMI[c['grandezza']]} | "
                             f"{ripetibilita.numero(c['a'], cifre)} | {ripetibilita.numero(c['b'], cifre)} | "
                             f"{differenza(c)} | {si_no(c['entro'])} | {dal_precedente} |")
            if not r["entro"]:
                anomalie.append(f"il run di controllo del blocco {r['blocco']} è fuori tolleranza")

    if anomalie:
        testo += ["", "### Da guardare", ""] + [f"- {a}" for a in anomalie]
    return "\n".join(testo), anomalie


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ambiente", default="campagna", help="cartella di data/ (predefinita: campagna)")
    a = parser.parse_args(argv)
    cartella = campagna.RADICE / "data" / a.ambiente
    try:
        stato = json.loads((cartella / "campagna.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as errore:
        print(f"errore: {cartella / 'campagna.json'} non si legge ({errore})", file=sys.stderr)
        sys.exit(2)
    testo, anomalie = rapporto(stato, cartella, campagna.leggi_parametri())
    print(testo)
    sys.exit(1 if anomalie else 0)


if __name__ == "__main__":
    main()
