"""Prove di `ripetibilita.py` su run costruiti a mano (quelli di test_risultati.py): stesso esito entro la tolleranza.

    pytest -q analysis
"""

import json

import pytest

import ripetibilita
from test_risultati import PARAMETRI, run_finto

TOLLERANZE = PARAMETRI | {"ripetibilita": {"tolleranza_mediane_percentuale": 10, "tolleranza_fermo_s": 1}}


def due_run(tmp_path, opzioni_a=None, opzioni_b=None):
    a = run_finto(tmp_path / "20261203-100000-V2-a-W1-r1", **(opzioni_a or {}))
    b = run_finto(tmp_path / "20261203-110000-V2-b-W1-r2", **(opzioni_b or {}))
    return a, b


def confronto(tmp_path, opzioni_a=None, opzioni_b=None):
    return ripetibilita.confronta(*due_run(tmp_path, opzioni_a, opzioni_b), TOLLERANZE)


def test_mediane_entro_il_dieci_per_cento(tmp_path):
    esito = confronto(tmp_path, {"latenza_s": 0.050}, {"latenza_s": 0.054})  # 7,7 % della media
    assert esito["ripetibili"] and esito["guasto"] == ""
    latenza = {c["grandezza"]: c for c in esito["confronti"]}["mediana_latenza_client_s"]
    assert latenza["differenza"] == pytest.approx(100 * 0.004 / 0.052) and latenza["entro"]


def test_mediane_oltre_il_dieci_per_cento(tmp_path):
    esito = confronto(tmp_path, {"end_to_end_s": 0.020}, {"end_to_end_s": 0.024})  # 18 %
    assert not esito["ripetibili"]
    assert [c["entro"] for c in esito["confronti"]] == [False, True]  # end-to-end fuori, latenza uguale


def test_la_differenza_relativa_non_dipende_dall_ordine():
    assert ripetibilita.differenza_relativa(0.05, 0.06) == ripetibilita.differenza_relativa(0.06, 0.05)
    assert ripetibilita.differenza_relativa(0.0, 0.0) == 0.0


def test_fermi_entro_un_secondo_piu_le_incertezze(tmp_path):
    esito = confronto(tmp_path, {"guasto": "F1", "fermo_s": (120, 124.3)}, {"guasto": "F1", "fermo_s": (120, 125.0)})
    assert esito["ripetibili"] and esito["guasto"] == "F1"
    for c in esito["confronti"]:
        assert c["differenza"] == pytest.approx(0.7, abs=0.11)
        assert c["limite"] == pytest.approx(1.008)  # 1 s più 0,004 s di incertezza per run


def test_fermi_oltre_la_tolleranza(tmp_path):
    esito = confronto(tmp_path, {"guasto": "F1", "fermo_s": (120, 124.3)}, {"guasto": "F1", "fermo_s": (120, 125.6)})
    assert not esito["ripetibili"]


def test_l_incertezza_di_guasto_json_allarga_la_tolleranza(tmp_path):
    a, b = due_run(tmp_path, {"guasto": "F1", "fermo_s": (120, 124.3)}, {"guasto": "F1", "fermo_s": (120, 125.4)})
    assert not ripetibilita.confronta(a, b, TOLLERANZE)["ripetibili"]  # 1,1 s contro 1,008 s
    dati = json.loads((b / "guasto.json").read_text())
    (b / "guasto.json").write_text(json.dumps(dati | {"incertezza_s": 0.3}))  # un `kubectl delete` lento
    assert ripetibilita.confronta(a, b, TOLLERANZE)["ripetibili"]  # 1,1 s contro 1,304 s


def test_un_run_che_non_torna_disponibile_non_e_ripetibile(tmp_path):
    esito = confronto(tmp_path, {"guasto": "F1", "fermo_s": (120, 124.3)}, {"guasto": "F1", "fermo_s": (120, 1e9)})
    accettazione = esito["confronti"][0]
    assert not esito["ripetibili"] and accettazione["b"] is None and accettazione["differenza"] is None


def test_configurazioni_diverse_non_si_confrontano(tmp_path):
    with pytest.raises(ripetibilita.NonConfrontabili, match="guasto"):
        confronto(tmp_path, {}, {"guasto": "F1", "fermo_s": (120, 124.3)})


def test_varianti_diverse_non_si_confrontano(tmp_path):
    # le due configurazioni delle sonde di F7 hanno versione, carico e guasto uguali (#161): le distingue la variante
    f7 = {"guasto": "F7", "fermo_s": (120, 124.3)}
    with pytest.raises(ripetibilita.NonConfrontabili, match="variante sonde veloci e sonde standard"):
        confronto(tmp_path, f7 | {"variante": "sonde veloci"}, f7 | {"variante": "sonde standard"})


def test_un_run_non_valido_non_si_confronta(tmp_path):
    with pytest.raises(ripetibilita.NonConfrontabili, match="r2 non è valido"):
        confronto(tmp_path, {}, {"stato": "completato con problemi", "criteri": {"valido": False, "motivi": ["cpu"]}})


def test_senza_incertezza_in_guasto_json_non_si_confronta(tmp_path):
    a, b = due_run(tmp_path, {"guasto": "F1", "fermo_s": (120, 124.3)}, {"guasto": "F1", "fermo_s": (120, 124.5)})
    dati = json.loads((a / "guasto.json").read_text())
    del dati["incertezza_s"]
    (a / "guasto.json").write_text(json.dumps(dati))
    with pytest.raises(ripetibilita.NonConfrontabili, match="incertezza_s"):
        ripetibilita.confronta(a, b, TOLLERANZE)


def test_un_dato_che_manca_non_si_confronta(tmp_path):
    with pytest.raises(ripetibilita.NonConfrontabili, match="mediana"):
        confronto(tmp_path, {}, {"senza": ("db.csv",)})


def test_lo_stesso_run_due_volte_non_si_confronta(tmp_path):
    a = run_finto(tmp_path / "20261203-100000-V2-a-W1-r1")
    with pytest.raises(ripetibilita.NonConfrontabili, match="stesso run"):
        ripetibilita.confronta(a, a, TOLLERANZE)


def test_la_tabella_per_il_diario(tmp_path):
    esito = confronto(tmp_path, {"guasto": "F1", "fermo_s": (120, 124.3)}, {"guasto": "F1", "fermo_s": (120, 1e9)})
    testo = ripetibilita.tabella(esito)
    assert testo.splitlines()[0].startswith("| Grandezza | 20261203-100000-V2-a-W1-r1 |")
    assert "| fermo dell'accettazione (s) | 4,3" in testo and "| — | 1,008 s | no |" in testo
