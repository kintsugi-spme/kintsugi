"""Prove della copia dei dati da AWS (#204), senza cluster: la macchina di JMeter è una cartella.

    pytest -q deploy/aws
"""
import json
import shutil
import subprocess
import sys

import pytest

import dati


@pytest.fixture
def macchina(tmp_path, monkeypatch):
    """`macchina` esegue i comandi in locale, con /lavoro/kintsugi in una cartella temporanea."""
    lontano, qui = tmp_path / "lontano", tmp_path / "qui"
    for c in (lontano / "data", lontano / "harness" / "archivio", lontano / "bin", qui / "data"):
        c.mkdir(parents=True)
    shutil.copy(dati.RADICE / "harness/archivio/archivio.py", lontano / "harness/archivio/archivio.py")
    (lontano / "bin" / "python").symlink_to(sys.executable)

    def esegui(comando, **opzioni):
        comando = f'export PATH="{lontano}/bin:$PATH"; ' + comando.replace(dati.LONTANO, str(lontano))
        return subprocess.run(["bash", "-c", comando], check=True, **opzioni)
    monkeypatch.setattr(dati, "macchina", esegui)
    monkeypatch.setattr(dati, "RADICE", qui)
    return lontano / "data", qui / "data"


def run_finto(cartella, nome, file=3):
    (cartella / nome).mkdir(parents=True)
    (cartella / nome / "meta.json").write_text("{}")
    for i in range(file - 1):
        (cartella / nome / f"{i}.csv").write_text(nome)


def test_copia_aggiunge_i_run_nuovi_e_lascia_quelli_della_prima_sessione(macchina):
    lontano, qui = macchina
    run_finto(qui / "aws", "run-1")
    run_finto(lontano / "aws", "run-2")
    (qui / "aws" / "campagna.json").write_text('{"coda": [1, 2]}')
    (lontano / "aws" / "campagna.json").write_text('{"coda": [2]}')
    dati.copia("aws")
    dati.copia("aws")  # si può ripetere
    assert sorted(c.name for c in (qui / "aws").iterdir() if c.is_dir()) == ["run-1", "run-2"]
    assert json.loads((qui / "aws" / "campagna.json").read_text()) == {"coda": [2]}
    assert [p.name for p in qui.iterdir()] == ["aws"]  # nessun file temporaneo
    dati.controlla()


def test_un_run_copiato_a_meta_si_sostituisce(macchina):
    lontano, qui = macchina
    run_finto(qui / "aws", "run-1", file=1)
    run_finto(lontano / "aws", "run-1", file=3)
    dati.copia("aws")
    assert len(list((qui / "aws" / "run-1").iterdir())) == 3


def test_non_si_distrugge_con_dei_run_non_copiati(macchina):
    lontano, qui = macchina
    run_finto(lontano / "aws", "run-1")
    run_finto(lontano / "aws-prova", "run-2")
    run_finto(qui / "aws", "run-1")
    with pytest.raises(dati.ErroreDati, match=r"1 run non sono ancora sul computer.*aws-prova/run-2"):
        dati.controlla()


def test_senza_run_si_puo_distruggere(macchina):
    dati.controlla()


def test_riporta_la_coda_solo_su_una_macchina_nuova(macchina):
    lontano, qui = macchina
    with pytest.raises(dati.ErroreDati):
        dati.riporta("aws")
    (qui / "aws").mkdir()
    (qui / "aws" / "campagna.json").write_text('{"coda": [3, 4]}')
    dati.riporta("aws")
    assert json.loads((lontano / "aws" / "campagna.json").read_text()) == {"coda": [3, 4]}
    with pytest.raises(subprocess.CalledProcessError):
        dati.riporta("aws")  # non si riscrive una coda già andata avanti
