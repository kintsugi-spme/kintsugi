"""Prove di `verifica_m4.py` con un banco finto: nessun cluster, nessun run.py, nessuno svuotamento.

    pytest -q harness/campagna
"""

import argparse

import pytest

import verifica_m4  # prima: mette analysis/ nel percorso
from campagna import Esito
from test_campagna import parametri as parametri_campagna
from verifica_m4 import DA_SPIEGARE, FALLITO, OK

RITMO_BUONO = {"valido": True, "dettaglio": "ritmo medio +0,1 % dal chiesto, 0 finestre su 24 fuori"}
GUASTO = "2026-12-07T14:59:24.182+00:00"
FAILOVER = {"ts": "2026-12-07T14:59:24.000+00:00", "motivo": "FailoverTarget", "oggetto": "Cluster/db",
            "messaggio": "Failing over from db-1 to db-2"}
SCALATURA = [(0, 1), (60, 1), (120, 5), (180, 10), (240, 5), (300, 1)]  # worker pronti: dal minimo al massimo e ritorno


def parametri():
    p = parametri_campagna()
    p["capacita"] |= {"capacita_3_worker_ordini_s": 53.0, "capacita_10_worker_ordini_s": 176.7}
    p["ripetibilita"] = {"tolleranza_mediane_percentuale": 10, "tolleranza_fermo_s": 1}
    return p


def meta(ritmo=RITMO_BUONO, valido=True, motivi=(), reset=None):
    return {"stato": "completato", "guasto_ts": GUASTO,
            "reset": {"durata_s": 49.2, "problemi": []} if reset is None else reset,
            "criteri_di_validita": {"valido": valido, "motivi": list(motivi), "criteri": {"ritmo": ritmo}}}


class Finto(verifica_m4.Banco):
    """Ogni run vale, con il ritmo a posto e il fermo di 1,4 s; ogni F4 di V4 ha il suo failover e ogni W2 di V5 sale e
    scende. `meta`, `fermi`, `capacita`, `eventi`, `worker` e `righe` cambiano i run che si vuole."""

    def __init__(self, non_validi=(), metas=None, fermi=None, capacita=None, ripetibili=True, eventi=None, worker=None,
                 righe=None):
        self.non_validi, self.metas, self.fermi = set(non_validi), metas or {}, fermi or {}
        self.ritmi = {1: 17.9, 3: 53.4, 10: 177.0} if capacita is None else capacita
        self.ripetibili, self.chiamate = ripetibili, []
        self.eventi_di, self.worker_di, self.righe_di = eventi or {}, worker or {}, righe or {}

    def accendi(self, versione):
        self.chiamate.append(f"make {versione}")

    def esegui(self, r):
        run_id = f"{r.configurazione.replace(' ', '-')}-r{r.ripetizione}"
        self.chiamate.append(run_id)
        if run_id in self.non_validi:
            return Esito(run_id, 1, "completato con problemi", False, False, "cpu")
        return Esito(run_id, 0, "completato", True, True, None)

    def meta(self, run_id):
        return self.metas.get(run_id, meta())

    def riga(self, run_id):
        riga = {"fermo_accettazione_s": self.fermi.get(run_id, 1.4), "problemi": "", "valido": 1, "motivo": "",
                "ordini_persi": 3, "worker_secondi_w2": 612.5}
        return riga | self.righe_di.get(run_id, {})

    def eventi(self, run_id):
        return self.eventi_di.get(run_id, [FAILOVER])

    def worker_pronti(self, run_id):
        return self.worker_di.get(run_id, SCALATURA)

    def confronta(self, a, b):
        return {"a": a, "b": b, "guasto": "", "ripetibili": self.ripetibili,
                "confronti": [{"grandezza": "mediana_end_to_end_s", "a": 0.02, "b": 0.021, "differenza": 4.9, "unita": "%",
                               "limite": 10, "entro": self.ripetibili}]}

    def svuota(self, lavoratori):
        self.chiamate.append(f"svuota {lavoratori}")
        return f"svuotamento-V3-{lavoratori}w-x" if lavoratori in self.ritmi else None

    def capacita(self, cartella):
        lavoratori = int(cartella.split("-")[2][:-1])
        return {"ritmo": self.ritmi[lavoratori], "problemi": []}


def giudica(banco, criteri=frozenset({1, 2, 3, 4, 5})):
    return {g.criterio: g for g in verifica_m4.verifica(banco, parametri(), set(criteri), lambda _: None)}


def test_tutto_a_posto():
    banco = Finto()
    g = giudica(banco)
    assert [g[c].stato for c in range(1, 6)] == [OK] * 5
    assert banco.chiamate == ["make V2", "W1-V2-r1", "F1-V2-r1", "W1-V2-r2", "F1-V2-r2", "F1-V2-r3", "make V1", "F4-V1-r1",
                              "make V4a", "F4-V4a-r1", "F4-V4a-r2", "make V4s", "F4-V4s-r1", "F4-V4s-r2", "make V5", "W2-V5-r1",
                              "make V3", "svuota 1", "make V3", "svuota 3", "make V3", "svuota 10"]
    assert verifica_m4.esito_complessivo(list(g.values()))[0] == 0


def test_criterio_4_dice_cosa_ha_visto():
    g = giudica(Finto(), {4})[4]
    assert g.stato == OK and len(g.righe) == 5
    assert g.righe[0] == ("F4-V4a-r1: Failing over from db-1 to db-2; reset prima del run senza problemi in 49.2 s; "
                          "fermo dell'accettazione 1.4 s, 3 ordini persi")
    assert g.righe[4] == ("W2-V5-r1: worker pronti: 1 all'inizio, al massimo 10, 1 alla fine (minimo 1); 612.5 worker-secondi")


def test_solo_il_criterio_4_ricrea_v4_una_volta_sola_per_modalita():
    banco = Finto()
    giudica(banco, {4})
    # il reset del secondo run viene dopo il failover del primo: tra i due non si ricrea il cluster
    assert banco.chiamate == ["make V4a", "F4-V4a-r1", "F4-V4a-r2", "make V4s", "F4-V4s-r1", "F4-V4s-r2", "make V5", "W2-V5-r1"]


def test_v4_senza_failover_dopo_il_guasto():
    prima_del_guasto = FAILOVER | {"ts": "2026-12-07T14:53:10.000+00:00"}  # il failover di un run di prima
    senza_evento = {"F4-V4a-r1": [], "F4-V4s-r2": [prima_del_guasto]}
    g = giudica(Finto(eventi=senza_evento), {4})[4]
    assert g.stato == FALLITO
    assert [("NON VA: nessun evento FailoverTarget dopo il guasto" in r) for r in g.righe] == [True, False, False, True, False]


def test_v4_il_secondo_run_non_vale_se_il_reset_dopo_il_failover_ha_problemi():
    reset_guasto = meta(reset={"durata_s": 90.0, "problemi": ["il primario è su calcolo"]})
    g = giudica(Finto(metas={"F4-V4a-r2": reset_guasto}), {4})[4]
    assert g.stato == FALLITO and "il reset ha avuto problemi: il primario è su calcolo" in g.righe[1]


def test_run_di_v4_o_v5_non_valido_o_senza_cartella():
    g = giudica(Finto(righe={"F4-V4s-r1": {"valido": 0, "motivo": "memoria: OOMKilled"}}), {4})[4]
    assert g.stato == FALLITO and "il run non vale (memoria: OOMKilled): va rifatto" in g.righe[2]
    banco = Finto()
    banco.esegui = lambda r: Esito(None, 1, None, False, None, "senza cartella")
    g = giudica(banco, {4})[4]
    assert g.stato == FALLITO and g.righe[0] == "F4 V4a, run 1: run.py non ha creato la cartella del run"


def test_v4_senza_fermo():
    g = giudica(Finto(righe={"F4-V4a-r1": {"fermo_accettazione_s": None, "problemi": "nessun ripristino"}}), {4})[4]
    assert g.stato == FALLITO and "il fermo non si calcola (nessun ripristino)" in g.righe[0]


@pytest.mark.parametrize("serie, cosa", [
    ([(0, 1), (60, 1), (120, 1), (300, 1)], "i worker non sono mai saliti sopra il minimo"),
    ([(0, 1), (60, 10), (300, 4)], "a fine run restano 4 worker: non sono tornati al minimo"),
    ([(0, 3), (60, 10), (300, 1)], "il run parte da 3 worker e non dal minimo (1)"),
    ([], "prometheus.csv non ha la serie dei worker pronti")])
def test_v5_che_non_scala_o_non_torna_al_minimo(serie, cosa):
    g = giudica(Finto(worker={"W2-V5-r1": serie}), {4})[4]
    assert g.stato == FALLITO and cosa in g.righe[4]


def test_v5_senza_worker_secondi():
    g = giudica(Finto(righe={"W2-V5-r1": {"worker_secondi_w2": None, "problemi": "worker: serie mancante"}}), {4})[4]
    assert g.stato == FALLITO and "i worker-secondi non si calcolano (worker: serie mancante)" in g.righe[4]


def banco_su(cartella):
    """Il banco vero, che legge i file dei run da `cartella`."""
    banco = verifica_m4.BancoReale(parametri(), "prova")
    banco.cartella_dati = cartella
    return banco


@pytest.mark.parametrize("meta_scritto", [None, '{"stato":'])  # il file manca, o è rimasto a metà
def test_un_run_senza_meta_non_interrompe_la_verifica_ma_va_rifatto(tmp_path, meta_scritto):
    (tmp_path / "F4-V4a-r1").mkdir()
    if meta_scritto:
        (tmp_path / "F4-V4a-r1" / "meta.json").write_text(meta_scritto, encoding="utf-8")
    g = verifica_m4.criterio_4([("F4 V4a", 1, "F4-V4a-r1")], banco_su(tmp_path), parametri())
    assert g.stato == FALLITO and "il run non vale (meta.json manca o non si legge): va rifatto" in g.righe[0]
    fatti = {n: "F4-V4a-r1" for n in verifica_m4.RUN_F1}
    assert verifica_m4.criterio_3(fatti, banco_su(tmp_path)).stato == FALLITO


@pytest.mark.parametrize("istanze, cosa", [((), "0 serie"), (("a", "b"), "2 serie")])
def test_v5_dice_quante_serie_dei_worker_ha_trovato(tmp_path, istanze, cosa):
    (tmp_path / "W2-V5-r1").mkdir()
    righe = ["ts,metrica,etichette,valore"] + [f"2026-12-07T15:00:00+00:00,kube_deployment_status_replicas_ready,"
                                                 f"deployment=worker;instance={i},1" for i in istanze]
    (tmp_path / "W2-V5-r1" / "prometheus.csv").write_text("\n".join(righe) + "\n", encoding="utf-8")
    _, guai = verifica_m4.scalatura_di_v5(banco_su(tmp_path), "W2-V5-r1", {"worker_secondi_w2": 1.0}, parametri())
    assert len(guai) == 1 and cosa in guai[0] and "deployment worker" in guai[0]


def test_un_fermo_fuori_dalla_previsione_va_spiegato_ma_non_ferma():
    g = giudica(Finto(fermi={"F1-V2-r2": 0.518}), {1, 2, 3, 5})
    assert g[3].stato == DA_SPIEGARE and any("0.518 s" in r and "spiegata" in r for r in g[3].righe)
    codice, testo = verifica_m4.esito_complessivo(list(g.values()))
    assert codice == 0 and "1 punto da spiegare" in testo


def test_ripetibilita_fuori_tolleranza():
    g = giudica(Finto(ripetibili=False), {1})
    assert g[1].stato == FALLITO and any("NON ripetibili" in r for r in g[1].righe)


def test_ritmo_fuori_tolleranza_nel_run_f4_su_v1():
    fuori = meta(ritmo={"valido": False, "dettaglio": "3 finestre su 24 fuori da ±5 %"}, valido=False, motivi=["ritmo"])
    g = giudica(Finto(metas={"F4-V1-r1": fuori}), {2})
    assert g[2].stato == FALLITO and g[2].righe[-1] == "F4-V1-r1: 3 finestre su 24 fuori da ±5 %"


def test_ritmo_buono_ma_run_non_valido_va_rifatto():
    g = giudica(Finto(metas={"F1-V2-r3": meta(valido=False, motivi=["cpu: CPU al 99 %"])}), {2})
    assert g[2].stato == FALLITO and any("va rifatto" in r and "cpu" in r for r in g[2].righe)


def test_ritmo_che_manca_in_meta():
    g = giudica(Finto(metas={"F1-V2-r1": {"stato": "completato"}}), {2})
    assert g[2].stato == FALLITO and any("non c'è" in r for r in g[2].righe)


def test_sequenza_interrotta():
    banco = Finto(non_validi={"F1-V2-r1"})
    g = giudica(banco, {1, 2, 3})
    assert [g[c].stato for c in (1, 2, 3)] == [FALLITO, FALLITO, FALLITO]
    assert banco.chiamate == ["make V2", "W1-V2-r1", "F1-V2-r1", "make V1", "F4-V1-r1"]  # F4 su V1 si fa lo stesso


def test_capacita_fuori_tolleranza_o_senza_misura():
    g = giudica(Finto(capacita={1: 17.9, 3: 53.4, 10: 150.0}), {5})
    assert g[5].stato == FALLITO and g[5].righe[2].endswith("FUORI")  # 150 contro 176,7: 16 %
    assert "8.38 volte μ1" in g[5].righe[3]
    g = giudica(Finto(capacita={1: 17.9, 3: 53.4}), {5})
    assert g[5].stato == FALLITO and "nessuna cartella" in g[5].righe[2]


def test_il_riassunto_per_il_diario():
    giudizi = verifica_m4.verifica(Finto(fermi={"F1-V2-r1": 0.6}), parametri(), {1, 3}, lambda _: None)
    testo = verifica_m4.riassunto(giudizi, "python verifica_m4.py --criteri 1,3", {"commit": "abc"}, "20261205-100000",
                                  "20261205-103000")
    assert "- Comando: `python verifica_m4.py --criteri 1,3`" in testo and "- W1-V2-r1:" not in testo
    assert "## Criterio 3: F1 su V2: fermo e previsione (#122) — da spiegare" in testo
    assert "| Grandezza | W1-V2-r1 | W1-V2-r2 |" in testo
    assert testo.rstrip().endswith("criteri di M4 soddisfatti, con 1 punto da spiegare nel diario")


def test_scelta_dei_criteri():
    assert verifica_m4.leggi_criteri("1, 3") == {1, 3}
    for sbagliato in ("", "6", "uno"):
        with pytest.raises(argparse.ArgumentTypeError):
            verifica_m4.leggi_criteri(sbagliato)
