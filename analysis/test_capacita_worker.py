"""Prove dello script della capacità di k worker (solo libreria standard, nessun servizio).

    pytest -q analysis
"""

import csv
import json
from datetime import datetime, timezone

import pytest

import capacita
import capacita_worker
from categorie import ErroreDati

INIZIO = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc).timestamp()  # l'istante in cui i worker sono pronti
# i valori di config/parametri.yaml: le prove li passano a mano
PARAMETRI = {
    "capacita": {"svuotamento_assestamento_s": 15, "svuotamento_finestra_s": 60, "svuotamento_sottofinestra_s": 10,
                 "cpu_finestra_s": 10, "soglia_cpu_computer_percentuale": 70},
    "carichi": {"ritmo_tolleranza_percentuale": 5},
}


def come_testo(secondi):
    return datetime.fromtimestamp(secondi, timezone.utc).isoformat(timespec="milliseconds")


def scrivi_misura(cartella, lavoratori=1, per_secondo=lambda s: 18, fino=100, coda=(5000, 1), riavvii=0):
    """meta.json e salvati.csv di una misura: `per_secondo(s)` ordini salvati s secondi dopo che i worker erano pronti, fino a `fino`."""
    meta = {"lavoratori": lavoratori, "ts_pronti_db": come_testo(INIZIO), "coda_a_fine_finestra": list(coda), "riavvii_pod": riavvii}
    (cartella / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    with open(cartella / "salvati.csv", "w", newline="", encoding="utf-8") as f:
        scrittore = csv.writer(f)
        scrittore.writerow(["secondo", "ordini"])
        for s in range(-3, fino):
            n = per_secondo(s) if s >= 0 else 0
            if n:
                scrittore.writerow([come_testo(INIZIO + s), n])


def scrivi_host(cartella, cpu):
    with open(cartella / "host.csv", "w", newline="", encoding="utf-8") as f:
        scrittore = csv.writer(f)
        scrittore.writerow(["ts", "cpu_percentuale"])
        for s in range(-5, 100):
            scrittore.writerow([come_testo(INIZIO + s), cpu(s)])


def scrivi_prometheus(cartella, righe):
    with open(cartella / "prometheus.csv", "w", newline="", encoding="utf-8") as f:
        scrittore = csv.writer(f)
        scrittore.writerow(["ts", "metrica", "etichette", "valore"])
        scrittore.writerows([[come_testo(INIZIO + t), m, e, v] for t, m, e, v in righe])


def cpu_pod(pod, core, soffocati=0.0):
    """Le serie di CPU di un pod: `core` core usati e, se `soffocati`, quella frazione dei periodi soffocata (throttling)."""
    etichette = f"container=x;namespace=default;pod={pod}"
    righe = []
    for t in range(0, 100, 5):
        righe.append((t, "container_cpu_usage_seconds_total", etichette, core * t))
        righe.append((t, "container_cpu_cfs_periods_total", etichette, 10 * t))
        righe.append((t, "container_cpu_cfs_throttled_periods_total", etichette, 10 * t * soffocati))
    return righe


def analizza(cartella):
    return capacita_worker.analizza(cartella, PARAMETRI)


def test_un_ritmo_costante_e_la_media_degli_ordini_salvati_nella_finestra(tmp_path):
    scrivi_misura(tmp_path, per_secondo=lambda s: 18)
    m = analizza(tmp_path)
    assert m.valida and m.ritmo == 18 and m.lavoratori == 1
    assert m.sottofinestre == [18] * 6 and m.scarto_massimo == 0


def test_i_secondi_di_assestamento_non_contano(tmp_path):
    # i worker partono scaglionati: nei primi 15 s il ritmo sale, poi è 50
    scrivi_misura(tmp_path, lavoratori=3, per_secondo=lambda s: 10 + 3 * s if s < 15 else 50)
    m = analizza(tmp_path)
    assert m.valida and m.ritmo == 50


def test_un_ritmo_che_alterna_17_e_18_ha_la_media_in_mezzo_ed_e_stabile(tmp_path):
    scrivi_misura(tmp_path, per_secondo=lambda s: 17 + s % 2)
    m = analizza(tmp_path)
    assert m.valida and m.ritmo == pytest.approx(17.5) and abs(m.scarto_massimo) < 1


def test_con_la_coda_vuota_a_fine_finestra_la_misura_non_vale(tmp_path):
    scrivi_misura(tmp_path, coda=(0, 1))
    m = analizza(tmp_path)
    assert not m.valida and any("coda era vuota" in p for p in m.problemi)


def test_un_secondo_senza_ordini_salvati_non_vale(tmp_path):
    scrivi_misura(tmp_path, per_secondo=lambda s: 0 if s == 40 else 18)
    m = analizza(tmp_path)
    assert not m.valida and any("1 secondi senza ordini" in p and "secondo 25 " in p for p in m.problemi)


def test_un_ritmo_che_scende_a_meta_finestra_non_e_stabile(tmp_path):
    # 18 nei primi 30 s della finestra, poi 14: la media (16) nasconde la discesa, e le sottofinestre no
    scrivi_misura(tmp_path, per_secondo=lambda s: 18 if s < 45 else 14)
    m = analizza(tmp_path)
    assert not m.valida and any("non è stabile" in p for p in m.problemi)
    assert abs(m.scarto_massimo) == pytest.approx(12.5)  # 18 e 14 contro 16 di media


def test_una_variazione_dentro_la_tolleranza_e_stabile(tmp_path):
    scrivi_misura(tmp_path, per_secondo=lambda s: 20 if s < 45 else 19)  # 19,5 di media, scarto massimo 2,6 %
    assert analizza(tmp_path).valida


def test_con_gli_ordini_salvati_che_finiscono_prima_della_finestra_la_misura_e_incompleta(tmp_path):
    scrivi_misura(tmp_path, fino=60)
    m = analizza(tmp_path)
    assert m.ritmo is None and not m.valida and "incompleta" in m.problemi[0]


def test_un_riavvio_di_un_pod_invalida_la_misura(tmp_path):
    scrivi_misura(tmp_path, riavvii=1)
    assert any("riavvii" in p for p in analizza(tmp_path).problemi)


@pytest.mark.parametrize("chiave, motivo", [("prova", "--prova"), ("risparmio_energetico_a_fine", "risparmio energetico")])
def test_una_prova_o_il_risparmio_energetico_acceso_durante_la_misura_la_invalida(tmp_path, chiave, motivo):
    scrivi_misura(tmp_path)
    meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))
    (tmp_path / "meta.json").write_text(json.dumps(meta | {chiave: True}), encoding="utf-8")
    m = analizza(tmp_path)
    assert m.ritmo == pytest.approx(18) and not m.valida and any(motivo in p for p in m.problemi)


def test_la_cpu_del_computer_sopra_la_soglia_su_una_finestra_invalida_la_misura(tmp_path):
    scrivi_misura(tmp_path)
    scrivi_host(tmp_path, lambda s: 80 if 30 <= s < 45 else 20)  # 15 s di fila all'80 %
    m = analizza(tmp_path)
    assert m.cpu_picco >= 70 and any("CPU del computer" in p for p in m.problemi)


def test_un_picco_di_cpu_di_un_secondo_non_invalida_la_misura(tmp_path):
    scrivi_misura(tmp_path)
    scrivi_host(tmp_path, lambda s: 95 if s == 40 else 20)
    m = analizza(tmp_path)
    assert m.valida and m.cpu_picco < 70 and m.cpu_media == pytest.approx(20.5, abs=1)


def test_la_cpu_dei_pod_e_il_throttling_si_leggono_da_prometheus(tmp_path):
    scrivi_misura(tmp_path)
    scrivi_prometheus(tmp_path, cpu_pod("worker-a", 0.12) + cpu_pod("db-b", 0.4, soffocati=0.3))
    m = analizza(tmp_path)
    assert m.core["worker"] == pytest.approx(0.12) and m.core["db"] == pytest.approx(0.4)
    assert m.throttling["db"] == pytest.approx(30)


def test_gli_istanti_di_salvati_csv_possono_finire_con_z(tmp_path):
    scrivi_misura(tmp_path)
    testo = (tmp_path / "salvati.csv").read_text(encoding="utf-8").replace(".000+00:00", "Z")
    (tmp_path / "salvati.csv").write_text(testo, encoding="utf-8")
    assert analizza(tmp_path).ritmo == 18


def test_un_meta_senza_i_campi_attesi_e_un_errore_dei_dati(tmp_path):
    scrivi_misura(tmp_path)
    (tmp_path / "meta.json").write_text(json.dumps({"lavoratori": 1}), encoding="utf-8")
    with pytest.raises(ErroreDati, match="ts_pronti_db"):
        analizza(tmp_path)


def test_chi_cede_cerca_il_pod_al_limite_poi_il_computer_poi_non_determinato():
    m = capacita_worker.Misura("x", 10, ritmo=100.0, throttling={"db": 35.0, "worker": 2.0}, cpu_picco=80.0)
    assert capacita_worker.chi_cede(m, 70).startswith("db: la CPU è al limite")
    m.throttling = {"worker": 2.0}
    assert capacita_worker.chi_cede(m, 70).startswith("il computer")
    m.cpu_picco = 30.0
    assert capacita_worker.chi_cede(m, 70).startswith("non determinato")


def misura_di(k, ritmo, **resto):
    return capacita_worker.Misura(f"m{k}", k, ritmo=ritmo, **resto)


def test_il_riepilogo_prende_il_piu_basso_con_un_worker_come_mu1_e_confronta_con_k_per_mu1():
    righe = capacita_worker.riepilogo([misura_di(1, 17.6), misura_di(1, 17.9), misura_di(3, 53.5), misura_di(3, 52.9)], 5, 70)
    testo = "\n".join(righe)
    assert "μ1 = 17.60" in testo and "17.6 con un decimale, per difetto" in testo
    assert "52.90" in testo  # con 3 worker vale il più basso
    assert "sotto k·μ1" not in testo  # 52,9 contro 52,8 aspettati: dentro la tolleranza


def test_con_10_worker_sotto_10_per_mu1_il_riepilogo_dice_chi_cede():
    misure = [misura_di(1, 18.0), misura_di(10, 120.0, throttling={"toxiproxy": 50.0}, cpu_picco=20.0)]
    testo = "\n".join(capacita_worker.riepilogo(misure, 5, 70))
    assert "sotto k·μ1 oltre la tolleranza" in testo and "toxiproxy: la CPU è al limite" in testo
    assert "-33.3 %" in testo


def test_una_misura_non_valida_non_entra_nel_riepilogo():
    cattiva = misura_di(1, 10.0, problemi=["la coda era vuota"])
    testo = "\n".join(capacita_worker.riepilogo([cattiva, misura_di(1, 18.0)], 5, 70))
    assert "μ1 = 18.00" in testo
    solo_cattiva = "\n".join(capacita_worker.riepilogo([cattiva], 5, 70))
    assert "nessuna misura valida con un worker" in solo_cattiva


def test_due_misure_con_lo_stesso_numero_di_worker_molto_diverse_si_segnalano():
    testo = "\n".join(capacita_worker.riepilogo([misura_di(1, 18.0), misura_di(1, 20.0)], 5, 70))
    assert "differiscono più della tolleranza" in testo


def test_da_riga_di_comando_stampa_e_scrive_capacita_worker_json(tmp_path, monkeypatch, capsys):
    scrivi_misura(tmp_path, per_secondo=lambda s: 18)
    monkeypatch.setattr(capacita, "leggi_parametri", lambda: PARAMETRI)
    monkeypatch.setattr("sys.argv", ["capacita_worker.py", str(tmp_path)])
    capacita_worker.main()
    uscita = capsys.readouterr().out
    assert "18.00" in uscita and "valida" in uscita and "μ1 = 18.00" in uscita
    dati = json.loads((tmp_path / "capacita_worker.json").read_text(encoding="utf-8"))
    assert dati["ritmo"] == 18 and dati["lavoratori"] == 1
