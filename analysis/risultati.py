"""Una riga per run in `risultati.csv` (issue #126): quello che serve all'analisi della campagna (fase F7).

    python analysis/risultati.py data/campagna               scrive data/campagna/risultati.csv
    python analysis/risultati.py data/campagna --uscita x.csv

Guarda le cartelle dei run (quelle con un `meta.json` di harness/run/run.py: versione, carico e ripetizione; le
scalate e gli svuotamenti delle misure di capacità no) e per ognuna scrive:

    run_id, versione, variante, guasto, carico,       da meta.json; ripetizione 0 = run di controllo (D0025); variante
    ripetizione                                       come nella matrice («1 worker», «10 worker»), vuota senza
    stato, valido, motivo                             valido: stato `completato` e `criteri_di_validita.valido`
    fermo_accettazione_s, fermo_completamento_s       dal guasto al ripristino, con le regole di analysis/fermo.py;
                                                      vuoti senza guasto o se il ripristino non c'è
    ripristinato_accettazione, _completamento         1 o 0 (0: il log finisce prima del ripristino); vuoti senza guasto
    ordini_inviati, ordini_falliti, ordini_persi,     le categorie di analysis/categorie.py (falliti: rifiutati e mai
    ordini_in_dead_letter, ordini_dopo_timeout,       salvati; dopo_timeout: rifiutati al client ma salvati) e gli
    duplicati                                         arrivi doppi
    mediana_end_to_end_s, mediana_latenza_client_s    nel minuto di riferimento (da `run.riscaldamento_min` a
                                                      `riscaldamento_min + riferimento_min` dalla prima richiesta, prima
                                                      del guasto, con i tempi del run: `parametri_run` di meta.json,
                                                      D0027): gli ordini inviati in quel minuto, end-to-end da
                                                      ricezione a scrittura (db.csv), latenza del client solo per le
                                                      richieste accettate (2xx: un 503 risponde subito e la abbasserebbe)
    worker_secondi_w2                                 solo W2: i worker pronti (kube_deployment_status_replicas_ready)
                                                      sommati nel tempo, dall'inizio del picco (carico.json: quello
                                                      davvero mandato) per `carichi.w2_finestra_costo_min` minuti
                                                      (prometheus.csv)
    coda_massima                                      solo V3 e V5 (le versioni con RabbitMQ): il massimo degli ordini
                                                      in attesa nella coda `ordini` (messages_ready in prometheus.csv,
                                                      come analysis/capacita.py) dall'inizio del carico in poi: prima
                                                      c'è la coda del run precedente che si svuota (l'esportazione
                                                      prende Prometheus da qualche minuto prima, harness/esporta)
    fuori_dal_service_dopo_s                          solo F7: secondi dal guasto a quando la copia bloccata è uscita
                                                      dal Service (guasto.json, scritto da harness/faults/arresto.py)
    promozione_vista_dopo_s                           solo F4 su V4a e V4s: secondi dal guasto a quando kubectl ha visto
                                                      lo standby promosso (guasto.json)

Un valore che non si può calcolare (file mancante, dati che non tornano) resta vuoto e il perché va in `problemi`.
Esce con codice 1 se un run valido ha un problema: va guardato prima di usare i numeri.
"""

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

import capacita
import fermo
from categorie import (COMPLETATO_DOPO_TIMEOUT, FALLITO, IN_DEAD_LETTER, PERSO, ErroreDati, classifica, esito_positivo,
                       leggi_colonne, normalizza)

COLONNE = ["run_id", "versione", "variante", "guasto", "carico", "ripetizione", "stato", "valido", "motivo",
           "fermo_accettazione_s", "ripristinato_accettazione", "fermo_completamento_s", "ripristinato_completamento",
           "ordini_inviati", "ordini_falliti", "ordini_persi", "ordini_in_dead_letter", "ordini_dopo_timeout", "duplicati",
           "mediana_end_to_end_s", "mediana_latenza_client_s", "worker_secondi_w2", "coda_massima", "fuori_dal_service_dopo_s",
           "promozione_vista_dopo_s", "problemi"]
WORKER_PRONTI = "kube_deployment_status_replicas_ready"
CON_CODA = {"V3", "V5"}  # le versioni con RabbitMQ: nelle altre la coda degli ordini non c'è
V4 = {"V4a", "V4s"}


def e_un_run(meta: dict) -> bool:
    """Le cartelle di run.py: hanno versione, carico e ripetizione (le misure di capacità no)."""
    return isinstance(meta, dict) and {"versione", "carico", "ripetizione"} <= meta.keys() and isinstance(meta["carico"], dict)


def istante_di(meta: dict, chiave: str) -> float | None:
    try:
        return fermo.istante(meta[chiave], f"meta.json, {chiave}")
    except (KeyError, ErroreDati):
        return None


def fermo_accettazione(cartella: Path, secondi: int, soglia: float) -> dict:
    """Fermo e ripristino dell'accettazione (client.csv, istante del guasto del computer), come fermo.py."""
    guasto = fermo.leggi_guasto(cartella)
    t_r = fermo.ripristino(fermo.leggi_richieste(cartella), guasto["ts_guasto"], secondi, soglia)
    return {"ripristinato_accettazione": int(t_r is not None),
            "fermo_accettazione_s": None if t_r is None else round(t_r - guasto["ts_guasto"], 3)}


def fermo_completamento(cartella: Path, secondi: int, soglia: float, limite_s: float) -> dict:
    """Fermo e ripristino del completamento (db.csv, istante del guasto del cluster), come fermo.py."""
    guasto = fermo.leggi_guasto(cartella)
    ordini = fermo.leggi_ordini(cartella, guasto["ts_nodo"] - guasto["ts_guasto"])
    fermo.controlla_ordini(ordini, guasto["ts_nodo"])
    t_c = fermo.ripristino(fermo.completamento(ordini, limite_s), guasto["ts_nodo"], secondi, soglia)
    return {"ripristinato_completamento": int(t_c is not None),
            "fermo_completamento_s": None if t_c is None else round(t_c - guasto["ts_nodo"], 3)}


def conteggi(cartella: Path) -> dict:
    righe, anomalie = classifica(cartella)
    if anomalie:
        raise ErroreDati(f"categorie: {len(anomalie)} anomalie (la prima: {anomalie[0]})")
    quanti = {c: 0 for c in (FALLITO, PERSO, IN_DEAD_LETTER, COMPLETATO_DOPO_TIMEOUT)}
    for r in righe:
        if r["categoria"] in quanti:
            quanti[r["categoria"]] += 1
    return {"ordini_inviati": len(righe), "ordini_falliti": quanti[FALLITO], "ordini_persi": quanti[PERSO],
            "ordini_in_dead_letter": quanti[IN_DEAD_LETTER], "ordini_dopo_timeout": quanti[COMPLETATO_DOPO_TIMEOUT],
            "duplicati": sum(r["duplicati"] for r in righe)}


def mediane_di_riferimento(cartella: Path, t0: float, run: dict) -> dict:
    """End-to-end e latenza del client degli ordini inviati nel minuto di riferimento (istanti del client)."""
    da = t0 + 60 * float(run["riscaldamento_min"])
    a = da + 60 * float(run["riferimento_min"])
    nel_minuto = {}
    latenze = []
    for r in leggi_colonne(cartella / "client.csv", ["ts_invio", "id", "esito", "tempo_risposta_s"]):
        if da <= fermo.istante(r["ts_invio"], "client.csv, ts_invio") < a:
            nel_minuto[normalizza(r["id"])] = r
            if esito_positivo(r["esito"]):
                latenze.append(fermo.durata(r["tempo_risposta_s"]))
    end_to_end = [fermo.istante(r["ts_scrittura"], "db.csv, ts_scrittura") - fermo.istante(r["ts_ricezione"], "db.csv, ts_ricezione")
                  for r in leggi_colonne(cartella / "db.csv", ["id", "ts_ricezione", "ts_scrittura"]) if normalizza(r["id"]) in nel_minuto]
    if not nel_minuto:
        raise ErroreDati("nessuna richiesta nel minuto di riferimento")
    return {"mediana_end_to_end_s": round(statistics.median(end_to_end), 4) if end_to_end else None,
            "mediana_latenza_client_s": round(statistics.median(latenze), 4) if latenze else None}


def integrale(punti: list[tuple[float, float]], da: float, a: float, passo_s: float) -> float:
    """Somma nel tempo di una serie a gradini (ogni valore vale fino al campione dopo) tra `da` e `a`. I campioni devono
    coprire l'intervallo, con al più un passo di Prometheus mancante ai due capi."""
    if not punti or punti[0][0] > da + passo_s or punti[-1][0] < a - passo_s:
        raise ErroreDati(f"prometheus.csv non copre la finestra del costo ({len(punti)} campioni)")
    totale = 0.0
    for (t, v), (t_dopo, _) in zip(punti, [*punti[1:], (max(a, punti[-1][0]), None)]):
        inizio, fine = max(t, da), min(t_dopo, a)
        if fine > inizio:
            totale += v * (fine - inizio)
    if punti[0][0] > da:  # prima del primo campione vale il primo valore (al più un passo)
        totale += punti[0][1] * (punti[0][0] - da)
    return totale


def inizio_picco_s(cartella: Path, carichi: dict) -> float:
    """Il secondo del carico in cui il picco di W2 è partito: da carico.json, quello che JMeter ha davvero mandato (il
    parametro di oggi può essere diverso da quello del run). Senza il file vale il parametro."""
    percorso = cartella / "carico.json"
    if not percorso.exists():
        return 60 * float(carichi["w2_inizio_picco_minuto"])
    tratti = json.loads(percorso.read_text(encoding="utf-8"))["tratti"]
    if len(tratti) < 2:
        raise ErroreDati(f"carico.json: {len(tratti)} tratti, W2 ne ha tre")
    return float(tratti[1]["inizio_s"])


def worker_pronti(cartella: Path) -> list[tuple[float, float]]:
    """La serie (istante, copie pronte) del Deployment worker in `prometheus.csv`. Ne serve una sola: nessuna o più
    di una (per esempio dopo un riavvio di kube-state-metrics) sono un errore che dice quante sono."""
    pronti = [punti for (metrica, testo), punti in capacita.leggi_prometheus(cartella).items()
              if metrica == WORKER_PRONTI and capacita.etichette(testo).get("deployment") == "worker"]
    if len(pronti) != 1:
        raise ErroreDati(f"prometheus.csv: {len(pronti)} serie di {WORKER_PRONTI} per il deployment worker, ne serve una")
    return pronti[0]


def worker_secondi(cartella: Path, t0: float, carichi: dict, passo_s: float) -> float:
    pronti = worker_pronti(cartella)
    da = t0 + inizio_picco_s(cartella, carichi)
    return round(integrale(pronti, da, da + 60 * float(carichi["w2_finestra_costo_min"]), passo_s), 1)


def coda_massima(cartella: Path, t0: float | None) -> dict:
    """Il massimo degli ordini in attesa nella coda `ordini` nei campioni di `prometheus.csv` da `t0` in poi: quelli di
    prima sono del run precedente che si svuota."""
    if t0 is None:
        raise ErroreDati("meta.json non ha carico_t0")
    valori = [v for (metrica, testo), punti in capacita.leggi_prometheus(cartella).items()
              if metrica.endswith("messages_ready") and capacita.etichette(testo).get("queue") == capacita.CODA_DEGLI_ORDINI
              for istante, v in punti if istante >= t0]
    if not valori:
        raise ErroreDati(f"prometheus.csv manca o non ha messages_ready della coda {capacita.CODA_DEGLI_ORDINI} "
                         "dall'inizio del carico")
    massimo = max(valori)
    return {"coda_massima": int(massimo) if massimo.is_integer() else massimo}


def dal_guasto(cartella: Path, chiave: str) -> dict:
    """Un numero di `guasto.json` (secondi dal guasto) così com'è; se manca, il guasto non è arrivato fin lì."""
    guasto = json.loads((cartella / "guasto.json").read_text(encoding="utf-8"))
    valore = guasto.get(chiave)
    if isinstance(valore, bool) or not isinstance(valore, (int, float)):
        raise ErroreDati(f"guasto.json non ha {chiave}" + (f" ({guasto['errore']})" if guasto.get("errore") else ""))
    return {chiave: valore}


def riga_del_run(cartella: Path, meta: dict, parametri: dict) -> dict:
    criteri = meta.get("criteri_di_validita")
    valido = meta.get("stato") == "completato" and isinstance(criteri, dict) and criteri.get("valido") is True
    motivo = meta.get("motivo") or ("; ".join(criteri.get("motivi") or []) if isinstance(criteri, dict) else None)
    riga = dict.fromkeys(COLONNE)
    riga |= {"run_id": cartella.name, "versione": meta["versione"], "variante": meta.get("variante") or "",
             "guasto": meta.get("guasto") or "",
             "carico": meta["carico"].get("nome"), "ripetizione": meta["ripetizione"], "stato": meta.get("stato"),
             "valido": int(valido), "motivo": motivo or ""}
    problemi = []
    t0 = istante_di(meta, "carico_t0")
    tempi, run = parametri["tempi"], parametri["run"]
    struttura = {**run, **(meta.get("parametri_run") or {})}  # riscaldamento e riferimento di allora, non di oggi (D0027)

    def prova(cosa: str, calcolo) -> None:
        try:
            riga.update(calcolo())
        except (ErroreDati, OSError, ValueError, KeyError, statistics.StatisticsError) as errore:
            problemi.append(f"{cosa}: {errore}")

    if meta.get("guasto"):
        secondi, soglia = int(run["ripristino_secondi_consecutivi"]), float(tempi["soglia_secondo_disponibile_percentuale"])
        prova("fermo dell'accettazione", lambda: fermo_accettazione(cartella, secondi, soglia))
        prova("fermo del completamento", lambda: fermo_completamento(cartella, secondi, soglia, float(tempi["limite_completamento_s"])))
    if meta.get("guasto") == "F7":
        prova("uscita dal Service", lambda: dal_guasto(cartella, "fuori_dal_service_dopo_s"))
    if meta.get("guasto") == "F4" and meta["versione"] in V4:
        prova("promozione", lambda: dal_guasto(cartella, "promozione_vista_dopo_s"))
    prova("categorie", lambda: conteggi(cartella))
    if meta["versione"] in CON_CODA:
        prova("coda massima", lambda: coda_massima(cartella, t0))
    if t0 is None:
        problemi.append("mediane: meta.json non ha carico_t0")
    else:
        prova("mediane", lambda: mediane_di_riferimento(cartella, t0, struttura))
        if riga["carico"] == "W2":
            prova("worker", lambda: {"worker_secondi_w2": worker_secondi(
                cartella, t0, parametri["carichi"], float(parametri["osservabilita"]["intervallo_raccolta_s"]))})
    riga["problemi"] = "; ".join(problemi)
    return riga


def raccogli(cartella_dati: Path, parametri: dict) -> list[dict]:
    righe = []
    for cartella in sorted(p for p in cartella_dati.iterdir() if p.is_dir()):
        try:
            meta = json.loads((cartella / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if e_un_run(meta):
            righe.append(riga_del_run(cartella, meta, parametri))
    return righe


def scrivi(righe: list[dict], uscita: Path) -> None:
    with open(uscita, "w", newline="", encoding="utf-8") as f:
        scrittore = csv.DictWriter(f, fieldnames=COLONNE)
        scrittore.writeheader()
        for r in righe:
            scrittore.writerow({c: "" if r.get(c) is None else r.get(c) for c in COLONNE})


def leggi_parametri() -> dict:
    try:
        import yaml
    except ImportError:
        sys.exit("serve PyYAML per leggere config/parametri.yaml: pip install pyyaml")
    with open(Path(__file__).resolve().parents[1] / "config" / "parametri.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("cartella", type=Path, help="la cartella dei run (data/<ambiente>)")
    parser.add_argument("--uscita", type=Path, default=None, help="predefinito: risultati.csv nella cartella")
    a = parser.parse_args(argv)
    if not a.cartella.is_dir():
        sys.exit(f"errore: {a.cartella} non è una cartella")
    righe = raccogli(a.cartella, leggi_parametri())
    uscita = a.uscita or a.cartella / "risultati.csv"
    scrivi(righe, uscita)
    validi = [r for r in righe if r["valido"]]
    print(f"{len(righe)} run, {len(validi)} validi; una riga per run in {uscita}")
    da_guardare = [r for r in validi if r["problemi"]]
    for r in da_guardare:
        print(f"ATTENZIONE {r['run_id']} è valido ma: {r['problemi']}", file=sys.stderr)
    sys.exit(1 if da_guardare else 0)


if __name__ == "__main__":
    main()
