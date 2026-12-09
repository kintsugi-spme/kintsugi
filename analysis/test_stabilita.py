"""Prove di `stabilita.py` su run costruiti a mano (nessun cluster): da quale secondo il riscaldamento è finito.

    pytest -q analysis
"""

import csv
import json
from datetime import datetime, timedelta, timezone

import stabilita

T0 = datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc)
STRUTTURA = {"riscaldamento_min": 0.5, "riferimento_min": 1}


def iso(secondi: float) -> str:
    return (T0 + timedelta(seconds=secondi)).isoformat(timespec="milliseconds")


def scrivi_csv(percorso, intestazione, righe):
    with open(percorso, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(intestazione)
        w.writerows(righe)


def run_finto(cartella, *, latenza=lambda t: 0.058, end_to_end=lambda t: 0.054, rifiutata=lambda t: False,
              durata_s=90, ritmo=10, valido=True, struttura=STRUTTURA):
    """Un run di `durata_s` secondi: latenza, tempo end-to-end ed esito dipendono dal secondo di invio."""
    cartella.mkdir(parents=True)
    client, db = [], []
    for k in range(int(durata_s * ritmo)):
        t = k / ritmo
        oid = f"ordine-{k:06d}"
        client.append([iso(t), oid, "503" if rifiutata(t) else "201", latenza(t)])
        if not rifiutata(t):
            db.append([oid, iso(t), iso(t + end_to_end(t))])
    scrivi_csv(cartella / "client.csv", ["ts_invio", "id", "esito", "tempo_risposta_s"], client)
    scrivi_csv(cartella / "db.csv", ["id", "ts_ricezione", "ts_scrittura"], db)
    meta = {"versione": "V2", "carico": {"nome": "W1"}, "ripetizione": 1, "stato": "completato", "carico_t0": iso(0),
            "criteri_di_validita": {"valido": valido}, "parametri_run": struttura}
    (cartella / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return cartella


def secondi(cartella, tolleranza=10):
    meta = json.loads((cartella / "meta.json").read_text(encoding="utf-8"))
    return stabilita.stabile_dal_secondo(cartella, meta, 5, tolleranza)["stabile_dal_s"]


def test_tutto_uguale_e_stabile_da_subito(tmp_path):
    assert secondi(run_finto(tmp_path / "a")) == 0


def test_la_partenza_lenta_dice_da_quando_e_stabile(tmp_path):
    lento = run_finto(tmp_path / "a", latenza=lambda t: 0.2 if t < 10 else 0.058)
    assert secondi(lento) == 10


def test_conta_anche_il_tempo_end_to_end(tmp_path):
    lento = run_finto(tmp_path / "a", end_to_end=lambda t: 0.3 if t < 5 else 0.054)
    assert secondi(lento) == 5


def test_basta_la_coda_lenta_non_solo_la_mediana(tmp_path):
    # una richiesta su dieci lenta nei primi 5 s: la mediana non si muove, il 95° percentile sì
    coda = run_finto(tmp_path / "a", latenza=lambda t: 0.5 if t < 5 and round(t * 10) % 10 == 0 else 0.058)
    assert secondi(coda) == 5


def test_una_richiesta_rifiutata_nel_riscaldamento_conta(tmp_path):
    assert secondi(run_finto(tmp_path / "a", rifiutata=lambda t: 12 <= t < 12.1)) == 15


def test_un_millisecondo_su_sei_e_la_risoluzione_di_jmeter(tmp_path):
    uno = run_finto(tmp_path / "a", latenza=lambda t: 0.007 if t < 30 else 0.006)
    assert secondi(uno) == 0
    tre = run_finto(tmp_path / "b", latenza=lambda t: 0.009 if t < 5 else 0.006)
    assert secondi(tre) == 5


def test_i_tempi_sono_quelli_del_run_non_quelli_di_oggi(tmp_path):
    # un run con la struttura vecchia (1 minuto di riscaldamento): la lentezza a 40 s è dentro il suo riscaldamento
    vecchio = run_finto(tmp_path / "a", latenza=lambda t: 0.2 if 35 <= t < 40 else 0.058, durata_s=120,
                        struttura={"riscaldamento_min": 1, "riferimento_min": 1})
    assert secondi(vecchio) == 40


def test_main_legge_solo_i_run_validi(tmp_path, capsys):
    run_finto(tmp_path / "dati" / "buono")
    run_finto(tmp_path / "dati" / "scartato", valido=False)
    assert stabilita.main([str(tmp_path / "dati"), "--tolleranza", "10"]) == 0
    uscita = capsys.readouterr().out
    assert "buono | W1 | 0 di 30" in uscita and "scartato" not in uscita and "1 run validi letti" in uscita


def test_main_senza_run_validi_esce_con_errore(tmp_path):
    run_finto(tmp_path / "dati" / "scartato", valido=False)
    assert stabilita.main([str(tmp_path / "dati"), "--tolleranza", "10"]) == 1


def test_main_dice_quale_run_non_si_legge(tmp_path, capsys):
    cartella = run_finto(tmp_path / "rotto")
    (cartella / "db.csv").unlink()
    assert stabilita.main([str(cartella), "--tolleranza", "10"]) == 1
    assert "rotto: non si legge" in capsys.readouterr().err
