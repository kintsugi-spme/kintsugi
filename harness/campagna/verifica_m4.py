"""Verifica dei criteri di M4 (issue #133): i cinque criteri della fase F4, rifatti insieme con lo stesso stato del
repository. Da deploy/k8s:  make verifica-m4   (circa 70 minuti; solo sul MacBook M5, D0013)

    python harness/campagna/verifica_m4.py                  tutti i criteri
    python harness/campagna/verifica_m4.py --criteri 1,3    solo alcuni (1, 2 e 3 condividono la sequenza)

I file vanno in data/verifica-m4-<ora>/ (non in data/campagna/: non sono run della campagna), con `verifica-m4.md`, il
riassunto da copiare nel diario: per ogni criterio, che cosa si è fatto e il risultato.

    1  Ripetibilità (#131, D0026): la sequenza di sequenza.py su V2 sotto W1 (senza guasti, F1, senza guasti, F1, F1);
       il run 1 e il 3 hanno le mediane entro la tolleranza, il 4 e il 5 il fermo.
    2  Ritmo durante un guasto (#118): il criterio `ritmo` di validita.py (entro carichi.ritmo_tolleranza_percentuale in
       ogni finestra, guasto compreso) nei tre run F1 della sequenza e in un run F4 su V1 (database spento, una copia
       dell'API).
    3  F1 su V2 (#122): il fermo dell'accettazione dei tre run F1 della sequenza contro la previsione (1-2 s, tabella
       del capitolo «Previsioni»). Fuori dalla previsione il criterio non fallisce ma va spiegato nel diario.
    4  Failover di V4 (#129) e scalatura di V5 (#130): due run F4 per ogni modalità di V4 (V4a e V4s, accese una volta
       sola: il reset del secondo run viene dopo il failover del primo) e un run W2 su V5. Ogni run vale; in V4 un
       evento `FailoverTarget` dopo il guasto (l'operatore promuove lo standby), il reset senza problemi e il fermo
       calcolato; in V5 i worker pronti (Prometheus) partono dal minimo, salgono sopra e a fine run sono tornati al
       minimo, con i worker-secondi calcolati. Gli ordini persi e il fermo si riportano, non si giudicano: le
       previsioni non si toccano. Che nessun pod finisca la memoria (`OOMKilled`) lo dice la validità del run.
    5  Capacità con 1, 3 e 10 worker (#128, D0023): svuotamento.py con V3 ricreata ogni volta; la misura vale e sta entro
       la tolleranza della ripetibilità (D0026, ripetibilita.tolleranza_mediane_percentuale) dal valore di
       config/parametri.yaml: è la stessa misura rifatta, e da quei valori dipendono W2 e la soglia di KEDA.

Tutti i run con harness/run/run.py: ritmo di W1 da config/parametri.yaml, criteri di validità accesi (#125).
Codici di uscita: 0 se i criteri sono soddisfatti (anche con punti da spiegare nel diario), 1 se no: allora la
campagna (fase F5) non parte.
"""

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

import campagna
import sequenza
from campagna import RADICE, Esecutore, EsecutoreReale, RunDelPiano

import risultati  # noqa: E402  (analysis/, nel percorso grazie a harness/run/run.py)
from sequenza import ripetibilita  # noqa: E402

OK, FALLITO, DA_SPIEGARE = "ok", "FALLITO", "da spiegare"
PREVISIONE_F1_V2_S = (1.0, 2.0)  # capitolo «Previsioni», tabella dei guasti, F1 su V2: fermo 1-2 s (congelato dal tag m1)
RUN_F1 = (2, 4, 5)  # i run F1 della sequenza
RUN_V4_V5 = (("F4 V4a", 2), ("F4 V4s", 2), ("W2 V5", 1))  # configurazione e quanti run (#129: due per modalità di V4)
FAILOVER = "FailoverTarget"  # evento di CloudNativePG, «Failing over from db-1 to db-2»
MARGINE_EVENTI_S = 1.0  # gli eventi di Kubernetes hanno il secondo intero: uno del secondo del guasto vale come dopo
WORKER = ((1, "mu1_ordini_s"), (3, "capacita_3_worker_ordini_s"), (10, "capacita_10_worker_ordini_s"))
TITOLI = {1: "Ripetibilità, anche con un guasto in mezzo (#131)", 2: "Ritmo entro la tolleranza durante un guasto (#118)",
          3: "F1 su V2: fermo e previsione (#122)", 4: "Failover di V4 e scalatura di V5 (#129, #130)",
          5: "Capacità con 1, 3 e 10 worker (#128)"}


@dataclass
class Giudizio:
    criterio: int
    stato: str
    righe: list[str] = field(default_factory=list)


class Banco(Esecutore):
    """Quello che la verifica chiede al mondo, oltre a quello della campagna. In produzione `BancoReale`."""

    def meta(self, run_id: str) -> dict | None: ...
    def riga(self, run_id: str) -> dict: ...  # la riga di risultati.csv del run
    def confronta(self, run_a: str, run_b: str) -> dict: ...  # analysis/ripetibilita.confronta
    def svuota(self, lavoratori: int) -> str | None: ...  # svuotamento.py: il nome della cartella della misura
    def capacita(self, cartella: str) -> dict | None: ...  # il suo capacita_worker.json
    def eventi(self, run_id: str) -> list[dict]: ...  # le righe di events.csv (ts, motivo, oggetto, messaggio)
    # (istante, copie pronte del Deployment worker); risultati.ErroreDati se la serie non è una sola
    def worker_pronti(self, run_id: str) -> list[tuple[float, float]]: ...


def run_singolo(configurazione: str) -> RunDelPiano:
    versione, carico, guasto, variante = campagna.leggi_configurazione(configurazione)
    return RunDelPiano(1, "verifica M4", configurazione, 1, versione, carico, guasto, variante)


def criterio_1(fatti: dict[int, str] | None, banco: Banco) -> Giudizio:
    if fatti is None:
        return Giudizio(1, FALLITO, ["la sequenza si è interrotta: un run non vale (vedi sopra)"])
    righe: list[str] = []
    codice = sequenza.confronta_coppie(fatti, banco.confronta, righe.append)
    return Giudizio(1, OK if codice == 0 else FALLITO, [r for testo in righe for r in testo.strip("\n").split("\n")])


def ritmo_di(banco: Banco, run_id: str) -> tuple[bool, str]:
    meta = banco.meta(run_id) or {}
    criteri = meta.get("criteri_di_validita")
    ritmo = criteri.get("criteri", {}).get("ritmo") if isinstance(criteri, dict) else None
    if not isinstance(ritmo, dict):
        return False, f"{run_id}: il criterio `ritmo` non c'è in meta.json"
    valido = meta.get("stato") == "completato" and criteri.get("valido") is True
    testo = f"{run_id}: {ritmo.get('dettaglio')}"
    if not ritmo.get("valido"):
        return False, testo
    if not valido:
        return False, f"{testo}; ma il run non vale ({'; '.join(criteri.get('motivi') or []) or meta.get('stato')}): va rifatto"
    return True, testo


def criterio_2(fatti: dict[int, str] | None, f4_v1: str | None, banco: Banco) -> Giudizio:
    righe, buoni = [], True
    if fatti is None:
        righe.append("run F1 su V2: la sequenza si è interrotta")
        buoni = False
    else:
        for n in RUN_F1:
            ok, testo = ritmo_di(banco, fatti[n])
            righe.append(testo)
            buoni &= ok
    if f4_v1 is None:
        righe.append("run F4 su V1: run.py non ha creato la cartella del run")
        buoni = False
    else:
        ok, testo = ritmo_di(banco, f4_v1)
        righe.append(testo)
        buoni &= ok
    return Giudizio(2, OK if buoni else FALLITO, righe)


def criterio_3(fatti: dict[int, str] | None, banco: Banco) -> Giudizio:
    if fatti is None:
        return Giudizio(3, FALLITO, ["la sequenza si è interrotta: nessun run F1 su V2 da guardare"])
    da, a = PREVISIONE_F1_V2_S
    righe, stato = [], OK
    for n in RUN_F1:
        riga = banco.riga(fatti[n])
        fermo = riga.get("fermo_accettazione_s")
        if fermo is None:
            righe.append(f"{fatti[n]}: il fermo non si calcola ({riga.get('problemi') or 'nessun ripristino'})")
            stato = FALLITO
            continue
        dentro = da <= fermo <= a
        righe.append(f"{fatti[n]}: fermo dell'accettazione {fermo:.3f} s, previsione {da:g}-{a:g} s"
                     + ("" if dentro else ": fuori, la differenza va spiegata nel diario"))
        if not dentro and stato == OK:
            stato = DA_SPIEGARE
    return Giudizio(3, stato, righe)


def failover_di_v4(banco: Banco, run_id: str, riga: dict) -> tuple[list[str], list[str]]:
    """(cosa si è visto, cosa non va) in un run F4 di V4: l'operatore ha promosso lo standby dopo il guasto, il reset
    prima del run non ha avuto problemi (la sua verifica della topologia: primario su `dati`, standby su `calcolo`,
    replica attiva) e il fermo si calcola."""
    visto, guai = [], []
    meta = banco.meta(run_id) or {}
    try:
        guasto = risultati.fermo.istante(meta.get("guasto_ts"), "meta.json, guasto_ts")
        promozioni = [e["messaggio"] for e in banco.eventi(run_id) if e["motivo"] == FAILOVER
                      and risultati.fermo.istante(e["ts"], "events.csv, ts") >= guasto - MARGINE_EVENTI_S]
    except risultati.ErroreDati as errore:
        promozioni = []
        guai.append(f"il failover non si controlla ({errore})")
    else:
        if promozioni:
            visto.append(promozioni[0])
        else:
            guai.append(f"nessun evento {FAILOVER} dopo il guasto: l'operatore non ha promosso lo standby")
    reset = meta.get("reset") or {}
    if reset.get("problemi"):
        guai.append(f"il reset ha avuto problemi: {'; '.join(map(str, reset['problemi']))}")
    elif reset:
        visto.append(f"reset prima del run senza problemi in {reset.get('durata_s')} s")
    else:
        guai.append("meta.json non ha il reset")
    if riga.get("fermo_accettazione_s") is None:
        guai.append(f"il fermo non si calcola ({riga.get('problemi') or 'nessun ripristino'})")
    else:
        visto.append(f"fermo dell'accettazione {riga['fermo_accettazione_s']} s, {riga.get('ordini_persi')} ordini persi")
    return visto, guai


def scalatura_di_v5(banco: Banco, run_id: str, riga: dict, parametri: dict) -> tuple[list[str], list[str]]:
    """(cosa si è visto, cosa non va) in un run W2 di V5: i worker pronti partono dal minimo, salgono sopra e a fine
    run sono tornati al minimo; i worker-secondi si calcolano."""
    minimo = int(parametri["versioni"]["worker_v5_min"])
    try:
        serie, perche = [valore for _, valore in banco.worker_pronti(run_id)], "prometheus.csv non ha la serie dei worker pronti"
    except risultati.ErroreDati as errore:
        serie, perche = [], str(errore)
    visto, guai = [], []
    if not serie:
        guai.append(perche)
    else:
        visto.append(f"worker pronti: {serie[0]:g} all'inizio, al massimo {max(serie):g}, {serie[-1]:g} alla fine (minimo {minimo})")
        if serie[0] != minimo:
            guai.append(f"il run parte da {serie[0]:g} worker e non dal minimo ({minimo})")
        if max(serie) <= minimo:
            guai.append("i worker non sono mai saliti sopra il minimo")
        if serie[-1] != minimo:
            guai.append(f"a fine run restano {serie[-1]:g} worker: non sono tornati al minimo")
    if riga.get("worker_secondi_w2") is None:
        guai.append(f"i worker-secondi non si calcolano ({riga.get('problemi') or 'nessun dato'})")
    else:
        visto.append(f"{riga['worker_secondi_w2']} worker-secondi")
    return visto, guai


def criterio_4(lanciati: list[tuple[str, int, str | None]], banco: Banco, parametri: dict) -> Giudizio:
    """`lanciati`: per ogni run, la configurazione, il suo numero e la cartella (None se run.py non l'ha creata)."""
    righe, stato = [], OK
    for configurazione, n, run_id in lanciati:
        if run_id is None:
            righe.append(f"{configurazione}, run {n}: run.py non ha creato la cartella del run")
            stato = FALLITO
            continue
        riga = banco.riga(run_id)
        visto, guai = (scalatura_di_v5(banco, run_id, riga, parametri) if configurazione.startswith("W2")
                       else failover_di_v4(banco, run_id, riga))
        if not riga.get("valido"):
            guai.insert(0, f"il run non vale ({riga.get('motivo') or 'vedi meta.json'}): va rifatto")
        righe.append(f"{run_id}: " + "; ".join(visto) + (f"  NON VA: {'; '.join(guai)}" if guai else ""))
        if guai:
            stato = FALLITO
    return Giudizio(4, stato, righe)


def criterio_5(misure: dict[int, str | None], banco: Banco, parametri: dict) -> Giudizio:
    tolleranza = float(parametri["ripetibilita"]["tolleranza_mediane_percentuale"])
    righe, buoni, ritmi = [], True, {}
    for lavoratori, chiave in WORKER:
        atteso = float(parametri["capacita"][chiave])
        cartella = misure.get(lavoratori)
        dati = banco.capacita(cartella) if cartella else None
        if not dati or dati.get("ritmo") is None:
            righe.append(f"{lavoratori} worker: misura senza risultato ({cartella or 'nessuna cartella'})")
            buoni = False
            continue
        ritmo, problemi = float(dati["ritmo"]), dati.get("problemi") or []
        ritmi[lavoratori] = ritmo
        scarto = ripetibilita.differenza_relativa(ritmo, atteso)
        entro = scarto <= tolleranza and not problemi
        righe.append(f"{lavoratori} worker: {ritmo:.1f} ordini/s, in parametri.yaml {atteso:g} ({chiave}), "
                     f"differenza {scarto:.1f} % (tolleranza {tolleranza:g} %)"
                     + (f"; la misura non vale: {'; '.join(problemi)}" if problemi else "") + ("" if entro else "  FUORI"))
        buoni &= entro
    if 1 in ritmi and 10 in ritmi:
        righe.append(f"con 10 worker {ritmi[10] / ritmi[1]:.2f} volte μ1 misurato; se è sotto 10, nel diario il componente "
                     "che si satura (capacita_worker.txt della misura)")
    return Giudizio(5, OK if buoni else FALLITO, righe)


def verifica(banco: Banco, parametri: dict, criteri: set[int], stampa: Callable[[str], None] = print) -> list[Giudizio]:
    """Lancia quello che serve ai criteri chiesti e li giudica, in ordine."""
    fatti = f4_v1 = None
    misure: dict[int, str | None] = {}
    lanciati: list[tuple[str, int, str | None]] = []
    if criteri & {1, 2, 3}:
        stampa("verifica M4: la sequenza di ripetibilità su V2 (criteri 1, 2 e 3)")
        fatti = sequenza.lancia(banco, parametri, stampa)
    if 2 in criteri:
        stampa("verifica M4: un run F4 su V1 (criterio 2)")
        r = run_singolo("F4 V1")
        motivo = campagna.perche_non_si_lancia(r, parametri)
        if motivo:
            raise campagna.ErroreCampagna(f"F4 su V1 non si può lanciare: {motivo}")
        banco.accendi(r.versione)
        f4_v1 = banco.esegui(r).run_id
    if 4 in criteri:
        stampa("verifica M4: failover di V4 e scalatura di V5 (criterio 4)")
        for configurazione, quanti in RUN_V4_V5:
            r = run_singolo(configurazione)
            motivo = campagna.perche_non_si_lancia(r, parametri)
            if motivo:
                raise campagna.ErroreCampagna(f"{configurazione} non si può lanciare: {motivo}")
            banco.accendi(r.versione)  # una volta: il reset del secondo run di V4 viene dopo il failover del primo
            for n in range(1, quanti + 1):
                lanciati.append((configurazione, n, banco.esegui(replace(r, ripetizione=n)).run_id))
    if 5 in criteri:
        for lavoratori, _ in WORKER:
            stampa(f"verifica M4: capacità con {lavoratori} worker (criterio 5)")
            banco.accendi("V3")  # svuotamento.py vuole V3 appena creata
            misure[lavoratori] = banco.svuota(lavoratori)
    giudizi = {1: lambda: criterio_1(fatti, banco), 2: lambda: criterio_2(fatti, f4_v1, banco),
               3: lambda: criterio_3(fatti, banco), 4: lambda: criterio_4(lanciati, banco, parametri),
               5: lambda: criterio_5(misure, banco, parametri)}
    return [giudizi[c]() for c in sorted(criteri)]


def esito_complessivo(giudizi: list[Giudizio]) -> tuple[int, str]:
    if any(g.stato == FALLITO for g in giudizi):
        return 1, "criteri di M4 NON soddisfatti: la campagna (fase F5) non parte"
    da_spiegare = sum(g.stato == DA_SPIEGARE for g in giudizi)
    if da_spiegare:
        return 0, f"criteri di M4 soddisfatti, con {da_spiegare} {'punto' if da_spiegare == 1 else 'punti'} da spiegare nel diario"
    return 0, "criteri di M4 soddisfatti"


def riassunto(giudizi: list[Giudizio], comando: str, commit: dict | None, inizio: str, fine: str) -> str:
    """Il Markdown di verifica-m4.md: per ogni criterio, che cosa si è fatto e il risultato."""
    testo = [f"# Verifica dei criteri di M4 ({inizio} - {fine})", "", f"- Comando: `{comando}`",
             f"- Commit: {json.dumps(commit, ensure_ascii=False) if commit else 'non noto'}", ""]
    for g in giudizi:
        # le tabelle dei confronti restano tabelle, il resto diventa un elenco
        righe = [r if not r or r.startswith("|") else f"- {r}" for r in g.righe]
        testo += [f"## Criterio {g.criterio}: {TITOLI[g.criterio]} — {g.stato}", "", *righe, ""]
    testo.append(esito_complessivo(giudizi)[1])
    return "\n".join(testo) + "\n"


class BancoReale(EsecutoreReale, Banco):
    def meta(self, run_id: str) -> dict | None:
        try:
            return json.loads((self.cartella_dati / run_id / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def riga(self, run_id: str) -> dict:
        meta = self.meta(run_id)
        if not meta:  # run.py ha creato la cartella ma si è fermato prima di scrivere meta.json, o il file è a metà
            perche = "meta.json manca o non si legge"
            return {"valido": 0, "motivo": perche, "problemi": perche}
        return risultati.riga_del_run(self.cartella_dati / run_id, meta, self.parametri)

    def confronta(self, run_a: str, run_b: str) -> dict:
        return ripetibilita.confronta(self.cartella_dati / run_a, self.cartella_dati / run_b, self.parametri)

    def svuota(self, lavoratori: int) -> str | None:
        prima = set(self.cartella_dati.iterdir()) if self.cartella_dati.is_dir() else set()
        subprocess.run([sys.executable, str(RADICE / "harness" / "capacita" / "svuotamento.py"),
                        "--lavoratori", str(lavoratori), "--ambiente", self.ambiente])
        nuove = sorted(c.name for c in (set(self.cartella_dati.iterdir()) if self.cartella_dati.is_dir() else set()) - prima
                       if c.is_dir() and c.name.startswith(f"svuotamento-V3-{lavoratori}w-"))
        return nuove[-1] if nuove else None

    def capacita(self, cartella: str) -> dict | None:
        try:
            return json.loads((self.cartella_dati / cartella / "capacita_worker.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def eventi(self, run_id: str) -> list[dict]:
        try:
            return risultati.leggi_colonne(self.cartella_dati / run_id / "events.csv", ["ts", "motivo", "oggetto", "messaggio"])
        except risultati.ErroreDati:
            return []

    def worker_pronti(self, run_id: str) -> list[tuple[float, float]]:
        return risultati.worker_pronti(self.cartella_dati / run_id)


def leggi_criteri(testo: str) -> set[int]:
    try:
        criteri = {int(c) for c in testo.split(",") if c.strip()}
    except ValueError:
        criteri = set()
    if not criteri or not criteri <= set(TITOLI):
        raise argparse.ArgumentTypeError(f"«{testo}»: numeri da 1 a 5 separati da virgole")
    return criteri


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--criteri", type=leggi_criteri, default=set(TITOLI), help="es. 1,3 (predefinito: tutti)")
    parser.add_argument("--ambiente", default=None, help="cartella di data/ (predefinita: verifica-m4-<ora>)")
    a = parser.parse_args()
    inizio = datetime.now().strftime("%Y%m%d-%H%M%S")
    ambiente = a.ambiente or f"verifica-m4-{inizio}"
    parametri = campagna.leggi_parametri()
    banco = BancoReale(parametri, ambiente)
    banco.cartella_dati.mkdir(parents=True, exist_ok=True)
    print(f"verifica M4: criteri {', '.join(map(str, sorted(a.criteri)))}; file in {banco.cartella_dati}")
    try:
        giudizi = verifica(banco, parametri, a.criteri)
    except campagna.ErroreCampagna as errore:
        sys.exit(f"errore: {errore}")
    testo = riassunto(giudizi, " ".join(["python", *sys.argv]), campagna.modulo_run.info_commit(), inizio,
                      datetime.now().strftime("%Y%m%d-%H%M%S"))
    (banco.cartella_dati / "verifica-m4.md").write_text(testo, encoding="utf-8")
    print("\n" + testo)
    sys.exit(esito_complessivo(giudizi)[0])


if __name__ == "__main__":
    main()
