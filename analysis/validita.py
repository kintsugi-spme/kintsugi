"""Dice se un run è valido: i criteri del capitolo «Protocollo di misura» («Validità di un run», issue #125).

    python analysis/validita.py data/<ambiente>/<run-id>

Un run che non rispetta un criterio non misura il sistema ma un computer in difficoltà: si scarta e si ripete, con
il motivo nel diario. Lo script controlla sette cose e per ognuna scrive in `meta.json` (chiave `criteri_di_validita`)
sì o no e il perché; esce con codice 1 se anche una sola è no.

  reset         il reset è finito senza problemi (`reset` di meta.json, lo scrive harness/run);
  ritmo         il ritmo inviato resta entro la tolleranza (carichi.ritmo_tolleranza_percentuale), anche durante il guasto:
                le stesse finestre di analysis/ritmo.py, sul profilo di carico.json;
  cpu           la CPU del computer (`host.csv`) resta sotto la soglia di D0022: la media più alta su una finestra mobile
                (capacita.cpu_finestra_s) è sotto capacita.soglia_cpu_computer_percentuale;
  memoria       nessun contenitore terminato per memoria esaurita (`OOMKilled`, dalle serie di Prometheus) e nessun evento
                di Kubernetes di memoria finita o di nodo caduto (`events.csv`);
  stop_del_mac  il computer non è andato in stop durante il carico (limite del 10/11: le richieste in corso scadono e
                l'orologio della macchina virtuale di Docker viene corretto al risveglio). Si riconosce da `host.csv`:
                un campione ogni 1,3 s circa, e uno stop lascia un buco più lungo di run.host_buco_massimo_s;
  riavvii_api   nessuna copia dell'API si è riavviata senza essere il bersaglio del guasto (D0024: le sonde
                con timeout di 1 s possono riavviare un'API lenta ma sana, limiti del 17/11 e del 18/11);
  risparmio_energetico  il risparmio energetico del Mac era spento all'inizio e alla fine del carico (`computer_all_inizio`
                e `computer_a_fine` di meta.json, li scrive harness/run): acceso, il processore rallenta. È la stessa
                regola delle misure di capacità (capacita.problemi_del_mac); se si accende e si spegne tra i due
                controlli non si vede.

**Non verificabile vuol dire non valido.** Se manca un file (`host.csv`, `prometheus.csv`, `events.csv`…) o non si
legge, il criterio che ne dipende è no e il dettaglio dice quale file: un run non si dichiara buono perché non si è
riusciti a guardarlo. Tutto si calcola nell'intervallo del carico, dalla prima all'ultima richiesta di `client.csv`.

Se `meta.json` c'è, `criteri_di_validita` ci viene scritto con le soglie usate; il resto del file resta com'è.
Un run vale se il suo `stato` è `completato` e `criteri_di_validita.valido` è vero: lo stato dice se il run è
arrivato in fondo, i criteri se la misura è affidabile.
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import capacita
import fermo
import ritmo
from categorie import ErroreDati, leggi_colonne

MARGINE_S = 10.0  # le serie di Prometheus e gli eventi di Kubernetes si guardano da così prima della prima richiesta a così dopo l'ultima
RIAVVII = "kube_pod_container_status_restarts_total"
ULTIMO_ARRESTO = "kube_pod_container_status_last_terminated_reason"
# Eventi di Kubernetes che dicono memoria finita o un nodo (un container di kind) caduto. Quando F6 (perdita di un nodo)
# farà parte dei run, `NodeNotReady` sarà il suo effetto e non un motivo di scarto.
MOTIVI_MEMORIA = {"OOMKilling", "SystemOOM", "Evicted", "EvictionThresholdMet", "NodeHasInsufficientMemory", "NodeNotReady", "Rebooted"}
CODICE_137 = re.compile(r"(exit(ed)?|code|status)\D{0,12}\b137\b", re.IGNORECASE)  # SIGKILL: il container ucciso, per esempio da un nodo senza memoria
CRITERI = ("reset", "ritmo", "cpu", "memoria", "stop_del_mac", "riavvii_api", "risparmio_energetico")


@dataclass(frozen=True)
class Esito:
    valido: bool
    dettaglio: str


@dataclass(frozen=True)
class Soglie:
    tolleranza_ritmo: float  # % (carichi.ritmo_tolleranza_percentuale)
    soglia_cpu: float  # % (capacita.soglia_cpu_computer_percentuale)
    finestra_cpu_s: float  # capacita.cpu_finestra_s
    buco_massimo_s: float  # run.host_buco_massimo_s


def soglie_da(parametri: dict) -> Soglie:
    try:
        return Soglie(float(parametri["carichi"]["ritmo_tolleranza_percentuale"]),
                      float(parametri["capacita"]["soglia_cpu_computer_percentuale"]),
                      float(parametri["capacita"]["cpu_finestra_s"]), float(parametri["run"]["host_buco_massimo_s"]))
    except (KeyError, TypeError, ValueError) as errore:
        raise ErroreDati(f"config/parametri.yaml: manca o non è un numero {errore}") from errore


def come_testo(secondi: float) -> str:
    return datetime.fromtimestamp(secondi, timezone.utc).strftime("%H:%M:%S")


def leggi_meta(cartella: Path) -> dict | None:
    try:
        meta = json.loads((cartella / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


def leggi_bersagli(cartella: Path) -> set[str]:
    """I pod colpiti dal guasto (`guasto.json`); vuoto se il file non c'è o non si legge."""
    try:
        elenco = json.loads((cartella / "guasto.json").read_text(encoding="utf-8"))["bersagli"]
        return {b["pod"] for b in elenco}
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def leggi_eventi(cartella: Path) -> list[tuple[float, str, str, str]]:
    """Gli eventi di `events.csv`: (istante dell'ultima volta, motivo, oggetto, messaggio)."""
    righe = leggi_colonne(cartella / "events.csv", ["ts", "motivo", "oggetto", "messaggio"])
    return [(fermo.istante(r["ts"], "events.csv, ts"), r["motivo"], r["oggetto"], r["messaggio"]) for r in righe]


def criterio_reset(meta: dict | None) -> Esito:
    if meta is None:
        return Esito(False, "meta.json non c'è o non si legge: il reset non si può controllare")
    reset = meta.get("reset")
    if not isinstance(reset, dict):
        return Esito(False, "meta.json non ha l'esito del reset")
    problemi = reset.get("problemi") or []
    if problemi:
        return Esito(False, "il reset ha avuto problemi: " + "; ".join(str(p) for p in problemi))
    durata = reset.get("durata_s")
    return Esito(True, "reset completato e verificato" + (f" in {durata:g} s" if isinstance(durata, (int, float)) else ""))


def criterio_risparmio_energetico(meta: dict | None) -> Esito:
    """Il risparmio energetico del Mac spento all'inizio e alla fine del carico. Se meta.json non lo dice (un run di prima,
    o `pmset` che non ha risposto) non si sa, e il run non vale."""
    if meta is None:
        return Esito(False, "meta.json non c'è o non si legge: il risparmio energetico non si può controllare")
    if all(isinstance(meta.get(k), dict) and meta[k].get("piattaforma") == "aws" for k in ("computer_all_inizio", "computer_a_fine")):
        return Esito(True, "macchina di AWS: il risparmio energetico del Mac non c'è")
    stati = {}
    for quando, chiave in (("all'inizio", "computer_all_inizio"), ("alla fine", "computer_a_fine")):
        computer = meta.get(chiave)
        stati[quando] = computer.get("risparmio_energetico") if isinstance(computer, dict) else None
    accesi = [quando for quando, acceso in stati.items() if acceso is True]
    if accesi:
        return Esito(False, f"il risparmio energetico del Mac era acceso {' e '.join(accesi)} del carico: il processore rallenta")
    ignoti = [quando for quando, acceso in stati.items() if acceso is not False]
    if ignoti:
        return Esito(False, f"meta.json non dice se il risparmio energetico del Mac era acceso {' e '.join(ignoti)} del carico")
    return Esito(True, "risparmio energetico del Mac spento all'inizio e alla fine del carico")


def criterio_ritmo(cartella: Path, tolleranza: float) -> Esito:
    """Le stesse finestre e la stessa tolleranza di analysis/ritmo.py."""
    try:
        _, chiesto = ritmo.leggi_profilo(cartella)
        invii = ritmo.leggi_invii(cartella)
        ritmo.ritmo_medio(invii)  # meno di due richieste: non si calcola
        per_finestra = ritmo.finestre(invii, chiesto, ritmo.FINESTRA_S)
        scarto_del_medio = ritmo.scarto_medio(invii, chiesto)
    except (ErroreDati, ValueError, OSError, ZeroDivisionError) as errore:  # ZeroDivisionError: richieste dopo la fine del profilo (#149)
        return Esito(False, f"il ritmo non si può controllare: {errore or type(errore).__name__}")
    fuori = [f for f in per_finestra if abs(f[2]) > tolleranza]
    peggiore = max((abs(f[2]) for f in per_finestra), default=0.0)
    testo = (f"ritmo medio {ritmo.con_segno(scarto_del_medio)} % dal chiesto, {len(fuori)} finestre su {len(per_finestra)} "
             f"da {ritmo.FINESTRA_S:g} s fuori da ±{tolleranza:g} % (scarto massimo {peggiore:.1f} %)")
    return Esito(abs(scarto_del_medio) <= tolleranza and not fuori, testo)


def criterio_cpu(host: list[tuple[float, float]], da: float, a: float, soglie: Soglie) -> Esito:
    punti = [(t, v) for t, v in host if da <= t <= a]
    if not punti:
        return Esito(False, "nessun campione della CPU tra la prima e l'ultima richiesta (host.csv)")
    picco = capacita.picco_cpu(punti, soglie.finestra_cpu_s)
    if picco is None:
        return Esito(False, "la CPU non si può calcolare")
    testo = f"CPU del computer al massimo {picco:.1f} % (media su {soglie.finestra_cpu_s:g} s), soglia {soglie.soglia_cpu:g} %"
    return Esito(picco < soglie.soglia_cpu, testo)


def buchi_di_campionamento(host: list[tuple[float, float]], da: float, a: float, massimo_s: float) -> list[tuple[float, float]]:
    """I tratti di [da, a] più lunghi di `massimo_s` senza un campione di `host.csv`. Il primo e l'ultimo contano: un
    campionamento che parte in ritardo o si ferma prima della fine lascia un buco come uno stop del Mac."""
    istanti = [da] + [t for t, _ in host if da < t < a] + [a]
    return [(x, y) for x, y in zip(istanti, istanti[1:]) if y - x > massimo_s]


def criterio_stop_del_mac(host: list[tuple[float, float]], da: float, a: float, massimo_s: float) -> Esito:
    if not host:
        return Esito(False, "host.csv non c'è o è vuoto: non si sa se il computer è andato in stop")
    buchi = buchi_di_campionamento(host, da, a, massimo_s)
    if not buchi:
        return Esito(True, f"nessun buco di più di {massimo_s:g} s nel campionamento del computer durante il carico")
    primo = buchi[0]
    return Esito(False, f"il computer non è stato campionato per {primo[1] - primo[0]:.0f} s dalle {come_testo(primo[0])} "
                        f"(buchi oltre {massimo_s:g} s: {len(buchi)}): stop del Mac, o campionamento fermo")


def criterio_memoria(cartella: Path, da: float, a: float) -> Esito:
    problemi = []
    try:
        if not (cartella / "prometheus.csv").is_file():
            raise ErroreDati(f"manca il file {cartella / 'prometheus.csv'}")
        for (metrica, testo), punti in capacita.leggi_prometheus(cartella).items():
            e = capacita.etichette(testo)
            if metrica == ULTIMO_ARRESTO and e.get("reason") == "OOMKilled" and any(
                    v == 1 and da - MARGINE_S <= t <= a + MARGINE_S for t, v in punti):
                problemi.append(f"{e.get('pod', '?')} ({e.get('container', '?')}) è stato terminato per memoria esaurita (OOMKilled)")
        for t, motivo, oggetto, messaggio in leggi_eventi(cartella):
            if da - MARGINE_S <= t <= a + MARGINE_S and (motivo in MOTIVI_MEMORIA or CODICE_137.search(messaggio)):
                problemi.append(f"evento {motivo} su {oggetto} alle {come_testo(t)}" + (f": {messaggio[:80]}" if messaggio else ""))
    except ErroreDati as errore:
        return Esito(False, f"la memoria non si può controllare: {errore}")
    if problemi:
        return Esito(False, "; ".join(problemi[:5]) + (f" (e altri {len(problemi) - 5})" if len(problemi) > 5 else ""))
    return Esito(True, "nessun OOMKilled nelle serie di Prometheus, nessun evento di memoria finita o nodo caduto, nessun container uscito con 137")


def criterio_riavvii_api(cartella: Path, da: float, a: float) -> Esito:
    """Le copie dell'API che si sono riavviate durante il carico senza essere il bersaglio del guasto (D0024).

    Il contatore dei riavvii parte da 0 (il reset lo verifica: pod nuovi): conta l'aumento tra il primo e l'ultimo
    campione dell'intervallo. I pod colpiti dal guasto (`guasto.json`, F1 e F7 colpiscono una copia) non si
    giudicano: il loro riavvio è il guasto, o la sua conseguenza."""
    try:
        if not (cartella / "prometheus.csv").is_file():
            raise ErroreDati(f"manca il file {cartella / 'prometheus.csv'}")
        serie = capacita.leggi_prometheus(cartella)
    except ErroreDati as errore:
        return Esito(False, f"i riavvii non si possono controllare: {errore}")
    bersagli = leggi_bersagli(cartella)
    riavviati, visti = [], 0
    for (metrica, testo), punti in serie.items():
        e = capacita.etichette(testo)
        if metrica != RIAVVII or e.get("container") != "api":
            continue
        if punti[-1][0] < da:  # un pod che non c'è più quando il carico parte (quelli di prima del reset): non è del run
            continue
        dentro = [v for t, v in punti if da - MARGINE_S <= t <= a + MARGINE_S]
        if not dentro:  # nata dopo il carico, nel minuto in più dell'esportazione: durante il carico non c'era
            continue
        visti += 1
        pod = e.get("pod", "?")
        if pod not in bersagli and dentro[-1] > dentro[0]:
            riavviati.append(f"{pod} {dentro[-1] - dentro[0]:g}")
    if not visti:
        return Esito(False, "prometheus.csv non ha i riavvii di nessuna copia dell'API: non si possono controllare")
    if riavviati:
        return Esito(False, "copie dell'API riavviate fuori dal guasto: " + ", ".join(sorted(riavviati)))
    escluse = f", esclusi i bersagli del guasto ({', '.join(sorted(bersagli))})" if bersagli else ""
    return Esito(True, f"nessuna delle {visti} copie dell'API si è riavviata{escluse}")


def valuta(cartella: Path, parametri: dict) -> dict:
    """L'esito di ogni criterio per la cartella di un run: quello che va in `criteri_di_validita`."""
    soglie = soglie_da(parametri)
    meta = leggi_meta(cartella)
    try:
        invii = ritmo.leggi_invii(cartella)
        if not invii:
            raise ErroreDati("client.csv non ha richieste")
        da, a = invii[0], invii[-1]
        finestra_errore = None
    except ErroreDati as errore:
        da = a = 0.0
        finestra_errore = f"client.csv non si legge, l'intervallo del carico non si conosce: {errore}"
    try:
        host = capacita.leggi_host(cartella)
        errore_host = None
    except ErroreDati as errore:
        host, errore_host = [], str(errore)

    esiti: dict[str, Esito] = {"reset": criterio_reset(meta), "ritmo": criterio_ritmo(cartella, soglie.tolleranza_ritmo)}
    if finestra_errore:
        for nome in ("cpu", "memoria", "stop_del_mac", "riavvii_api"):
            esiti[nome] = Esito(False, finestra_errore)
    else:
        esiti["cpu"] = Esito(False, f"host.csv non si legge: {errore_host}") if errore_host else criterio_cpu(host, da, a, soglie)
        esiti["memoria"] = criterio_memoria(cartella, da, a)
        esiti["stop_del_mac"] = (Esito(False, f"host.csv non si legge: {errore_host}") if errore_host
                                 else criterio_stop_del_mac(host, da, a, soglie.buco_massimo_s))
        esiti["riavvii_api"] = criterio_riavvii_api(cartella, da, a)
    esiti["risparmio_energetico"] = criterio_risparmio_energetico(meta)
    return {"valido": all(e.valido for e in esiti.values()),
            "criteri": {nome: {"valido": e.valido, "dettaglio": e.dettaglio} for nome, e in esiti.items()},
            "motivi": [f"{nome}: {e.dettaglio}" for nome, e in esiti.items() if not e.valido],
            "soglie": {"ritmo_tolleranza_percentuale": soglie.tolleranza_ritmo, "soglia_cpu_computer_percentuale": soglie.soglia_cpu,
                       "cpu_finestra_s": soglie.finestra_cpu_s, "host_buco_massimo_s": soglie.buco_massimo_s},
            "calcolato": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def scrivi_in_meta(cartella: Path, esito: dict) -> bool:
    """Mette `criteri_di_validita` in meta.json lasciando il resto com'è. False se meta.json non c'è o non si legge."""
    meta = leggi_meta(cartella)
    if meta is None:
        return False
    meta["criteri_di_validita"] = esito
    (cartella / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return True


def leggi_parametri() -> dict:
    try:
        import yaml
    except ImportError:
        sys.exit("serve PyYAML per leggere config/parametri.yaml: pip install pyyaml")
    with open(Path(__file__).resolve().parents[1] / "config" / "parametri.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("cartella", type=Path, help="cartella del run (data/<ambiente>/<run-id>)")
    argomenti = parser.parse_args(argv)
    if not argomenti.cartella.is_dir():
        sys.exit(f"errore: {argomenti.cartella} non è una cartella")
    try:
        esito = valuta(argomenti.cartella, leggi_parametri())
    except ErroreDati as errore:
        sys.exit(f"errore: {errore}")
    larghezza = max(len(nome) for nome in CRITERI) + 1
    for nome in CRITERI:
        c = esito["criteri"][nome]
        print(f"{nome:<{larghezza}}{'sì' if c['valido'] else 'NO':<4} {c['dettaglio']}")
    if not scrivi_in_meta(argomenti.cartella, esito):
        print("meta.json non c'è o non si legge: l'esito non è stato scritto")
    print("run valido" if esito["valido"] else "run NON valido: si scarta e si ripete, con il motivo nel diario")
    sys.exit(0 if esito["valido"] else 1)


if __name__ == "__main__":
    main()
