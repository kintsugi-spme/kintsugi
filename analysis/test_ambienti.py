"""Prove di `ambienti.py` su run scritti a mano, con i conti fatti a mano.

    pytest -q analysis
"""

import csv
import json

import pytest

import ambienti
import risultati

PARAMETRI = {"matrice": [{"gruppo": "Senza guasti", "ripetizioni": 1, "configurazioni": ["W1 V2", "W1 V1"]},
                         {"gruppo": "Con guasti", "ripetizioni": 2, "configurazioni": ["F1 V2", "F1 V3"]},
                         {"gruppo": "Carico W2", "ripetizioni": 1, "configurazioni": ["W2 V3 3 worker"]}],
             "aws": {"configurazioni": ["F1 V2", "F1 V3", "W2 V3"], "aws_giri": 2}}
GUASTO = "2026-12-29T10:00:00.000+00:00"


def scrivi_csv(percorso, colonne, righe):
    with open(percorso, "w", newline="", encoding="utf-8") as f:
        scrittore = csv.writer(f)
        scrittore.writerow(colonne)
        scrittore.writerows(righe)


def run(cartella, versione, ripetizione, guasto="", carico="W1", aws=False, motivo=ambienti.TOLTA_DAL_CONTROLLER, **valori):
    """Un run su disco con i soli file che lo script legge; ritorna la sua riga di risultati.csv."""
    nome = f"20261229-1000{ripetizione:02d}-{versione}-{guasto or 'nessuno'}-{carico}-r{ripetizione}"
    d = cartella / nome
    d.mkdir(parents=True)
    host = {"cpu": "Xeon" if aws else "Apple M5", "core": 2, "memoria_gib": 8.0, "sistema": "Linux 6" if aws else "Darwin 25"}
    nodi = [{"macchina": "m7i-flex.large", "zona": z} for z in "aabc"]
    (d / "meta.json").write_text(json.dumps({"host": host, "aws": {"nodi": nodi} if aws else None}))
    scrivi_csv(d / "host.csv", ["ts", "cpu_percentuale"], [["x", 10], ["x", 20]])
    if aws:
        scrivi_csv(d / "nodi.csv", ["ts", "nodo", "cpu_percentuale"], [["x", "a", 5], ["x", "b", 8], ["x", "b", 10], ["x", "a", ""]])
    if guasto:
        (d / "guasto.json").write_text(json.dumps({"ts_guasto": GUASTO, "ts_nodo": "2026-12-29T10:00:00.003+00:00",
                                                   "incertezza_s": 0.005, "bersagli": [{"pod": "api-1"}]}))
        scrivi_csv(d / "client.csv", ["ts_invio", "esito"],
                   [["2026-12-29T09:59:59.000+00:00", 201], ["2026-12-29T10:00:00.700+00:00", 502], ["2026-12-29T10:00:02+00:00", 201]])
        scrivi_csv(d / "alb.csv", ["ts", "fonte", "pod", "stato", "motivo"],
                   [["2026-12-29T09:59:00+00:00", "alb", "api-1", "initial", "Elb.RegistrationInProgress"],
                    ["2026-12-29T10:00:00.100+00:00", "alb", "api-2", "draining", "altra copia"],
                    ["2026-12-29T10:00:00.200+00:00", "kubernetes", "api-1", "non pronta", ""],
                    ["2026-12-29T10:00:00.800+00:00", "alb", "api-1", "draining", motivo],
                    ["2026-12-29T10:00:01.800+00:00", "alb", "api-1", "healthy", ""]])
    r = dict.fromkeys(risultati.COLONNE, "")
    r |= {"run_id": nome, "versione": versione, "carico": carico, "guasto": guasto, "ripetizione": ripetizione, "valido": 1,
          "ordini_inviati": 1000, "ordini_falliti": 0, "ordini_persi": 0, "ripristinato_accettazione": 1 if guasto else ""}
    return r | valori


def scrivi_risultati(cartella, righe):
    scrivi_csv(cartella / "risultati.csv", risultati.COLONNE, [[r[c] for c in risultati.COLONNE] for r in righe])


@pytest.fixture
def dati(tmp_path, monkeypatch):
    monkeypatch.setattr(risultati, "leggi_parametri", lambda: PARAMETRI)
    locale, aws = tmp_path / "campagna", tmp_path / "aws"
    scrivi_risultati_di = {}
    for cartella, in_aws, fermi in ((locale, False, (0.1, 0.3)), (aws, True, (0.8, 1.0))):
        righe = [run(cartella, v, k, guasto="F1", aws=in_aws, fermo_accettazione_s=f)
                 for v in ("V2", "V3") for k, f in enumerate(fermi, 1)]
        righe += [run(cartella, "V3", k, carico="W2", aws=in_aws, coda_massima=2000) for k in ((1, 2) if in_aws else (1,))]
        if not in_aws:
            righe.append(run(cartella, "V1", 1))  # nella campagna locale ma non su AWS: si ignora
        scrivi_risultati(cartella, righe)
        scrivi_risultati_di[cartella.name] = righe
    return locale, aws, scrivi_risultati_di


def esegui(capsys, *cartelle):
    with pytest.raises(SystemExit) as uscita:
        ambienti.main([str(c) for c in cartelle])
    testo = capsys.readouterr()
    return uscita.value.code, testo.out, testo.err


def test_dati_completi_danno_zero_e_i_numeri_fatti_a_mano(dati, capsys):
    codice, testo, errori = esegui(capsys, dati[0], dati[1])
    assert (codice, errori) == (0, "")
    # Fermi 0,1 e 0,3 → mediana 0,2, quartili 0,15 e 0,25; 0,8 e 1,0 → 0,9, 0,85 e 0,95: non si toccano.
    assert "| F1 V2 | fermo dell'accettazione (s) | 0,20 [0,15–0,25] | 0,90 [0,85–0,95] | sì |" in testo
    assert "| Il fermo di F1 su V2 è più lungo su AWS (mediana, s) | 0,20 | 0,90 | sì |" in testo
    assert "| 0 in 3 run | 0 in 4 run | sì |" in testo
    assert "4 macchine `m7i-flex.large` in 3 zone" in testo and "container sullo stesso computer (kind)" in testo
    assert "| CPU media del nodo più carico | — | 9,0 (massimo 9,0) % |" in testo
    assert "3,0 (massimo 3,0) ms" in testo


def test_w2_v3_di_aws_e_il_v3_con_tre_worker_della_campagna(dati, capsys):
    assert "| W2 V3 | coda massima | 2000 | 2000 [2000–2000] | — |" in esegui(capsys, dati[0], dati[1])[1]


def test_i_valori_sempre_zero_non_hanno_una_riga(dati, capsys):
    assert "ordini falliti" not in esegui(capsys, dati[0], dati[1])[1]


def test_f1_passo_per_passo_guarda_solo_la_copia_colpita_e_dopo_il_guasto(dati):
    run_aws = dati[1] / dati[2]["aws"][0]["run_id"]
    assert ambienti.percorso_di_f1(run_aws) == {"kubernetes": pytest.approx(0.2), "alb": pytest.approx(0.8), "controller": True,
                                                "ultima": pytest.approx(0.7)}


def test_tolta_dai_controlli_di_salute_non_conta_come_controller(tmp_path):
    r = run(tmp_path, "V2", 1, guasto="F1", aws=True, motivo="Target.FailedHealthChecks")
    assert ambienti.percorso_di_f1(tmp_path / r["run_id"])["controller"] is False


def test_previsione_smentita_e_ordini_persi(dati, capsys):
    righe = [r | ({"fermo_accettazione_s": 0.05} if r["guasto"] == "F1" else {}) for r in dati[2]["aws"]]
    righe[-1]["ordini_persi"] = 2
    scrivi_risultati(dati[1], righe)
    testo = esegui(capsys, dati[0], dati[1])[1]
    assert "| 0,20 | 0,05 | no |" in testo
    assert "| 0 in 3 run | 2 in 4 run | no |" in testo


def test_un_run_che_manca_si_dice_e_da_uno(dati, capsys):
    scrivi_risultati(dati[1], dati[2]["aws"][:-1])
    codice, testo, errori = esegui(capsys, dati[0], dati[1])
    assert codice == 1 and "W2 V3: 1 run validi su 2" in errori and "## Risultati nei due ambienti" in testo


def test_un_run_fuori_dal_piano_si_segnala_solo_su_aws(dati, capsys):
    scrivi_risultati(dati[1], [*dati[2]["aws"], run(dati[1], "V1", 1, aws=True)])
    codice, _, errori = esegui(capsys, dati[0], dati[1])
    assert codice == 1 and errori.count("fuori dalla matrice") == 1


def test_un_file_che_manca_da_due(dati, capsys):
    (dati[1] / dati[2]["aws"][0]["run_id"] / "alb.csv").unlink()
    codice, _, errori = esegui(capsys, dati[0], dati[1])
    assert codice == 2 and "alb.csv" in errori
