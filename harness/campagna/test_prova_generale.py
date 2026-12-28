"""Prove del controllo della prova generale su AWS (#204).

    pytest -q harness/campagna
"""
import csv
import json

import pytest

import prova_generale as pg

PARAMETRI = {"capacita": {"soglia_cpu_computer_percentuale": 70}, "aws": {"configurazioni": ["W1 V2", "F1 V3"]}}


def meta(versione, guasto, cpu=30.0):
    return {"versione": versione, "guasto": guasto, "carico": {"nome": "W1"}, "ripetizione": 1,
            "criteri_di_validita": {"criteri": {"ritmo": {"valido": True}}},
            "aws": {"cpu_nodi": {"n1": {"cpu_media": cpu, "steal_media": 0.1}},
                    "orologi": {q: {"n1": {"scarto_s": 0.001}} for q in ("inizio", "fine")}}}


@pytest.fixture
def dati(tmp_path):
    righe = []
    for run_id, m in (("run-1", meta("V2", None)), ("run-2", meta("V3", "F1"))):
        (tmp_path / run_id).mkdir()
        for f in (*pg.FILE_SEMPRE, *(pg.FILE_GUASTO if m["guasto"] else ())):
            (tmp_path / run_id / f).write_text("x")
        (tmp_path / run_id / "meta.json").write_text(json.dumps(m))
        righe.append({"run_id": run_id, "valido": "1", "ordini_falliti": "0" if not m["guasto"] else "9"})
    (tmp_path / "run-2" / "guasto.json").write_text('{"ts_guasto": "x", "incertezza_s": 0.003}')
    (tmp_path / "run-2" / "alb.csv").write_text("ts,fonte,pod,ip,stato,motivo\nx,alb,p,1,healthy,\n")
    scrivi(tmp_path, righe)
    return tmp_path


def scrivi(cartella, righe):
    with open(cartella / "risultati.csv", "w", newline="") as f:
        w = csv.DictWriter(f, righe[0].keys())
        w.writeheader()
        w.writerows(righe)


def test_una_prova_completa_passa(dati):
    passa, testo = pg.verifica(dati, PARAMETRI)
    assert passa, testo


@pytest.mark.parametrize("rompi, atteso", [
    (lambda d: (d / "run-1" / "nodi.csv").unlink(), "manca nodi.csv"),
    (lambda d: (d / "run-1" / "meta.json").write_text(json.dumps(meta("V2", None, cpu=70.0))), "CPU media di n1 70 %"),
    (lambda d: scrivi(d, [{"run_id": "run-1", "valido": "1", "ordini_falliti": "2"}, {"run_id": "run-2", "valido": "1", "ordini_falliti": ""}]),
     "ordini falliti senza guasti: 2"),
    (lambda d: scrivi(d, [{"run_id": "run-1", "valido": "1", "ordini_falliti": "0"}, {"run_id": "run-2", "valido": "0", "ordini_falliti": ""}]),
     "F1 V3: nessun run valido"),
    (lambda d: (d / "run-2" / "alb.csv").write_text("ts,fonte,pod,ip,stato,motivo\nx,kubernetes,p,1,pronta,\n"), "stato delle copie nell'ALB"),
    (lambda d: (d / "run-2" / "guasto.json").write_text('{"ts_guasto": "x"}'), "guasto.json senza incertezza_s")])
def test_ogni_punto_mancato_ferma(dati, rompi, atteso):
    rompi(dati)
    passa, testo = pg.verifica(dati, PARAMETRI)
    assert not passa and atteso in "\n".join(testo)
