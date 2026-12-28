"""La prova generale su AWS è passata? (#204, report/piano-sessioni-aws.md, «Quando si parte e quando ci si ferma»)

    python harness/campagna/prova_generale.py data/aws-prova

Legge un giro completo già analizzato e controlla:

  1. un run valido per ognuna delle configurazioni di `aws.configurazioni`, con gli stessi file di un run locale;
  2. il ritmo inviato entro la tolleranza (il criterio `ritmo` di analysis/validita.py);
  3. nessun ordine fallito nei run senza guasti;
  4. CPU media di ogni nodo sotto capacita.soglia_cpu_computer_percentuale durante il carico;
  5. nei run con un guasto, istante con la sua incertezza, scarto degli orologi e stato delle copie nell'ALB.

Esce con codice 1 se un punto non passa: ci si ferma e si decide insieme prima di misurare. Serve PyYAML.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

import campagna

FILE_SEMPRE = ("meta.json", "client.csv", "carico.json", "jmeter.jtl", "db.csv", "falliti.csv", "duplicati.csv", "events.csv",
               "prometheus.csv", "categorie.csv", "esportazione.json", "ritmo.txt", "validita.txt", "host.csv", "riposo.csv",
               "nodi.csv", "orologi.json")
FILE_GUASTO = ("guasto.json", "fermo.txt", "alb.csv")


def configurazione(meta: dict) -> str:
    """Come la scrive config/parametri.yaml: «F1 V2» o «W2 V3»."""
    return f"{meta.get('guasto') or meta['carico']['nome']} {meta['versione']}"


def problemi_del_run(cartella: Path, meta: dict, riga: dict, soglia_cpu: float) -> list[str]:
    """Quello che non va in un run valido."""
    guasto = meta.get("guasto")
    problemi = [f"manca {f}" for f in (*FILE_SEMPRE, *(FILE_GUASTO if guasto else ())) if not (cartella / f).is_file()]
    ritmo = ((meta.get("criteri_di_validita") or {}).get("criteri") or {}).get("ritmo") or {}
    if ritmo.get("valido") is not True:
        problemi.append(f"ritmo: {ritmo.get('dettaglio', 'non controllato')}")
    if not guasto and riga.get("ordini_falliti") != "0":
        problemi.append(f"ordini falliti senza guasti: {riga.get('ordini_falliti') or 'non si sa'}")
    aws = meta.get("aws") or {}
    if not aws.get("cpu_nodi"):
        problemi.append("la CPU dei nodi non c'è")
    for nodo, cpu in (aws.get("cpu_nodi") or {}).items():
        if cpu["cpu_media"] >= soglia_cpu:
            problemi.append(f"CPU media di {nodo} {cpu['cpu_media']:g} %, soglia {soglia_cpu:g} %")
    orologi = aws.get("orologi") or {}
    for quando in ("inizio", "fine"):
        letti = orologi.get(quando) or {}
        if not letti or any("scarto_s" not in o for o in letti.values()):
            problemi.append(f"scarto degli orologi non misurato ({quando})")
    if guasto and (cartella / "guasto.json").is_file():
        dati = json.loads((cartella / "guasto.json").read_text(encoding="utf-8"))
        problemi += [f"guasto.json senza {k}" for k in ("ts_guasto", "incertezza_s") if dati.get(k) is None]
    if guasto and (cartella / "alb.csv").is_file():
        with open(cartella / "alb.csv", newline="", encoding="utf-8") as f:
            if not any(r["fonte"] == "alb" for r in csv.DictReader(f)):
                problemi.append("alb.csv non ha lo stato delle copie nell'ALB")
    return problemi


def verifica(dati: Path, parametri: dict) -> tuple[bool, list[str]]:
    with open(dati / "risultati.csv", newline="", encoding="utf-8") as f:
        righe = {r["run_id"]: r for r in csv.DictReader(f)}
    soglia = float(parametri["capacita"]["soglia_cpu_computer_percentuale"])
    validi: dict[str, tuple[Path, dict]] = {}
    for run_id, riga in sorted(righe.items()):
        meta = json.loads((dati / run_id / "meta.json").read_text(encoding="utf-8"))
        if riga["valido"] == "1" and meta["ripetizione"] != 0:
            validi[configurazione(meta)] = (dati / run_id, meta)
    passa, testo = True, []
    for c in parametri["aws"]["configurazioni"]:
        if c not in validi:
            passa, _ = False, testo.append(f"NO  {c}: nessun run valido")
            continue
        cartella, meta = validi[c]
        problemi = problemi_del_run(cartella, meta, righe[cartella.name], soglia)
        cpu = max((x["cpu_media"] for x in (meta.get("aws") or {}).get("cpu_nodi", {}).values()), default=0)
        steal = max((x["steal_media"] for x in (meta.get("aws") or {}).get("cpu_nodi", {}).values()), default=0)
        testo.append(f"{'NO' if problemi else 'sì'}  {c}: {cartella.name}, CPU media del nodo più carico {cpu:g} %, tolta da AWS {steal:g} %"
                     + "".join(f"\n      {p}" for p in problemi))
        passa = passa and not problemi
    return passa, testo


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("dati", type=Path, help="la cartella della prova generale, di solito data/aws-prova")
    a = parser.parse_args()
    if not (a.dati / "risultati.csv").is_file():
        sys.exit(f"errore: {a.dati / 'risultati.csv'} non c'è: prima analysis/risultati.py")
    passa, testo = verifica(a.dati, campagna.leggi_parametri())
    print("\n".join(testo))
    print("prova generale passata" if passa else "prova generale NON passata: ci si ferma e si decide insieme")
    sys.exit(0 if passa else 1)


if __name__ == "__main__":
    main()
