"""La capacità di k worker di V3, con una coda piena che si svuota (issue #128, decisione D0023).

    python harness/capacita/svuotamento.py --lavoratori 1
    python harness/capacita/svuotamento.py --lavoratori 10 --ambiente locale

V3 deve essere già accesa e appena creata (`make -C deploy/k8s togli`, poi `make v3`): database e coda vuoti, nessun
pod riavviato. Lo script lo controlla e non parte se non è così. Poi, in `data/<ambiente>/svuotamento-V3-<k>w-<data>/`:

  1. controlla il Mac (come la scalata: nessun risparmio energetico, batteria sopra il 25 %) e scrive `meta.json`;
  2. aspetta che l'API accetti 30 ordini di fila e che i worker li abbiano salvati (la coda torna vuota);
  3. spegne tutti i worker e mette in coda capacita.svuotamento_ordini_in_coda ordini con JMeter (l'API li accetta
     e li lascia in coda): senza worker non c'è niente che li porti via;
  4. accende k worker e aspetta che siano tutti pronti; da quel momento campiona la CPU del Mac (`host.csv`);
  5. aspetta capacita.svuotamento_assestamento_s più capacita.svuotamento_finestra_s secondi, guarda la coda, aspetta
     una raccolta di Prometheus in più;
  6. scrive `salvati.csv` (gli ordini salvati per secondo di `ts_scrittura`, dal database, quindi dall'orologio del
     cluster), `prometheus.csv` (CPU e throttling dei pod) e lancia analysis/capacita_worker.py.

Così il limite dell'API non pesa: i worker lavorano da una coda piena e si misura quanto salvano. Non cancella niente: la
coda resta piena di ordini, quindi prima della prossima misura si toglie e si riaccende la versione.
Il Mac non va in stop durante la misura: lo script si fa tenere sveglio con `caffeinate -i`.
"""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import scalata
from scalata import ErroreScalata

RADICE = scalata.RADICE
esporta = scalata.esporta
ANALISI = RADICE / "analysis" / "capacita_worker.py"
VERSIONE = "V3"
ESEGUI_PSQL = ["exec", "deploy/db", "--", "env", "PGTZ=UTC", "psql", "-U", "kintsugi", "-d", "kintsugi", "--csv", "-c"]
SQL_ORA = "SELECT to_char(clock_timestamp(), 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"+00:00\"') AS ora"
SQL_SALVATI = ("SELECT to_char(date_trunc('second', ts_scrittura), 'YYYY-MM-DD\"T\"HH24:MI:SS\"+00:00\"') AS secondo, count(*) AS ordini "
               "FROM ordini GROUP BY 1 ORDER BY 1")
COLONNE_SALVATI = ["secondo", "ordini"]


def ordini_accettati(client_csv: Path) -> int:
    """Quanti ordini ha accettato l'API (risposta 2xx) nel carico di riempimento."""
    righe = client_csv.read_text(encoding="utf-8").splitlines()[1:]
    return sum(1 for r in righe if r.split(",")[2].strip().startswith("2"))


def righe_salvati(uscita_psql: str) -> list[list[str]]:
    """Gli ordini salvati per secondo, da `psql --csv`."""
    return esporta.csv_di_psql(uscita_psql, COLONNE_SALVATI)


def istante_db(uscita_psql: str) -> datetime:
    righe = esporta.csv_di_psql(uscita_psql, ["ora"])
    if len(righe) != 1:
        raise ErroreScalata(f"il database non ha dato un solo istante: {righe}")
    return esporta.istante(righe[0][0])


def riavvii(pods: dict) -> int:
    """I riavvii di tutti i container dei pod (i lavori finiti non contano)."""
    return sum(c["restartCount"] for p in pods["items"] if p.get("status", {}).get("phase") != "Succeeded"
               for c in p.get("status", {}).get("containerStatuses", []))


def worker_pronti(deployment: dict, k: int) -> bool:
    """Il Deployment dei worker ha k copie, tutte pronte, e lo stato è quello dell'ultima modifica (subito dopo `kubectl scale`
    lo stato è ancora quello di prima: senza questo controllo si crederebbero pronti dei worker che non esistono)."""
    stato = deployment.get("status", {})
    if stato.get("observedGeneration", 0) < deployment["metadata"]["generation"]:
        return False
    return (stato.get("replicas", 0) == k and stato.get("readyReplicas", 0) == k and stato.get("updatedReplicas", 0) == k)


def attendi(condizione, descrizione: str, massimo_s: float, pausa_s: float = 1.0, orologio=time.monotonic, dormi=time.sleep) -> float:
    """Ripete `condizione()` finché è vera; solleva ErroreScalata dopo `massimo_s`. Restituisce i secondi aspettati."""
    inizio = orologio()
    while not condizione():
        if orologio() - inizio > massimo_s:
            raise ErroreScalata(f"{descrizione}: non succede entro {massimo_s:g} s")
        dormi(pausa_s)
    return orologio() - inizio


def coda_ordini(kubectl) -> tuple[int, int]:
    coda = esporta.elenco_code(kubectl(esporta.COMANDO_CODE)).get("ordini")
    if coda is None:
        raise ErroreScalata("rabbitmqctl non ha elencato la coda `ordini`")
    return coda


def scala_worker(kubectl, k: int, massimo_s: float = 120.0, **opzioni) -> None:
    """Porta i worker a k copie e aspetta che esistano, tutte pronte (con k = 0, che non ne sia rimasto nessuno)."""
    kubectl(["scale", "deploy/worker", f"--replicas={k}"])
    if k == 0:
        attendi(lambda: not json.loads(kubectl(["get", "pods", "-l", "app=worker", "-o", "json"]))["items"],
                "i worker si spengono", massimo_s, **opzioni)
    else:
        attendi(lambda: worker_pronti(json.loads(kubectl(["get", "deploy/worker", "-o", "json"])), k),
                f"{k} worker pronti", massimo_s, **opzioni)


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--lavoratori", required=True, type=int, help="quanti worker accendere (1, 3 o 10)")
    parser.add_argument("--ambiente", default="locale", help="cartella di data/ (predefinita: locale)")
    parser.add_argument("--contesto", default="kind-kintsugi")
    parser.add_argument("--url", default="http://localhost:8080/ordini")
    parser.add_argument("--nota", default="", help="un testo libero in meta.json")
    parser.add_argument("--prova", action="store_true",
                        help="una prova dello strumento: parte anche con il risparmio energetico acceso, e `meta.json` dice che i numeri non valgono")
    a = parser.parse_args()
    if a.lavoratori < 1:
        sys.exit("errore: --lavoratori vuole almeno 1")
    parametri = scalata.leggi_parametri()
    cap = parametri["capacita"]
    kubectl = esporta.crea_kubectl(a.contesto, float(parametri["run"]["tempo_massimo_kubectl_s"]))
    try:
        scalata.controlla_partenza(kubectl, VERSIONE)
    except (ErroreScalata, subprocess.SubprocessError, OSError, ValueError) as errore:
        sys.exit(f"errore: {errore}")

    adesso = datetime.now(timezone.utc)
    cartella = RADICE / "data" / a.ambiente / f"svuotamento-{VERSIONE}-{a.lavoratori}w-{adesso:%Y%m%d-%H%M%S}"
    computer = scalata.info_computer()
    try:
        avvisi = scalata.controlli_computer(computer, a.prova)
    except ErroreScalata as errore:
        sys.exit(f"errore: {errore}")
    cartella.mkdir(parents=True)
    for avviso in avvisi:
        print(f"ATTENZIONE: {avviso}", file=sys.stderr)
    meta = {"versione": VERSIONE, "lavoratori": a.lavoratori, "nota": a.nota, "prova": a.prova, "computer": computer,
            "commit": scalata.info_commit(), "ts_inizio": adesso.isoformat(timespec="seconds"), "avvisi": avvisi,
            "ordini_in_coda_richiesti": cap["svuotamento_ordini_in_coda"], "assestamento_s": cap["svuotamento_assestamento_s"],
            "finestra_s": cap["svuotamento_finestra_s"]}

    def salva_meta() -> None:
        (cartella / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    salva_meta()
    if shutil.which("caffeinate"):  # il Mac non va in stop finché questo processo è vivo (limite del 10/11)
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    campionatore = None
    try:
        meta["attesa_servizio_s"] = round(scalata.attesa_servizio(lambda: scalata.ordine_accettato(a.url)), 1)
        print(f"l'API accetta gli ordini dopo {meta['attesa_servizio_s']} s")
        attendi(lambda: coda_ordini(kubectl) == (0, 0), "i worker salvano gli ordini di prova", 120)

        scala_worker(kubectl, 0)
        ritmo, n = float(cap["svuotamento_ritmo_riempimento_ordini_s"]), int(cap["svuotamento_ordini_in_coda"])
        riempimento = subprocess.run([sys.executable, str(scalata.CARICO), "--ritmo", f"{ritmo:g}", "--durata", f"{math.ceil(n / ritmo):g}",
                                      "--uscita", str(cartella / "riempimento.csv"), "--url", a.url], check=False)
        if riempimento.returncode != 0:
            raise ErroreScalata(f"il riempimento della coda è uscito con codice {riempimento.returncode}")
        meta["ordini_accettati"] = ordini_accettati(cartella / "riempimento.csv")
        meta["coda_alla_partenza"] = list(coda_ordini(kubectl))
        print(f"in coda {meta['coda_alla_partenza'][0]} ordini ({meta['ordini_accettati']} accettati dall'API)")
        if meta["coda_alla_partenza"][0] < meta["ordini_accettati"] or meta["ordini_accettati"] < 0.99 * n:
            raise ErroreScalata(f"la coda ha {meta['coda_alla_partenza'][0]} ordini, l'API ne ha accettati {meta['ordini_accettati']} su {n}")
        salva_meta()

        campionatore = scalata.Campionatore(cartella / "host.csv")
        campionatore.avvia()
        scala_worker(kubectl, a.lavoratori)
        pronti_mac = datetime.now(timezone.utc)
        meta["ts_pronti_db"] = esporta.come_testo(istante_db(kubectl([*ESEGUI_PSQL, SQL_ORA])))
        meta["ts_pronti_mac"] = pronti_mac.isoformat(timespec="milliseconds")
        print(f"{a.lavoratori} worker pronti; la finestra comincia tra {cap['svuotamento_assestamento_s']} s e dura {cap['svuotamento_finestra_s']} s")
        fine_finestra = time.monotonic() + float(cap["svuotamento_assestamento_s"]) + float(cap["svuotamento_finestra_s"]) + 2
        while time.monotonic() < fine_finestra:
            time.sleep(0.5)
        meta["coda_a_fine_finestra"] = list(coda_ordini(kubectl))
        meta["riavvii_pod"] = riavvii(json.loads(kubectl(["get", "pods", "-o", "json"])))
        time.sleep(scalata.ATTESA_ULTIMA_RACCOLTA_S)
        campionatore.ferma()
        meta["campioni_cpu"] = campionatore.campioni
        scrive = esporta.scrivi_csv(cartella / "salvati.csv", COLONNE_SALVATI, righe_salvati(kubectl([*ESEGUI_PSQL, SQL_SALVATI])))
        meta["righe_salvati"] = scrive
        meta["righe_prometheus"] = scalata.esporta_prometheus(kubectl, cartella, pronti_mac - timedelta(seconds=10),
                                                              datetime.now(timezone.utc), float(parametri["osservabilita"]["intervallo_raccolta_s"]))
    except (ErroreScalata, esporta.ErroreEsportazione, subprocess.SubprocessError, OSError, ValueError) as errore:
        if campionatore is not None:
            campionatore.ferma()
        salva_meta()
        sys.exit(f"errore: {errore} (i file già scritti stanno in {cartella})")
    meta["ts_fine"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    meta["risparmio_energetico_a_fine"] = scalata.risparmio_energetico(scalata.comando("pmset", "-g"))
    meta["batteria_percentuale_a_fine"] = scalata.carica_batteria(scalata.comando("pmset", "-g", "batt"))
    if meta["risparmio_energetico_a_fine"] and not a.prova:
        meta["avvisi"].append("il risparmio energetico si è acceso durante la misura: i numeri non valgono")
        print("ATTENZIONE: il risparmio energetico si è acceso durante la misura: i numeri non valgono", file=sys.stderr)
    salva_meta()

    analisi = subprocess.run([sys.executable, str(ANALISI), str(cartella)], capture_output=True, text=True)
    (cartella / "capacita_worker.txt").write_text(analisi.stdout, encoding="utf-8")
    print(analisi.stdout, end="")
    print(f"cartella     {cartella}")
    if analisi.returncode != 0:
        sys.exit(analisi.stderr.strip() or "la misura non vale (vedi sopra)")


if __name__ == "__main__":
    main()
