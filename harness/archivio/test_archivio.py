"""Prove di `archivio.py` (issue #172) su cartelle finte, senza toccare `data/`.

    pytest -q harness/archivio
"""

import hashlib
import io
import os
import tarfile
from datetime import date

import pytest

import archivio
from archivio import Errore

OGGI = date(2026, 12, 20)


@pytest.fixture
def dati(tmp_path):
    """tmp/data/campagna con file annidati, un file vuoto e una cartella vuota."""
    campagna = tmp_path / "data" / "campagna"
    (campagna / "run-1").mkdir(parents=True)
    (campagna / "run-2" / "sotto").mkdir(parents=True)
    (campagna / "vuota").mkdir()
    (campagna / "risultati.csv").write_text("run_id,valido\nrun-1,1\n", encoding="utf-8")
    (campagna / "run-1" / "client.csv").write_bytes(b"ts,esito\n" * 1000)
    (campagna / "run-2" / "sotto" / "db.csv").write_bytes(b"")
    return campagna


def albero(cartella):
    """{percorso relativo: contenuto} di tutti i file, più le cartelle (None)."""
    return {str(p.relative_to(cartella)): (p.read_bytes() if p.is_file() else None) for p in sorted(cartella.rglob("*"))}


def test_crea_scrive_archivio_e_somma_nel_formato_di_shasum(dati):
    scritti = archivio.crea(dati, oggi=OGGI)
    pacco = dati.parent / "archivio-campagna-2026-12-20.tar.gz"
    assert scritti == [pacco, pacco.with_name(pacco.name + ".sha256")]
    somma = hashlib.sha256(pacco.read_bytes()).hexdigest()
    assert scritti[1].read_text(encoding="utf-8") == f"{somma}  {pacco.name}\n"
    with tarfile.open(pacco) as t:
        nomi = t.getnames()
    assert nomi[0] == "data/campagna"
    assert "data/campagna/run-1/client.csv" in nomi and "data/campagna/vuota" in nomi
    assert not any(n.endswith(".in-corso") for n in os.listdir(dati.parent))


def test_ripristina_in_una_cartella_vuota_da_la_cartella_di_prima(dati, tmp_path):
    archivio.crea(dati, oggi=OGGI)
    altrove = tmp_path / "altro-computer"
    bersaglio = archivio.ripristina(dati.parent / "archivio-campagna-2026-12-20.tar.gz", altrove)
    assert bersaglio == altrove / "data" / "campagna"
    assert albero(bersaglio) == albero(dati)
    assert [p.name for p in altrove.iterdir()] == ["data"]  # nessuna cartella provvisoria rimasta


def test_ripristina_con_la_somma_sbagliata_non_estrae_niente(dati, tmp_path):
    pacco = archivio.crea(dati, oggi=OGGI)[0]
    contenuto = bytearray(pacco.read_bytes())
    contenuto[len(contenuto) // 2] ^= 0xFF
    pacco.write_bytes(contenuto)
    altrove = tmp_path / "altrove"
    with pytest.raises(Errore) as e:
        archivio.ripristina(pacco, altrove)
    assert e.value.codice == 1 and "non coincide" in str(e.value)
    assert not altrove.exists()


def test_ripristina_senza_il_file_della_somma_si_ferma(dati, tmp_path):
    scritti = archivio.crea(dati, oggi=OGGI)
    scritti[1].unlink()
    with pytest.raises(Errore) as e:
        archivio.ripristina(scritti[0], tmp_path / "altrove")
    assert e.value.codice == 2 and "manca" in str(e.value)


def test_la_somma_deve_essere_una_somma(dati, tmp_path):
    scritti = archivio.crea(dati, oggi=OGGI)
    scritti[1].write_text("ciao  archivio.tar.gz\n", encoding="utf-8")
    with pytest.raises(Errore) as e:
        archivio.ripristina(scritti[0], tmp_path / "altrove")
    assert e.value.codice == 2 and "SHA-256" in str(e.value)


def test_un_archivio_rinominato_si_ripristina_lo_stesso(dati, tmp_path):
    """WeTransfer o una chat possono cambiare il nome del file: conta la somma, non il nome."""
    scritti = archivio.crea(dati, oggi=OGGI)
    nuovo = dati.parent / "archivio (1).tar.gz"
    scritti[0].rename(nuovo)
    file_somma = nuovo.with_name(nuovo.name + ".sha256")
    scritti[1].rename(file_somma)
    assert archivio.ripristina(nuovo, tmp_path / "altrove").is_dir()


def test_non_scrive_sopra_una_cartella_che_ha_dei_file(dati, tmp_path):
    pacco = archivio.crea(dati, oggi=OGGI)[0]
    altrove = tmp_path / "altrove"
    (altrove / "data" / "campagna").mkdir(parents=True)
    (altrove / "data" / "campagna" / "mio.txt").write_text("non toccare", encoding="utf-8")
    with pytest.raises(Errore) as e:
        archivio.ripristina(pacco, altrove)
    assert e.value.codice == 2 and "esiste già" in str(e.value)
    assert (altrove / "data" / "campagna" / "mio.txt").read_text(encoding="utf-8") == "non toccare"
    assert [p.name for p in altrove.iterdir()] == ["data"]


def test_una_cartella_esistente_ma_vuota_va_bene(dati, tmp_path):
    pacco = archivio.crea(dati, oggi=OGGI)[0]
    altrove = tmp_path / "altrove"
    (altrove / "data" / "campagna").mkdir(parents=True)
    assert albero(archivio.ripristina(pacco, altrove)) == albero(dati)


def test_crea_non_sovrascrive_l_archivio_di_oggi(dati):
    archivio.crea(dati, oggi=OGGI)
    with pytest.raises(Errore) as e:
        archivio.crea(dati, oggi=OGGI)
    assert e.value.codice == 2 and "non lo sovrascrivo" in str(e.value)
    assert archivio.crea(dati, oggi=date(2026, 12, 21))  # un altro giorno, un altro nome


def test_crea_vuole_una_cartella_e_non_una_uscita_dentro_se_stessa(dati, tmp_path):
    with pytest.raises(Errore):
        archivio.crea(tmp_path / "non-c-e")
    with pytest.raises(Errore) as e:
        archivio.crea(dati, uscita=dati / "run-1")
    assert "dentro la cartella" in str(e.value)
    with pytest.raises(Errore):
        archivio.crea(dati, parti_mb=0)


def test_in_parti_la_somma_e_quella_del_file_intero(dati, tmp_path):
    casuale = os.urandom(3 * archivio.MEGABYTE)  # non si comprime: l'archivio supera 1 MB
    (dati / "run-1" / "jmeter.log").write_bytes(casuale)
    scritti = archivio.crea(dati, oggi=OGGI, parti_mb=1)
    nome = "archivio-campagna-2026-12-20.tar.gz"
    assert [p.name for p in scritti][-1] == nome + ".sha256"
    assert [p.name for p in scritti][:-1] == [f"{nome}.parte00{i}" for i in range(1, len(scritti))]
    assert len(scritti) >= 4 and not (dati.parent / nome).exists()
    assert all(p.stat().st_size <= archivio.MEGABYTE for p in scritti[:-2])
    intero = b"".join(p.read_bytes() for p in scritti[:-1])
    assert scritti[-1].read_text(encoding="utf-8") == f"{hashlib.sha256(intero).hexdigest()}  {nome}\n"
    # si ripristina dal nome dell'archivio, senza .parte001
    altrove = tmp_path / "altrove"
    assert albero(archivio.ripristina(dati.parent / nome, altrove)) == albero(dati)


def test_un_archivio_piccolo_con_parti_resta_un_file_solo(dati):
    scritti = archivio.crea(dati, oggi=OGGI, parti_mb=50)
    assert [p.name for p in scritti] == ["archivio-campagna-2026-12-20.tar.gz", "archivio-campagna-2026-12-20.tar.gz.sha256"]


def test_con_una_parte_che_manca_non_si_ripristina(dati, tmp_path):
    (dati / "run-1" / "jmeter.log").write_bytes(os.urandom(3 * archivio.MEGABYTE))
    scritti = archivio.crea(dati, oggi=OGGI, parti_mb=1)
    scritti[1].unlink()  # .parte002
    with pytest.raises(Errore) as e:
        archivio.ripristina(dati.parent / "archivio-campagna-2026-12-20.tar.gz", tmp_path / "altrove")
    assert e.value.codice == 2 and "parti" in str(e.value)


def test_senza_archivio_ne_parti(tmp_path):
    with pytest.raises(Errore) as e:
        archivio.ripristina(tmp_path / "archivio-x.tar.gz", tmp_path / "altrove")
    assert e.value.codice == 2 and "non c'è" in str(e.value)


def fai_archivio_a_mano(percorso, membri):
    """Un .tar.gz con i membri dati ({nome: contenuto}) e il suo .sha256 giusto."""
    with tarfile.open(percorso, "w:gz") as t:
        for nome, contenuto in membri.items():
            info = tarfile.TarInfo(nome)
            info.size = len(contenuto)
            t.addfile(info, io.BytesIO(contenuto))
    somma = hashlib.sha256(percorso.read_bytes()).hexdigest()
    percorso.with_name(percorso.name + ".sha256").write_text(f"{somma}  {percorso.name}\n", encoding="utf-8")


@pytest.mark.parametrize("nome", ["data/campagna/../../fuori.txt", "/tmp/fuori.txt", "altra/cosa.txt", "solo.txt"])
def test_percorsi_inattesi_si_rifiutano_e_non_lasciano_niente(tmp_path, nome):
    pacco = tmp_path / "archivio-x.tar.gz"
    fai_archivio_a_mano(pacco, {nome: b"x"})
    altrove = tmp_path / "altrove"
    with pytest.raises(Errore) as e:
        archivio.ripristina(pacco, altrove)
    assert e.value.codice == 2 and "non so ripristinare" in str(e.value)
    assert list(altrove.iterdir()) == []
    assert not (tmp_path / "fuori.txt").exists()


def test_due_cartelle_diverse_in_data_si_rifiutano(tmp_path):
    pacco = tmp_path / "archivio-x.tar.gz"
    fai_archivio_a_mano(pacco, {"data/uno/a.txt": b"a", "data/due/b.txt": b"b"})
    with pytest.raises(Errore) as e:
        archivio.ripristina(pacco, tmp_path / "altrove")
    assert e.value.codice == 2 and "due cartelle" in str(e.value)
    assert list((tmp_path / "altrove").iterdir()) == []


def test_main_dice_il_codice_di_uscita(dati, tmp_path, capsys):
    archivio.main(["crea", str(dati), "--uscita", str(tmp_path / "fuori")])
    pacco = tmp_path / "fuori" / f"archivio-campagna-{date.today().isoformat()}.tar.gz"
    assert pacco.exists() and "SHA-256 dell'archivio:" in capsys.readouterr().out
    archivio.main(["ripristina", str(pacco), "--dove", str(tmp_path / "altrove")])
    assert "somma di controllo coincide" in capsys.readouterr().out
    with pytest.raises(SystemExit) as e:  # la cartella esiste ora e ha dei file
        archivio.main(["ripristina", str(pacco), "--dove", str(tmp_path / "altrove")])
    assert e.value.code == 2 and "esiste già" in capsys.readouterr().err
    pacco.write_bytes(pacco.read_bytes()[:-5])
    with pytest.raises(SystemExit) as e:
        archivio.main(["ripristina", str(pacco), "--dove", str(tmp_path / "terzo")])
    assert e.value.code == 1
