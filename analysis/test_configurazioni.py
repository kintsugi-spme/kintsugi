"""Prove di `configurazioni.py` su un risultati.csv scritto a mano, con i conti fatti a mano.

    pytest -q analysis
"""

import csv

import pytest

import configurazioni
import risultati

MATRICE = [{"gruppo": "Senza guasti, carico W1", "ripetizioni": 5, "configurazioni": ["W1 V2", "W1 V3"]},
           {"gruppo": "Con guasti", "ripetizioni": 10, "configurazioni": ["F1 V2", "F7 V2 sonde veloci"]},
           {"gruppo": "Carico W2", "ripetizioni": 10, "configurazioni": ["W2 V3 3 worker", "W2 V3 1 worker"]}]
ELENCO = configurazioni.configurazioni(MATRICE)


def riga(run_id, versione, carico, ripetizione, guasto="", variante="", valido=1, **valori):
    r = dict.fromkeys(risultati.COLONNE, "")
    r |= {"run_id": run_id, "versione": versione, "carico": carico, "guasto": guasto, "variante": variante,
          "ripetizione": str(ripetizione), "valido": str(valido)}
    return r | {k: str(v) for k, v in valori.items()}


def f1(fermi):
    return [riga(f"20261215-1000{k:02d}-V2-F1-W1-r{k + 1}", "V2", "W1", k + 1, guasto="F1", fermo_accettazione_s=f,
                 ripristinato_accettazione=1, ordini_inviati=10000, ordini_falliti=40 + k, ordini_persi=0,
                 mediana_end_to_end_s=0.02, mediana_latenza_client_s=0.05)
            for k, f in enumerate(fermi)]


def per_grandezza(righe, configurazione):
    return {r["grandezza"]: r for r in righe if r["configurazione"] == configurazione}


def scrivi_risultati(cartella, righe):
    with open(cartella / "risultati.csv", "w", newline="", encoding="utf-8") as f:
        scrittore = csv.DictWriter(f, fieldnames=risultati.COLONNE)
        scrittore.writeheader()
        scrittore.writerows(righe)


def conta(righe_risultati):
    gruppi, anomalie = configurazioni.run_validi(righe_risultati, ELENCO)
    return configurazioni.tabella(ELENCO, gruppi), anomalie


def test_due_configurazioni_coincidono_con_il_conto_a_mano():
    code = [4195, 4100, 4300, 4250]
    w2 = [riga(f"20261215-1100{k:02d}-V3-1w-nessuno-W2-r{k + 1}", "V3", "W2", k + 1, variante="1 worker",
               coda_massima=c, worker_secondi_w2=600) for k, c in enumerate(code)]
    righe, anomalie = conta(f1([4.1, 4.3, 4.2, 4.5, 4.0]) + w2)
    assert anomalie == []
    # F1 V2, fermo: ordinati 4,0 4,1 4,2 4,3 4,5 → mediana 4,2; quartili alle posizioni 1 e 3 → 4,1 e 4,3
    fermo = per_grandezza(righe, "F1 V2")["fermo_accettazione_s"]
    assert (fermo["run"], fermo["valori"]) == (5, 5)
    assert (fermo["mediana"], fermo["q1"], fermo["q3"], fermo["iqr"]) == pytest.approx((4.2, 4.1, 4.3, 0.2))
    # W2 V3 1 worker, coda: 4100 4195 4250 4300 → mediana 4222,5; q1 = 4100 + 0,75 × 95; q3 = 4250 + 0,25 × 50
    coda = per_grandezza(righe, "W2 V3 1 worker")["coda_massima"]
    assert (coda["mediana"], coda["q1"], coda["q3"]) == pytest.approx((4222.5, 4171.25, 4262.5))
    assert per_grandezza(righe, "W2 V3 1 worker")["worker_secondi_w2"]["iqr"] == 0


def test_contano_solo_i_run_validi_della_matrice_senza_i_run_di_controllo():
    controllo = riga("20261215-121638-V2-nessuno-W1-r0", "V2", "W1", 0, mediana_end_to_end_s=9)
    scartato = riga("20261215-130000-V2-nessuno-W1-r1", "V2", "W1", 1, valido=0, mediana_end_to_end_s=9)
    buono = riga("20261215-140000-V2-nessuno-W1-r1", "V2", "W1", 1, mediana_end_to_end_s=0.021)
    righe, anomalie = conta([controllo, scartato, buono])
    e2e = per_grandezza(righe, "W1 V2")["mediana_end_to_end_s"]
    assert (e2e["run"], e2e["mediana"], e2e["q1"]) == (1, 0.021, None)  # un valore solo: niente quartili
    assert anomalie == []


def test_3_worker_e_v3_senza_variante_e_f7_ha_le_sonde_nel_nome():
    righe, anomalie = conta([riga("a-V3-nessuno-W2-r1", "V3", "W2", 1, coda_massima=1992),
                             riga("b-V2-veloci-F7-W1-r1", "V2", "W1", 1, guasto="F7", variante="sonde veloci",
                                  fermo_accettazione_s=3.1)])
    assert anomalie == []
    assert per_grandezza(righe, "W2 V3 3 worker")["coda_massima"]["mediana"] == 1992
    assert per_grandezza(righe, "F7 V2 sonde veloci")["fermo_accettazione_s"]["mediana"] == 3.1


def test_due_run_validi_con_la_stessa_ripetizione_conta_l_ultimo():
    vecchio = riga("20261210-100000-V2-nessuno-W1-r1", "V2", "W1", 1, mediana_end_to_end_s=0.5)
    nuovo = riga("20261214-100000-V2-nessuno-W1-r1", "V2", "W1", 1, mediana_end_to_end_s=0.02)
    righe, anomalie = conta([nuovo, vecchio])
    assert per_grandezza(righe, "W1 V2")["mediana_end_to_end_s"]["mediana"] == 0.02
    assert anomalie == ["W1 V2, ripetizione 1: due run validi, conta 20261214-100000-V2-nessuno-W1-r1 e non "
                        "20261210-100000-V2-nessuno-W1-r1"]


def test_un_run_valido_fuori_dalla_matrice_si_segnala():
    _, anomalie = conta([riga("x-V1-nessuno-W2-r1", "V1", "W2", 1)])
    assert anomalie == ["x-V1-nessuno-W2-r1: valido ma fuori dalla matrice"]


def test_un_valore_vuoto_non_entra_e_si_dice_quanti_sono():
    run = f1([4.1, 4.3, 4.2, 4.5, 4.0])
    run[3] |= {"fermo_accettazione_s": "", "ripristinato_accettazione": "0"}
    righe, _ = conta(run)
    fermo = per_grandezza(righe, "F1 V2")["fermo_accettazione_s"]
    assert (fermo["run"], fermo["valori"], fermo["non_ripristinati"], fermo["mediana"]) == (5, 4, 1, pytest.approx(4.15))
    testo = configurazioni.markdown(ELENCO, righe)
    assert ("| F1 V2 | 5 su 10 | 4,15 [4,07–4,23] (4 su 5, non ripristinati: 1) | 42 [41–43] | 0,42 [0,41–0,43] | "
            "0 [0–0] | 0,0200 [0,0200–0,0200] | 0,0500 [0,0500–0,0500] |") in testo


def test_il_markdown_ha_un_gruppo_per_tabella_con_le_sue_grandezze_e_la_nota_sulle_5_ripetizioni():
    righe, _ = conta(f1([4.1, 4.3]) + [riga("w-V2-nessuno-W1-r1", "V2", "W1", 1, mediana_end_to_end_s=0.02)])
    testo = configurazioni.markdown(ELENCO, righe)
    w1, guasti, w2 = testo.split("### ")[1:]
    assert "| Configurazione | Run validi | end-to-end nel minuto di riferimento (s) |" in w1 and "| W1 V3 | 0 su 5 | — |" in w1
    assert "Con 5 ripetizioni non si traggono conclusioni" in w1 and "non si traggono" not in guasti
    assert "fermo dell'accettazione (s)" in guasti and "fermo del completamento" not in guasti
    assert "| Configurazione | Run validi |\n|---|---|\n| W2 V3 3 worker | 0 su 10 |" in w2  # nessun valore: nessuna grandezza


def test_se_i_run_mai_ripristinati_sono_la_meta_o_piu_la_mediana_non_c_e():
    run = f1([4.1, 4.3, 4.2, 4.5])
    for r in run[2:]:
        r |= {"fermo_accettazione_s": "", "ripristinato_accettazione": "0"}
    righe, _ = conta(run)
    fermo = per_grandezza(righe, "F1 V2")["fermo_accettazione_s"]
    assert (fermo["valori"], fermo["non_ripristinati"], fermo["mediana"], fermo["q1"]) == (2, 2, None, None)
    assert "| F1 V2 | 4 su 10 | — (2 su 4, non ripristinati: 2) |" in configurazioni.markdown(ELENCO, righe)


def test_una_configurazione_mai_ripristinata_resta_nella_tabella():
    run = f1([""])
    run[0]["ripristinato_accettazione"] = "0"
    testo = configurazioni.markdown(ELENCO, conta(run)[0])
    assert "fermo dell'accettazione (s)" in testo and "| F1 V2 | 1 su 10 | — (0 su 1, non ripristinati: 1) |" in testo


def test_un_solo_run_con_il_tempo_di_riferimento_non_fa_una_mediana():
    run = [riga(f"k{k}-V2-nessuno-W1-r{k}", "V2", "W1", k, mediana_end_to_end_s=1.4884 if k == 5 else "") for k in range(1, 6)]
    righe, _ = conta(run)
    assert per_grandezza(righe, "W1 V2")["mediana_end_to_end_s"]["mediana"] is None
    assert per_grandezza(righe, "W1 V2")["fermo_accettazione_s"]["non_ripristinati"] is None  # nessun guasto
    testo = configurazioni.markdown(ELENCO, righe)
    assert "| W1 V2 | 5 su 5 | — (1 su 5) |" in testo and "1,4884" not in testo
    assert "nel minuto di riferimento, prima del guasto e del picco" in testo


def test_i_falliti_in_percentuale_si_confrontano_anche_con_ritmi_diversi():
    righe, _ = conta([riga("a-V2-nessuno-W1-r1", "V2", "W1", 1, ordini_inviati=1000, ordini_falliti=990),
                      riga("b-V3-nessuno-W1-r1", "V3", "W1", 1, ordini_inviati=4000, ordini_falliti=3480),
                      riga("c-V3-nessuno-W1-r2", "V3", "W1", 2, ordini_inviati=0, ordini_falliti=0)])
    assert per_grandezza(righe, "W1 V2")["ordini_falliti_percento"]["mediana"] == 99
    v3 = per_grandezza(righe, "W1 V3")
    assert (v3["ordini_falliti"]["valori"], v3["ordini_falliti_percento"]["valori"]) == (2, 1)  # 0 inviati: nessuna percentuale


def test_una_ripetizione_oltre_quelle_della_matrice_non_conta_e_si_segnala():
    run = [riga(f"k{k}-V2-nessuno-W1-r{k}", "V2", "W1", k, mediana_end_to_end_s=0.02) for k in range(1, 7)]
    gruppi, anomalie = configurazioni.run_validi(run, ELENCO)
    assert len(gruppi["W1 V2"]) == 5
    assert anomalie == ["k6-V2-nessuno-W1-r6: ripetizione 6 di W1 V2, la matrice ne chiede 5: non conta"]


def test_main_scrive_il_csv_ed_esce_con_i_codici_giusti(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(risultati, "leggi_parametri", lambda: {"matrice": MATRICE})
    with pytest.raises(SystemExit) as uscita:
        configurazioni.main([str(tmp_path)])
    assert uscita.value.code == 2  # risultati.csv non c'è

    scrivi_risultati(tmp_path, f1([4.1, 4.3, 4.2]))
    with pytest.raises(SystemExit) as uscita:
        configurazioni.main([str(tmp_path)])
    assert uscita.value.code == 1  # campagna incompleta: le tabelle ci sono, ma il codice lo dice
    assert "ATTENZIONE F1 V2: 3 run validi su 10" in capsys.readouterr().err
    with open(tmp_path / "configurazioni.csv", newline="", encoding="utf-8") as f:
        scritte = list(csv.DictReader(f))
    assert len(scritte) == len(ELENCO) * len(configurazioni.GRANDEZZE) and list(scritte[0]) == configurazioni.COLONNE
    fermo = next(r for r in scritte if r["configurazione"] == "F1 V2" and r["grandezza"] == "fermo_accettazione_s")
    assert (fermo["run"], fermo["mediana"], fermo["q1"], fermo["q3"]) == ("3", "4.2", "4.15", "4.25")

    monkeypatch.setattr(risultati, "leggi_parametri", lambda: {"matrice": [
        {"gruppo": "Con guasti", "ripetizioni": 3, "configurazioni": ["F1 V2"]}]})
    with pytest.raises(SystemExit) as uscita:
        configurazioni.main([str(tmp_path)])
    assert uscita.value.code == 0
    finito = capsys.readouterr()
    assert "### Con guasti" in finito.out and "ATTENZIONE" not in finito.err


@pytest.mark.parametrize("righe, messaggio", [(None, "non ha le colonne"), ([], "non ha nessun run")])
def test_un_risultati_csv_senza_run_e_un_errore(tmp_path, monkeypatch, capsys, righe, messaggio):
    monkeypatch.setattr(risultati, "leggi_parametri", lambda: {"matrice": MATRICE})
    if righe is None:
        (tmp_path / "risultati.csv").write_text("", encoding="utf-8")
    else:
        scrivi_risultati(tmp_path, righe)
    with pytest.raises(SystemExit) as uscita:
        configurazioni.main([str(tmp_path)])
    assert uscita.value.code == 2 and messaggio in capsys.readouterr().err
    assert not (tmp_path / "configurazioni.csv").exists()


def test_un_risultati_csv_di_prima_delle_colonne_nuove_va_rifatto(tmp_path):
    with open(tmp_path / "risultati.csv", "w", newline="", encoding="utf-8") as f:
        f.write("run_id,versione,variante,guasto,carico,ripetizione,valido\nx,V2,,,W1,1,1\n")
    with pytest.raises(configurazioni.ErroreRisultati, match="coda_massima.*va rifatto"):
        configurazioni.leggi_risultati(tmp_path / "risultati.csv")
