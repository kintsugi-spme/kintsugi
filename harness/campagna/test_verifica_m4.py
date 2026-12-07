"""Prove di `verifica_m4.py` con un banco finto: nessun cluster, nessun run.py, nessuno svuotamento.

    pytest -q harness/campagna
"""

import argparse

import pytest

import verifica_m4  # prima: mette analysis/ nel percorso
from campagna import Esito
from test_campagna import parametri as parametri_campagna
from verifica_m4 import DA_SPIEGARE, FALLITO, IN_ATTESA, OK

RITMO_BUONO = {"valido": True, "dettaglio": "ritmo medio +0,1 % dal chiesto, 0 finestre su 24 fuori"}


def parametri():
    p = parametri_campagna()
    p["capacita"] |= {"capacita_3_worker_ordini_s": 53.0, "capacita_10_worker_ordini_s": 176.7}
    p["ripetibilita"] = {"tolleranza_mediane_percentuale": 10, "tolleranza_fermo_s": 1}
    return p


def meta(ritmo=RITMO_BUONO, valido=True, motivi=()):
    return {"stato": "completato", "criteri_di_validita": {"valido": valido, "motivi": list(motivi), "criteri": {"ritmo": ritmo}}}


class Finto(verifica_m4.Banco):
    """Ogni run vale, con il ritmo a posto e il fermo di 1,4 s; `meta`, `fermi` e `capacita` cambiano i run che si vuole."""

    def __init__(self, non_validi=(), metas=None, fermi=None, capacita=None, ripetibili=True):
        self.non_validi, self.metas, self.fermi = set(non_validi), metas or {}, fermi or {}
        self.ritmi = {1: 17.9, 3: 53.4, 10: 177.0} if capacita is None else capacita
        self.ripetibili, self.chiamate = ripetibili, []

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
        return {"fermo_accettazione_s": self.fermi.get(run_id, 1.4), "problemi": ""}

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


def test_tutto_a_posto_tranne_v4_e_v5_che_aspettano():
    banco = Finto()
    g = giudica(banco)
    assert [g[c].stato for c in range(1, 6)] == [OK, OK, OK, IN_ATTESA, OK]
    assert banco.chiamate == ["make V2", "W1-V2-r1", "F1-V2-r1", "W1-V2-r2", "F1-V2-r2", "F1-V2-r3", "make V1", "F4-V1-r1",
                              "make V3", "svuota 1", "make V3", "svuota 3", "make V3", "svuota 10"]
    assert verifica_m4.esito_complessivo(list(g.values()))[0] == 1  # V4 e V5 in attesa: M4 non passa
    # run.py sa già fare V4 e V5 (#129, #130): resta in attesa solo il controllo di failover e scalatura
    assert g[4].righe[:3] == [f"{c}: run.py lo sa fare" for c in ("F4 V4a", "F4 V4s", "W2 V5")]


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


def test_solo_il_criterio_4_non_lancia_nulla():
    banco = Finto()
    assert giudica(banco, {4})[4].stato == IN_ATTESA and banco.chiamate == []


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
