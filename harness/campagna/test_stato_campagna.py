"""Prove di `stato_campagna.py` su campagne finte: l'esecutore finto di test_campagna e i run finti di test_risultati.

    pytest -q harness/campagna
"""

import json

import pytest

import campagna
import stato_campagna
from test_campagna import Finto, nuova, parametri
from test_risultati import PARAMETRI, run_finto

PER_IL_CONFRONTO = PARAMETRI | {"ripetibilita": {"tolleranza_mediane_percentuale": 10, "tolleranza_fermo_s": 1}}


def finisci(c):
    while c.stato["coda"]:
        c.blocco()


def per_configurazione(stato):
    return {r["configurazione"]: r for r in stato_campagna.conta(stato)}


def test_i_validi_per_configurazione_coincidono_con_il_conto_a_mano(tmp_path):
    finto = Finto()
    c = nuova(tmp_path, parametri(ore=0.5), finto)
    c.blocco()  # un blocco solo: la campagna è a metà
    a_mano = [configurazione for n, configurazione, _ in finto.lanciati if n]  # senza il run di controllo
    righe = per_configurazione(c.stato)
    assert {k: r["validi"] for k, r in righe.items()} == {k: a_mano.count(k) for k in righe}
    assert sum(r["validi"] for r in righe.values()) == len(a_mano) > 0
    assert sum(r["in_coda"] for r in righe.values()) == 10 - len(a_mano)
    testo, anomalie = stato_campagna.rapporto(c.stato, tmp_path, PER_IL_CONFRONTO)
    assert f"**Validi: {len(a_mano)} su 10 attesi** (10 nel piano, 0 tagliati)" in testo
    assert anomalie == []  # i run ancora da fare non sono un'anomalia


def test_un_run_rifatto_conta_una_volta_sola(tmp_path):
    c = nuova(tmp_path, esecutore=Finto(esiti={"F1 V2": [("completato con problemi", False)]}))
    finisci(c)
    assert per_configurazione(c.stato)["F1 V2"]["validi"] == per_configurazione(c.stato)["F1 V2"]["piano"] == 3
    [scarto] = stato_campagna.scartati(c.stato)
    assert (scarto["configurazione"], scarto["motivo"], scarto["tentativo"]) == ("F1 V2", "un motivo", "1 di 1")
    assert scarto["conta"] and scarto["poi_valido"]


def test_un_tentativo_da_esaminare_non_conta_verso_il_limite(tmp_path):
    c = nuova(tmp_path, esecutore=Finto(esiti={"F1 V2": [("CPU alta a riposo", None)]}))
    finisci(c)
    [scarto] = stato_campagna.scartati(c.stato)
    assert scarto["stato"] == "CPU alta a riposo" and not scarto["conta"] and scarto["poi_valido"]


def test_un_run_di_controllo_scartato_si_vede(tmp_path):
    c = nuova(tmp_path, esecutore=Finto(controllo=("reset fallito", None)))
    c.blocco()
    [scarto] = stato_campagna.scartati(c.stato)
    assert scarto["n"] == 0 and scarto["tentativo"] is None and scarto["conta"] is None
    testo, _ = stato_campagna.rapporto(c.stato, tmp_path, PER_IL_CONFRONTO)
    assert "| controllo | — | 1 |" in testo


def test_i_run_tagliati_non_sono_piu_attesi(tmp_path):
    c = nuova(tmp_path, parametri(ore=0.5))
    c.blocco()
    via = sorted(n for n in c.stato["coda"] if c.piano[n].configurazione == "F4 V3")
    c.stato["coda"] = [n for n in c.stato["coda"] if n not in via]

    # spariti dalla coda senza che nessuno l'abbia annotato: restano attesi, e si dice quali sono
    testo, anomalie = stato_campagna.rapporto(c.stato, tmp_path, PER_IL_CONFRONTO)
    assert via and per_configurazione(c.stato)["F4 V3"]["mancanti"] == len(via)
    elenco = ", ".join(str(n) for n in via)
    assert anomalie == [f"run mancanti dalla coda e non annotati in `tagliati` (D0025): n. {elenco}"]
    assert f"su 10 attesi** (10 nel piano, 0 tagliati)" in testo and f"Mancanti senza nota: {len(via)}." in testo

    c.stato["tagliati"] = [{"n": n, "data": "2026-12-14", "motivo": "tempo"} for n in via]
    testo, anomalie = stato_campagna.rapporto(c.stato, tmp_path, PER_IL_CONFRONTO)
    assert anomalie == []
    assert per_configurazione(c.stato)["F4 V3"]["tagliati"] == len(via)
    assert f"su {10 - len(via)} attesi** (10 nel piano, {len(via)} tagliati)" in testo
    assert "| 2026-12-14 | tempo |" in testo


def test_tagliati_deve_corrispondere_ai_run_tolti_dalla_coda(tmp_path):
    c = nuova(tmp_path, parametri(ore=0.5))
    c.blocco()
    tolto, rimasto = c.stato["coda"][:2]
    valido = min(stato_campagna.validi(c.stato))
    c.stato["coda"].remove(tolto)
    c.stato["tagliati"] = [{"n": n, "data": "2026-12-14", "motivo": "tempo"} for n in (rimasto, valido)]

    _, anomalie = stato_campagna.rapporto(c.stato, tmp_path, PER_IL_CONFRONTO)
    assert anomalie == [
        f"run mancanti dalla coda e non annotati in `tagliati` (D0025): n. {tolto}",
        "run annotati in `tagliati` ma non tolti (ancora in coda, già validi o fuori dal piano): "
        f"n. {min(rimasto, valido)}, {max(rimasto, valido)}",
    ]


@pytest.mark.parametrize("campo", [{"data": "2026-12-14", "motivo": "tempo"}, [{"n": 1}], ["1"]]
                         + [[{"n": 1, "data": data, "motivo": "tempo"}]
                            for data in ("ieri", 12, "14/12/2026", "20261214", "2026-13-40")])
def test_tagliati_fuori_formato_si_segnala(tmp_path, campo):
    c = nuova(tmp_path, parametri(ore=0.5))
    c.stato["tagliati"] = campo
    _, anomalie = stato_campagna.rapporto(c.stato, tmp_path, PER_IL_CONFRONTO)
    assert anomalie == ["`tagliati` in campagna.json non ha il formato di D0025: una lista di {n, data, motivo}, "
                        "con la data AAAA-MM-GG"]


def tre_blocchi(tmp_path):
    c = nuova(tmp_path, parametri(ore=0.2))
    for _ in range(3):
        c.blocco()
    return c, [e["run_id"] for e in c.stato["eseguiti"] if e["n"] == 0]


def test_ogni_run_di_controllo_si_confronta_con_il_primo(tmp_path):
    c, [primo, secondo, terzo] = tre_blocchi(tmp_path)
    run_finto(tmp_path / primo, latenza_s=0.050)
    run_finto(tmp_path / secondo, latenza_s=0.052)  # 4 %
    run_finto(tmp_path / terzo, latenza_s=0.070)    # 33 %
    _, confronti = stato_campagna.controlli(c.stato, tmp_path, PER_IL_CONFRONTO)
    assert [(r["run_id"], r["entro"]) for r in confronti] == [(secondo, True), (terzo, False)]
    testo, anomalie = stato_campagna.rapporto(c.stato, tmp_path, PER_IL_CONFRONTO)
    assert anomalie == ["il run di controllo del blocco 3 è fuori tolleranza"]
    assert "mediana latenza del client (s) | 0,0500 | 0,0700 |" in testo


def test_se_e_il_primo_controllo_a_essere_strano_lo_dice_il_confronto_con_il_precedente(tmp_path):
    c, [primo, secondo, terzo] = tre_blocchi(tmp_path)
    run_finto(tmp_path / primo, latenza_s=0.070)
    run_finto(tmp_path / secondo, latenza_s=0.050)
    run_finto(tmp_path / terzo, latenza_s=0.051)  # 2 % dal precedente, 27 % dal primo
    _, [al_secondo, al_terzo] = stato_campagna.controlli(c.stato, tmp_path, PER_IL_CONFRONTO)
    assert not al_secondo["entro"] and not al_terzo["entro"]
    assert not all(p["entro"] for p in al_secondo["precedente"].values())  # il precedente è il primo
    assert all(p["entro"] for p in al_terzo["precedente"].values())
    testo, anomalie = stato_campagna.rapporto(c.stato, tmp_path, PER_IL_CONFRONTO)
    assert anomalie == [f"il run di controllo del blocco {b} è fuori tolleranza" for b in (2, 3)]
    latenza = [riga for riga in testo.splitlines() if "mediana latenza del client" in riga]
    assert latenza[0].endswith("(fuori) |") and latenza[1].endswith("| no | 2,0 % |")


def test_un_run_di_controllo_senza_i_dati_non_e_confrontabile(tmp_path):
    c, [primo, _, _] = tre_blocchi(tmp_path)
    run_finto(tmp_path / primo)
    testo, anomalie = stato_campagna.rapporto(c.stato, tmp_path, PER_IL_CONFRONTO)
    assert len(anomalie) == 2 and "non confrontabile" in testo


def test_i_codici_di_uscita_e_il_piano_salvato(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(campagna, "RADICE", tmp_path)
    monkeypatch.setattr(campagna, "leggi_parametri", lambda: PER_IL_CONFRONTO)  # senza `matrice` né PyYAML
    with pytest.raises(SystemExit) as uscita:
        stato_campagna.main([])
    assert uscita.value.code == 2  # la campagna non c'è

    cartella = tmp_path / "data" / "campagna"
    nuova(cartella)
    with pytest.raises(SystemExit) as uscita:
        stato_campagna.main([])
    assert uscita.value.code == 0
    assert "**Validi: 0 su 10 attesi**" in capsys.readouterr().out
    assert json.loads((cartella / "campagna.json").read_text())["eseguiti"] == []  # legge e basta
