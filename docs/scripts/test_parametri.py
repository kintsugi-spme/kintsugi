"""Il controllo delle macro dove non si usano (parametri.py, macro_vietate)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parametri  # noqa: E402

MACRO = r"\parametro{run_totali}"


def scrivi(docs, percorso, macro):
    file = docs / percorso
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("testo " + MACRO * macro, encoding="utf-8")


@pytest.mark.parametrize("percorso", ["chapters/decisioni/D9999-nuova.tex", "chapters/08-previsioni.tex",
                                      "sintesi/05-previsioni.tex", "frontmatter/scheda-documento.tex"])
def test_una_macro_dove_non_si_usa_si_segnala(tmp_path, percorso):
    scrivi(tmp_path, percorso, 1)
    errori = parametri.macro_vietate(tmp_path)
    assert len(errori) == 1 and percorso.rsplit("/", 1)[-1] in errori[0]


def test_le_schede_vecchie_tengono_le_loro_ma_non_ne_prendono_altre(tmp_path):
    percorso, ammesse = next(iter(parametri.MACRO_GIA_PRESENTI.items()))
    scrivi(tmp_path, percorso, ammesse)
    assert parametri.macro_vietate(tmp_path) == []
    scrivi(tmp_path, percorso, ammesse + 1)
    assert len(parametri.macro_vietate(tmp_path)) == 1


def test_negli_altri_capitoli_le_macro_si_usano(tmp_path):
    scrivi(tmp_path, "chapters/07-misura.tex", 3)
    assert parametri.macro_vietate(tmp_path) == []


def test_i_numeri_ammessi_sono_quelli_delle_schede_di_oggi():
    # Se una scheda perde delle macro, il suo numero in MACRO_GIA_PRESENTI si abbassa: così non se ne possono rimettere.
    for percorso, ammesse in parametri.MACRO_GIA_PRESENTI.items():
        assert (parametri.DOCS / percorso).read_text(encoding="utf-8").count("\\parametro{") == ammesse, percorso


def test_i_run_di_aws_sono_giri_per_configurazioni():
    v = parametri.valori()
    configurazioni = parametri.yaml.safe_load(parametri.FILE_YAML.read_text(encoding="utf-8"))["aws"]["configurazioni"]
    assert len(set(configurazioni)) == len(configurazioni)
    assert v["aws_run_totali"] == v["aws_giri"] * len(configurazioni)
    assert v["aws_giri"] % v["aws_giri_per_sessione"] == 0
