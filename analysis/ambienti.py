"""Il confronto tra la campagna locale e le sessioni AWS, per RQ6 (issue #206): quali risultati locali si ripetono su AWS?

    python analysis/ambienti.py data/campagna data/aws

Legge le due cartelle (`risultati.csv` di analysis/risultati.py e le cartelle dei run) e stampa tre tabelle in Markdown:

1. **Differenze tra gli ambienti.** Le righe «scritte» (bilanciatore, dischi, rete) sono quelle di deploy/aws/README.md;
   le altre si leggono dai run validi: macchina e nodi da meta.json, CPU da host.csv e nodi.csv, orologi da guasto.json.
2. **Risultati** delle configurazioni ripetute su AWS (`aws.configurazioni` in config/parametri.yaml): mediana [primo–terzo
   quartile] nei due ambienti, con lo stesso calcolo (analysis/configurazioni.py). «Separati» dice se i due intervalli
   interquartili non si toccano: è una descrizione, non un test statistico. Le grandezze a zero in tutti i run di
   entrambi gli ambienti non hanno una riga; gli ordini persi si contano a parte, run per run.
3. **F1 su AWS, passo per passo** (alb.csv): dopo quanto dal guasto Kubernetes segna la copia non pronta, dopo quanto l'ALB
   smette di mandarle richieste, quando parte l'ultima richiesta fallita. Se l'ALB la toglie con motivo
   `Target.DeregistrationInProgress` è stato il controller, avvisato da Kubernetes; con un altro motivo sono stati i suoi
   controlli di salute. Gli istanti sono tutti della macchina di JMeter; alb.csv guarda l'ALB una volta al secondo, quindi
   il suo istante può essere in ritardo fino a circa 1 s.

In fondo, i due punti della previsione di RQ6 (capitolo «Previsioni») con i numeri per rispondere.
Codici di uscita: 0 tutto completo; 1 mancano run o ci sono anomalie, elencate sullo standard error (le tabelle si stampano
lo stesso: normale a sessioni in corso); 2 i dati non si leggono.
"""

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

import configurazioni
import risultati
from categorie import ErroreDati, esito_positivo, leggi_colonne
from fermo import istante
from ripetibilita import numero

TOLTA_DAL_CONTROLLER = "Target.DeregistrationInProgress"
# Le differenze che non si misurano nei run (deploy/aws/README.md, sezione «Differenze»).
SCRITTE = (("Copie dell'API", "di preferenza tutte sul nodo `calcolo`", "una per zona, una anche sul nodo `dati`"),
           ("Ingresso", "porta del computer, verso il Service di Kubernetes", "bilanciatore ALB, direttamente verso i pod"),
           ("Copia pronta", "quando risponde `/readyz`", "quando risponde `/readyz` e anche l'ALB la considera pronta"),
           ("Dischi", "del computer", "di rete (EBS `gp3`), nella zona di `dati`"),
           ("Rete tra i nodi", "dentro lo stesso computer", "tra macchine, anche in zone diverse"),
           ("Generatore di carico", "sullo stesso computer del cluster", "su una macchina riservata, nella stessa rete"))


def elenco_aws(parametri: dict) -> list[dict]:
    aws = parametri["aws"]
    return [{"gruppo": "AWS", "configurazione": c, "ripetizioni": int(aws["aws_giri"]),
             "chiave": configurazioni.chiave_della_configurazione(c)} for c in aws["configurazioni"]]


def elenco_locale(parametri: dict, aws: list[dict]) -> list[dict]:
    """Le stesse configurazioni nella matrice locale, con il nome che hanno su AWS («W2 V3 3 worker» è «W2 V3»)."""
    locali = {c["chiave"]: c for c in configurazioni.configurazioni(parametri["matrice"])}
    return [c | {"ripetizioni": locali[c["chiave"]]["ripetizioni"]} for c in aws]


def leggi_ambiente(cartella: Path, elenco: list[dict], solo_queste: bool) -> tuple[dict[str, list[dict]], list[str]]:
    """I run validi per configurazione e quello che non torna. In locale le altre configurazioni della matrice sono normali."""
    gruppi, anomalie = configurazioni.run_validi(configurazioni.leggi_risultati(cartella / "risultati.csv"), elenco)
    if not solo_queste:
        anomalie = [a for a in anomalie if not a.endswith("fuori dalla matrice")]
    return gruppi, [f"{cartella}: {a}" for a in anomalie + configurazioni.incomplete(elenco, gruppi)]


def leggi_json(percorso: Path) -> dict:
    try:
        return json.loads(percorso.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as errore:
        raise ErroreDati(f"{percorso} non si legge ({errore})") from None


def media_cpu(percorso: Path) -> dict[str, float]:
    """La CPU media per nodo (nodi.csv), o del solo computer (host.csv, senza la colonna `nodo`)."""
    valori: dict[str, list[float]] = {}
    with open(percorso, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["cpu_percentuale"]:
                valori.setdefault(r.get("nodo", ""), []).append(float(r["cpu_percentuale"]))
    return {n: statistics.fmean(v) for n, v in valori.items()}


def descrivi(cartella: Path, run_id: list[str]) -> dict[str, str]:
    """Le differenze che si leggono dai run: ogni valore diverso compare una volta sola."""
    macchine, nodi, generatore, piu_carico, scarti, incertezze = set(), set(), [], [], [], []
    for nome in run_id:
        run = cartella / nome
        meta = leggi_json(run / "meta.json")
        host = meta["host"]
        macchine.add(f"{host['cpu']}, {host['core']} CPU, {numero(host['memoria_gib'], 0)} GiB, {host['sistema'].split()[0]}")
        aws = (meta.get("aws") or {}).get("nodi")
        nodi.add(f"{len(aws)} macchine `{'`, `'.join(sorted({n['macchina'] for n in aws}))}` in {len({n['zona'] for n in aws})} zone"
                 if aws else "container sullo stesso computer (kind)")
        generatore += media_cpu(run / "host.csv").values()
        if (run / "nodi.csv").is_file():
            piu_carico.append(max(media_cpu(run / "nodi.csv").values()))
        if (run / "guasto.json").is_file():
            g = leggi_json(run / "guasto.json")
            scarti.append(abs(istante(g["ts_nodo"], "ts_nodo") - istante(g["ts_guasto"], "ts_guasto")) * 1000)
            incertezze.append(float(g["incertezza_s"]) * 1000)

    def mediana_e_massimo(valori: list[float], unita: str) -> str:
        return f"{numero(statistics.median(valori), 1)} (massimo {numero(max(valori), 1)}) {unita}" if valori else "—"

    return {"Macchina del generatore di carico": "; ".join(sorted(macchine)), "Nodi": "; ".join(sorted(nodi)),
            "CPU media di quella macchina durante un run": mediana_e_massimo(generatore, "%"),
            "CPU media del nodo più carico": mediana_e_massimo(piu_carico, "%"),
            "Distanza tra l'orologio del nodo e quello del generatore, al guasto": mediana_e_massimo(scarti, "ms"),
            "Incertezza dell'istante del guasto": mediana_e_massimo(incertezze, "ms")}


def separati(a: dict, b: dict) -> str:
    if a["q1"] is None or b["q1"] is None:
        return "—"
    return "sì" if a["q3"] < b["q1"] or b["q3"] < a["q1"] else "no"


def tabella_risultati(elenco: list[dict], locale: dict[str, list[dict]], aws: dict[str, list[dict]]) -> list[str]:
    righe_l, righe_a = (configurazioni.tabella(elenco, g) for g in (locale, aws))
    testo = ["| Configurazione | Grandezza | Locale | AWS | Separati |", "|---|---|---|---|---|"]
    formati = {g: (nome, cifre) for g, nome, cifre in configurazioni.GRANDEZZE}
    for a, b in zip(righe_l, righe_a, strict=True):
        nome, grandezza = a["configurazione"], a["grandezza"]
        valori = [v for r in locale[nome] + aws[nome] if (v := configurazioni.valore(r, grandezza)) is not None]
        fermati = (a["non_ripristinati"] or 0) + (b["non_ripristinati"] or 0)
        if grandezza == "ordini_persi" or not (any(valori) or fermati):
            continue
        titolo, cifre = formati[grandezza]
        testo.append(f"| {nome} | {titolo} | {configurazioni.cella(a, cifre)} | {configurazioni.cella(b, cifre)} | {separati(a, b)} |")
    return testo


def percorso_di_f1(run: Path) -> dict:
    """Che cosa succede alla copia colpita, in secondi dal guasto."""
    guasto = leggi_json(run / "guasto.json")
    zero, copia = istante(guasto["ts_guasto"], "guasto.json, ts_guasto"), guasto["bersagli"][0]["pod"]
    dopo = [(istante(r["ts"], "alb.csv, ts") - zero, r) for r in leggi_colonne(run / "alb.csv", ["ts", "fonte", "pod", "stato", "motivo"])
            if r["pod"] == copia]
    kubernetes = next((t for t, r in dopo if t >= 0 and r["fonte"] == "kubernetes" and r["stato"] == "non pronta"), None)
    alb, motivo = next(((t, r["motivo"]) for t, r in dopo if t >= 0 and r["fonte"] == "alb" and r["stato"] != "healthy"), (None, ""))
    falliti = [istante(r["ts_invio"], "client.csv, ts_invio") - zero
               for r in leggi_colonne(run / "client.csv", ["ts_invio", "esito"]) if not esito_positivo(r["esito"])]
    return {"kubernetes": kubernetes, "alb": alb, "controller": motivo == TOLTA_DAL_CONTROLLER, "ultima": max(falliti, default=None)}


def tabella_f1(cartella: Path, gruppi: dict[str, list[dict]]) -> list[str]:
    testo = ["| Configurazione | Run | Kubernetes la segna non pronta (s) | L'ALB smette di usarla (s) | Ultima richiesta fallita (s) "
             "| Tolta dal controller |", "|---|---|---|---|---|---|"]
    for nome, run in gruppi.items():
        if not nome.startswith("F1 ") or not run:
            continue
        passi = [percorso_di_f1(cartella / r["run_id"]) for r in run]
        celle = []
        for passo in ("kubernetes", "alb", "ultima"):
            valori = [p[passo] for p in passi if p[passo] is not None]
            r = configurazioni.riassunto(valori, len(passi)) | {"run": len(passi), "valori": len(valori), "non_ripristinati": 0}
            celle.append(configurazioni.cella(r, 2))
        testo.append(f"| {nome} | {len(passi)} | " + " | ".join(celle) + f" | {sum(p['controller'] for p in passi)} su {len(passi)} |")
    return testo


def previsione(locale: dict[str, list[dict]], aws: dict[str, list[dict]]) -> list[str]:
    """I due punti che la previsione di RQ6 dichiara prima delle misure (tag `m1`)."""
    def fermo(gruppi: dict) -> float | None:
        valori = [float(r["fermo_accettazione_s"]) for r in gruppi["F1 V2"] if r["fermo_accettazione_s"]]
        return statistics.median(valori) if valori else None

    def persi(gruppi: dict) -> tuple[int, int]:
        run = [r for nome, g in gruppi.items() if nome.split()[1] == "V3" for r in g]
        return sum(int(r["ordini_persi"]) for r in run), len(run)

    fl, fa, (pl, nl), (pa, na) = fermo(locale), fermo(aws), persi(locale), persi(aws)
    esito = "—" if fl is None or fa is None else "sì" if fa > fl else "no"
    return ["| Previsione | Locale | AWS | Confermata |", "|---|---|---|---|",
            f"| Il fermo di F1 su V2 è più lungo su AWS (mediana, s) | {numero(fl, 2)} | {numero(fa, 2)} | {esito} |",
            f"| Gli ordini persi in V3 restano zero (somma di tutti i run) | {pl} in {nl} run | {pa} in {na} run | "
            f"{'sì' if na and pl == pa == 0 else 'no' if na else '—'} |"]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("locale", type=Path, help="la cartella della campagna locale (data/campagna)")
    parser.add_argument("aws", type=Path, help="la cartella delle sessioni AWS (data/aws)")
    a = parser.parse_args(argv)
    parametri = risultati.leggi_parametri()
    in_aws = elenco_aws(parametri)
    in_locale = elenco_locale(parametri, in_aws)
    try:
        locale, anomalie = leggi_ambiente(a.locale, in_locale, solo_queste=False)
        aws, altre = leggi_ambiente(a.aws, in_aws, solo_queste=True)
        descritti = [descrivi(cartella, sorted(r["run_id"] for g in gruppi.values() for r in g))
                     for cartella, gruppi in ((a.locale, locale), (a.aws, aws))]
        f1 = tabella_f1(a.aws, aws)
    except (configurazioni.ErroreRisultati, ErroreDati, OSError, KeyError, ValueError) as errore:
        print(f"errore: {type(errore).__name__}: {errore}", file=sys.stderr)
        sys.exit(2)
    quanti = [sum(map(len, g.values())) for g in (locale, aws)]
    print("\n".join(["## Differenze tra gli ambienti", "", "| | Locale | AWS |", "|---|---|---|",
                     *(f"| {nome} | {descritti[0][nome]} | {descritti[1][nome]} |" for nome in descritti[0]),
                     *(f"| {nome} | {in_l} | {in_a} |" for nome, in_l, in_a in SCRITTE),
                     "", "## Risultati nei due ambienti", "",
                     f"Mediana [primo–terzo quartile]; {quanti[0]} run validi in locale, {quanti[1]} su AWS. «Separati»: i due "
                     "intervalli interquartili non si toccano. Dove manca una riga il valore è zero in tutti i run.", "",
                     *tabella_risultati(in_aws, locale, aws),
                     "", "## F1 su AWS, passo per passo", "", *f1, "", "## La previsione di RQ6", "", *previsione(locale, aws)]))
    for anomalia in anomalie + altre:
        print(f"ATTENZIONE {anomalia}", file=sys.stderr)
    sys.exit(1 if anomalie + altre else 0)


if __name__ == "__main__":
    main()
