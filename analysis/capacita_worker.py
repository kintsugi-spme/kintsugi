"""La capacità di k worker, da una coda piena che si svuota (issue #128, decisione D0023).

    python analysis/capacita_worker.py data/<ambiente>/svuotamento-V3-1w-<data> [altre cartelle]

Legge le cartelle che scrive harness/capacita/svuotamento.py: `meta.json` (quanti worker, l'istante in cui erano tutti
pronti, la coda a fine misura), `salvati.csv` (gli ordini salvati nel database, contati per secondo di `ts_scrittura`),
`host.csv` (la CPU del computer) e `prometheus.csv` (CPU e throttling dei pod).

**La capacità di k worker** è la media degli ordini salvati al secondo in una finestra di capacita.svuotamento_finestra_s
secondi che comincia capacita.svuotamento_assestamento_s secondi dopo che tutti i worker sono pronti, con la coda piena:
i worker non aspettano nessuno, e il limite dell'API non conta. Vale solo se:

    la coda non si svuota   alla fine della finestra ci sono ancora ordini in attesa, altrimenti il ritmo sarebbe quello con
                            cui gli ordini arrivano, non quello con cui i worker li salvano;
    ogni secondo salva      nessun secondo della finestra è a zero (un worker fermo, un blocco);
    il ritmo è stabile      ogni sottofinestra di capacita.svuotamento_sottofinestra_s secondi sta entro
                            carichi.ritmo_tolleranza_percentuale dalla media: altrimenti la media nasconde una discesa;
    il computer regge       la CPU del computer, in media su capacita.cpu_finestra_s secondi, resta sotto
                            capacita.soglia_cpu_computer_percentuale (D0022);
    nessun riavvio          nessun pod si è riavviato durante la misura;
    il Mac era a posto      non è una prova dello strumento (`--prova`) e il risparmio energetico non si è acceso durante la
                            misura (`meta.json`, come in capacita.py).

**Più cartelle** danno il riepilogo: per ogni numero di worker i valori misurati e quello che vale, il più basso (come per le
capacità di D0022); μ1 è quello con un worker. Con k worker la capacità aspettata è k·μ1: se è più bassa oltre la
tolleranza, si dice chi cede per primo (come in capacita.py: un componente con la CPU al limite del pod, il computer, altrimenti
«non determinato»: i numeri di CPU di ogni componente restano stampati).

Scrive `capacita_worker.json` in ogni cartella. Esce con codice 1 se una misura non vale o se i dati non tornano.
"""

import argparse
import json
import math
import statistics
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import capacita
import fermo
from categorie import ErroreDati, leggi_colonne


@dataclass
class Misura:
    cartella: str
    lavoratori: int
    ritmo: float | None = None  # ordini salvati al secondo nella finestra
    sottofinestre: list[float] = field(default_factory=list)
    scarto_massimo: float | None = None  # % dalla media, la sottofinestra più lontana
    coda_a_fine: tuple[int, int] | None = None  # (in attesa, in lavorazione) alla fine della finestra
    cpu_media: float | None = None  # % del computer nella finestra
    cpu_picco: float | None = None  # media più alta su cpu_finestra_s secondi
    core: dict[str, float] = field(default_factory=dict)  # CPU di ogni componente, in core
    throttling: dict[str, float] = field(default_factory=dict)
    problemi: list[str] = field(default_factory=list)

    @property
    def valida(self) -> bool:
        return self.ritmo is not None and not self.problemi


def leggi_salvati(cartella: Path) -> dict[int, int]:
    """Gli ordini salvati per secondo: {secondo dall'epoca: quanti}."""
    righe = leggi_colonne(cartella / "salvati.csv", ["secondo", "ordini"])
    salvati: dict[int, int] = {}
    for r in righe:
        try:
            salvati[math.floor(fermo.istante(r["secondo"].replace("Z", "+00:00"), "salvati.csv, secondo"))] = int(r["ordini"])
        except ValueError as errore:
            raise ErroreDati(f"salvati.csv: {errore}") from errore
    return salvati


def sottofinestre(per_secondo: list[int], lunghezza_s: int) -> list[float]:
    """La media di ogni blocco di `lunghezza_s` secondi; un resto più corto non conta."""
    return [statistics.fmean(per_secondo[i:i + lunghezza_s]) for i in range(0, len(per_secondo) - lunghezza_s + 1, lunghezza_s)]


def analizza(cartella: Path, parametri: dict) -> Misura:
    cap, carichi = parametri["capacita"], parametri["carichi"]
    try:
        meta = json.loads((cartella / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as errore:
        raise ErroreDati(f"{cartella / 'meta.json'}: {errore}") from errore
    for chiave in ("lavoratori", "ts_pronti_db", "coda_a_fine_finestra", "riavvii_pod"):
        if chiave not in meta:
            raise ErroreDati(f"{cartella / 'meta.json'}: manca «{chiave}»")
    m = Misura(cartella=cartella.name, lavoratori=int(meta["lavoratori"]))
    m.problemi.extend(capacita.problemi_del_mac(meta))
    inizio = math.ceil(fermo.istante(meta["ts_pronti_db"], "meta.json, ts_pronti_db")) + int(cap["svuotamento_assestamento_s"])
    durata = int(cap["svuotamento_finestra_s"])
    fine = inizio + durata
    salvati = leggi_salvati(cartella)
    if not salvati or max(salvati) < fine - 1:
        m.problemi.append("gli ordini salvati finiscono prima della fine della finestra: la misura è incompleta")
        return m
    per_secondo = [salvati.get(s, 0) for s in range(inizio, fine)]
    m.ritmo = statistics.fmean(per_secondo)
    m.sottofinestre = sottofinestre(per_secondo, int(cap["svuotamento_sottofinestra_s"]))
    if m.ritmo > 0:
        scarti = [100.0 * (v - m.ritmo) / m.ritmo for v in m.sottofinestre]
        m.scarto_massimo = max(scarti, key=abs) if scarti else 0.0
    ferme = [s - inizio for s in range(inizio, fine) if salvati.get(s, 0) == 0]
    if ferme:
        m.problemi.append(f"{len(ferme)} secondi senza ordini salvati (il primo al secondo {ferme[0]} della finestra): "
                          "un worker fermo o la coda vuota")
    coda = meta["coda_a_fine_finestra"]
    m.coda_a_fine = (int(coda[0]), int(coda[1]))
    if m.coda_a_fine[0] == 0:
        m.problemi.append("la coda era vuota alla fine della finestra: il ritmo è quello degli arrivi, non dei worker")
    tolleranza = float(carichi["ritmo_tolleranza_percentuale"])
    if m.scarto_massimo is not None and abs(m.scarto_massimo) > tolleranza:
        m.problemi.append(f"il ritmo non è stabile: una sottofinestra è {m.scarto_massimo:+.1f} % dalla media (tolleranza {tolleranza:g} %)")
    if int(meta["riavvii_pod"]) > 0:
        m.problemi.append(f"{meta['riavvii_pod']} riavvii di pod durante la misura")

    host = [(t, v) for t, v in capacita.leggi_host(cartella) if inizio <= t < fine]
    if host:
        m.cpu_media = statistics.fmean(v for _, v in host)
        m.cpu_picco = capacita.picco_cpu(host, float(cap["cpu_finestra_s"]))
        soglia = float(cap["soglia_cpu_computer_percentuale"])
        if m.cpu_picco is not None and m.cpu_picco >= soglia:
            m.problemi.append(f"la CPU del computer ha raggiunto il {m.cpu_picco:.0f} % (soglia {soglia:g} %): il run non vale")
    serie = capacita.leggi_prometheus(cartella)
    if serie:
        core, soffocati = capacita.risorse(serie, float(inizio), float(fine))
        nostri = {nome for _, nome in capacita.PREFISSI_COMPONENTI}  # non Prometheus e kube-state-metrics
        m.core = {n: c for n, c in core.items() if n in nostri}
        m.throttling = {n: p for n, p in soffocati.items() if n in nostri}
    return m


def chi_cede(m: Misura, soglia_cpu: float) -> str:
    """Il componente che limita, con le regole di capacita.py: un pod con la CPU al limite, il computer, altrimenti «non determinato»."""
    soffocati = {nome: p for nome, p in m.throttling.items() if p >= capacita.SOGLIA_THROTTLING_PERCENTUALE}
    if soffocati:
        nome = max(soffocati, key=lambda n: soffocati[n])
        return f"{nome}: la CPU è al limite del pod (throttling {soffocati[nome]:.0f} %)"
    if m.cpu_picco is not None and m.cpu_picco >= soglia_cpu:
        return f"il computer: CPU al {m.cpu_picco:.0f} % in media su una finestra"
    return "non determinato: nessun pod è al limite della CPU e il computer è sotto la soglia"


def riepilogo(misure: list[Misura], tolleranza: float, soglia_cpu: float) -> list[str]:
    """Per ogni numero di worker i valori e quello che vale (il più basso tra le misure valide); con un worker, μ1."""
    righe = []
    valide: dict[int, list[Misura]] = {}
    for m in misure:
        if m.valida:
            valide.setdefault(m.lavoratori, []).append(m)
    mu1 = min((m.ritmo for m in valide.get(1, [])), default=None)
    righe.append(f"{'worker':>6}  {'misure (ordini/s)':<24} {'vale':>6} {'per worker':>10} {'k·μ1':>6} {'vs k·μ1':>8}")
    for k in sorted(valide):
        valori = [m.ritmo for m in valide[k]]
        vale = min(valori)
        atteso = k * mu1 if mu1 is not None else None
        rapporto = f"{100.0 * (vale - atteso) / atteso:+.1f} %" if atteso else "-"
        righe.append(f"{k:>6}  {' '.join(f'{v:.2f}' for v in valori):<24} {vale:>6.2f} {vale / k:>10.2f} "
                     f"{(f'{atteso:.1f}' if atteso else '-'):>6} {rapporto:>8}")
        if atteso and 100.0 * (atteso - vale) / atteso > tolleranza:
            peggiore = min(valide[k], key=lambda m: m.ritmo)
            righe.append(f"        con {k} worker la capacità è sotto k·μ1 oltre la tolleranza ({tolleranza:g} %): "
                         f"chi cede per primo, {chi_cede(peggiore, soglia_cpu)}")
        if len(valori) > 1 and max(valori) > min(valori) * (1 + tolleranza / 100):
            righe.append(f"        attenzione: le {len(valori)} misure con {k} worker differiscono più della tolleranza ({tolleranza:g} %)")
    if mu1 is not None:
        righe.append(f"μ1 = {mu1:.2f} ordini/s (il più basso con un worker), cioè {math.floor(mu1 * 10) / 10:.1f} con un decimale, per difetto")
    else:
        righe.append("μ1: nessuna misura valida con un worker")
    return righe


def descrivi(m: Misura, cap: dict) -> list[str]:
    righe = [f"{m.cartella}   {m.lavoratori} worker"]
    if m.ritmo is None:
        righe += [f"  {p}" for p in m.problemi]
        return righe
    righe.append(f"  salvati/s       {m.ritmo:.2f}   ({m.ritmo / m.lavoratori:.2f} per worker)   finestra {cap['svuotamento_finestra_s']} s, "
                 f"{cap['svuotamento_assestamento_s']} s dopo che i worker erano pronti")
    righe.append(f"  sottofinestre   {' '.join(f'{v:.1f}' for v in m.sottofinestre)}   scarto massimo {m.scarto_massimo:+.1f} %")
    if m.coda_a_fine:
        righe.append(f"  coda a fine     {m.coda_a_fine[0]} in attesa, {m.coda_a_fine[1]} in lavorazione")
    if m.cpu_media is not None:
        righe.append(f"  CPU del Mac     media {m.cpu_media:.0f} %, picco su {cap['cpu_finestra_s']} s {m.cpu_picco:.0f} %")
    if m.core:
        righe.append("  CPU dei pod     " + "  ".join(f"{n} {m.core[n]:.2f} core" + (f" (throttling {m.throttling[n]:.0f} %)" if n in m.throttling else "")
                                                     for n in sorted(m.core)))
    righe.append("  esito           " + ("valida" if m.valida else "NON VALE: " + "; ".join(m.problemi)))
    return righe


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("cartelle", nargs="+", type=Path, help="una o più cartelle di svuotamento-V3-<k>w-<data>")
    a = parser.parse_args()
    parametri = capacita.leggi_parametri()
    misure, errori = [], 0
    for cartella in a.cartelle:
        try:
            m = analizza(cartella, parametri)
        except ErroreDati as errore:
            print(f"errore: {errore}", file=sys.stderr)
            errori += 1
            continue
        misure.append(m)
        (cartella / "capacita_worker.json").write_text(json.dumps(asdict(m), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("\n".join(descrivi(m, parametri["capacita"])))
        print()
    if misure:
        print("\n".join(riepilogo(misure, float(parametri["carichi"]["ritmo_tolleranza_percentuale"]),
                                  float(parametri["capacita"]["soglia_cpu_computer_percentuale"]))))
    if errori or any(not m.valida for m in misure):
        sys.exit(1)


if __name__ == "__main__":
    main()
