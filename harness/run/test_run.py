"""Prove di `run.py`: la sequenza temporale (quando iniettare, quando fermarsi) con un orologio e un carico finti.

    pytest -q harness/run

Nessun cluster e nessun JMeter: `Finto` fa avanzare un orologio a ogni attesa e produce le richieste del carico
al ritmo chiesto, con il guasto come finestra di richieste fallite. Il run vero (V2, F1, W1) è nel diario.
"""

import dataclasses
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

import run

INIZIO = datetime(2026, 11, 27, 10, 0, 0, tzinfo=timezone.utc).timestamp()
RUN = {"riscaldamento_min": 1, "riferimento_min": 1, "guasto_al_minuto": 2, "osservazione_dopo_ripristino_min": 2,
       "ripristino_secondi_consecutivi": 5, "tetto_min": 10, "tetto_min_f6_e_w2": 15, "senza_guasti_min": 5,
       "cpu_riposo_massima_percentuale": 20, "cpu_riposo_misura_s": 10}


def piano(guasto="F1", carico="W1", versione="V2"):
    return run.Piano(versione, carico, guasto, 1, 20.0 if carico != "W2" else None, 20.0 if carico == "W2" else None, RUN, 99.0, 2.0)


class FintoCarico:
    def __init__(self, amb, ritmo=20.0, ritardo_avvio=0.6, durata_propria=None):
        self.amb, self.ritmo = amb, ritmo
        self.primo = amb.t + ritardo_avvio  # JMeter parte con un po' di ritardo
        self.durata_propria = durata_propria
        self.generate = 0
        self.in_volo: list[tuple[float, tuple]] = []  # (quando la riga arriva nel jtl, riga)
        self.fermato = False

    def esito(self, k, ts):
        """(riuscita, durata) della richiesta numero k, partita a `ts`: JMeter ne scrive la riga alla fine."""
        a, g = self.amb, self.amb.guasto_alle
        if k == 0 and a.prima_lenta:
            return True, a.prima_lenta  # avvio a freddo dell'API: la prima richiesta finisce dopo le altre
        if g is not None and a.intermittente:
            # fermo completo per 4,3 s, 4 s buoni, poi una copia che va e viene (una richiesta su due scade per timeout)
            # fino a 12 s dal guasto: le richieste scadute arrivano nel jtl 2 s dopo la partenza
            if 0 <= ts - g < 4.3 or (8.3 <= ts - g < 12 and k % 2 == 0):
                return False, 2.0
            return True, 0.05
        guasto = g is not None and g <= ts < g + a.durata_guasto
        return (not guasto), 0.05

    def nuove(self):
        while True:
            ts = self.primo + self.generate / self.ritmo
            if ts + 0.05 > self.amb.t:
                break
            if self.durata_propria is not None and ts > self.primo + self.durata_propria:
                break
            riuscita, durata = self.esito(self.generate, ts)
            self.in_volo.append((ts + durata, (ts, riuscita, durata)))
            self.generate += 1
        pronte = sorted(r for r in self.in_volo if r[0] <= self.amb.t)
        self.in_volo = [r for r in self.in_volo if r[0] > self.amb.t]
        return [riga for _, riga in pronte] if not self.fermato else []

    def vivo(self):
        if self.fermato:
            return False
        return self.durata_propria is None or self.amb.t < self.primo + self.durata_propria

    def ferma(self):
        self.fermato = True
        self.amb.fermato_alle = self.amb.t

    def attendi(self):
        return 0


class FintoGuasto:
    """Lo script del guasto: finisce quando il guasto è fatto (o subito, se è uscito male) e dà il suo codice di uscita."""

    def __init__(self, amb, codice=0):
        self.amb, self.codice = amb, codice
        self.fermato = False

    def vivo(self):
        if self.fermato or self.codice != 0:
            return False  # si è fermato subito (per esempio non ha trovato il PID)
        return self.amb.t < self.amb.guasto_alle + 1

    def ferma(self):
        self.fermato = True

    def attendi(self):
        return self.codice


class FintoCampionamento:
    """Il campionamento della CPU del computer: dice a che punto del run è partito e quando si è fermato."""

    def __init__(self, amb):
        self.amb = amb

    def ferma(self):
        self.amb.chiamate.append("campionamento fermato")
        self.amb.campionamento_fermato_alle = self.amb.t


CRITERI_BUONI = {"valido": True, "criteri": {"cpu": {"valido": True, "dettaglio": "CPU al 30 %"}}, "motivi": []}


class Finto(run.Ambiente):
    def __init__(self, esito_reset=None, durata_guasto=4.3, carico_che_non_parte=False, durata_propria=None,
                 codice_guasto=0, guasto_senza_json=False, coda_vuota_dopo=None, broker_muto=False, json_subito=False,
                 prima_lenta=None, intermittente=False, analisi=None, criteri=CRITERI_BUONI, risparmio_che_si_accende=False, cpu_a_riposo=(8.0,) * 8,
                 sonde=None, risparmio_prima=False, grafana=False):
        self.grafana = grafana  # c'è Grafana sul cluster (o l'errore che il controllo solleva)
        self.risparmio_prima = risparmio_prima  # il risparmio energetico prima del reset (None: `pmset` muto)
        self.sonde = sonde  # quello che il controllo delle sonde risponde (o l'errore che solleva); None: quelle del run
        self.t = INIZIO
        self.valori_a_riposo = list(cpu_a_riposo)  # la CPU del Mac prima del reset, un valore ogni 1,25 s
        self.esito_reset = esito_reset or {"durata_s": 12.0, "problemi": []}
        self.durata_guasto = durata_guasto
        self.carico_che_non_parte = carico_che_non_parte
        self.durata_propria = durata_propria
        self.codice_guasto, self.guasto_senza_json = codice_guasto, guasto_senza_json
        self.coda_vuota_dopo = coda_vuota_dopo  # secondi dopo il guasto in cui l'arretrato di `ordini` è smaltito (None: nessun ordine in attesa)
        self.broker_muto = broker_muto
        self.json_subito = json_subito  # guasto.json c'è prima del guasto, come se lo script l'avesse scritto e poi fosse uscito male
        self.prima_lenta = prima_lenta  # la prima richiesta finisce dopo tanti secondi
        self.intermittente = intermittente
        self.analisi = analisi or {"esportazione": 0, "fermo": 0, "ritmo": 0, "validita": 0}  # i codici di uscita delle analisi
        self.criteri = criteri  # quello che analysis/validita.py scrive in meta.json (None: non scrive niente)
        self.risparmio = [False, True] if risparmio_che_si_accende else [False, False]  # all'inizio e alla fine del carico
        self.meta_all_analisi = None  # meta.json come lo trova l'analisi
        self.campionamento_fermato_alle = None
        self.processo_guasto = None
        self.controlli_coda: list[float] = []  # quando è stata guardata la coda
        self.guasto_alle = None
        self.guasto_avviato_a = None
        self.carico = None
        self.fermato_alle = None
        self.chiamate = []

    def orologio(self):
        return self.t

    def dormi(self, secondi):
        self.t += secondi

    def cpu_a_riposo(self, cartella, secondi):
        self.chiamate.append("riposo")
        self.t += secondi
        return list(self.valori_a_riposo)

    def reset(self, piano):
        self.chiamate.append("reset")
        if isinstance(self.esito_reset, Exception):
            raise self.esito_reset
        return self.esito_reset

    def controlla_sonde(self, piano):
        self.chiamate.append("sonde")
        if isinstance(self.sonde, Exception):
            raise self.sonde
        return self.sonde or {"configurazione": piano.sonde, "pronta_periodo_s": 1, "viva_periodo_s": 2, "problemi": []}

    def risparmio_energetico(self):
        return self.risparmio_prima

    def grafana_accesa(self):
        self.chiamate.append("grafana")
        if isinstance(self.grafana, Exception):
            raise self.grafana
        return self.grafana

    def stato_computer(self):
        return {"swap": "total = 2048.00M  used = 1117.50M  free = 930.50M  (encrypted)", "swap_usata_mib": 1117.5,
                "carico": "{ 2.06 2.15 2.21 }", "carico_1_5_15_min": [2.06, 2.15, 2.21],
                "risparmio_energetico": self.risparmio.pop(0) if self.risparmio else None}

    def avvia_campionamento(self, cartella):
        self.chiamate.append("campionamento")
        return FintoCampionamento(self)

    def avvia_carico(self, piano, cartella):
        self.chiamate.append("carico")
        self.carico = FintoCarico(self, durata_propria=self.durata_propria)
        if self.carico_che_non_parte:
            self.carico.fermato = True
        return self.carico

    def avvia_guasto(self, piano, cartella, alle):
        self.chiamate.append("guasto")
        self.guasto_avviato_a = self.t
        self.guasto_alle = alle
        self.processo_guasto = FintoGuasto(self, self.codice_guasto)
        return self.processo_guasto

    def ts_guasto(self, cartella):
        if self.guasto_senza_json:
            return None
        if self.json_subito and self.guasto_alle is not None:
            return self.guasto_alle
        return self.guasto_alle if self.guasto_alle is not None and self.t >= self.guasto_alle else None

    def ordini_in_attesa(self):
        self.controlli_coda.append(self.t)
        if self.broker_muto:
            return None
        if self.coda_vuota_dopo is None or self.t >= self.guasto_alle + self.coda_vuota_dopo:
            return 0
        return 1400

    def dopo_il_run(self, piano, cartella):
        self.chiamate.append("analisi")
        self.meta_all_analisi = json.loads((cartella / "meta.json").read_text())
        if self.criteri is not None:  # come fa validita.py: legge meta.json e ci aggiunge la sua chiave
            percorso = cartella / "meta.json"
            meta = json.loads(percorso.read_text())
            meta["criteri_di_validita"] = self.criteri
            percorso.write_text(json.dumps(meta))
        return dict(self.analisi)


def esegui(tmp_path, amb, p=None, **opzioni):
    cartella = tmp_path / "data" / "locale" / "20261127-100000-prova"
    r = run.Run(p or piano(), amb, cartella, opzioni.get("host"), opzioni.get("commit"))
    codice = r.esegui()
    return codice, r, json.loads((cartella / "meta.json").read_text())


def test_il_guasto_e_al_minuto_2_del_carico_e_il_run_finisce_due_minuti_dopo_il_ripristino(tmp_path):
    amb = Finto()
    codice, r, meta = esegui(tmp_path, amb)
    t0 = amb.carico.primo
    assert codice == 0 and meta["stato"] == "completato"
    assert amb.guasto_alle == pytest.approx(t0 + 120)  # il minuto 2 dalla prima richiesta
    assert amb.guasto_avviato_a == pytest.approx(t0 + 120 - run.ANTICIPO_GUASTO_S, abs=1.5)  # lo script ha il tempo di prepararsi
    ripristino = datetime.fromisoformat(meta["ripristino_accettazione"]).timestamp()
    assert ripristino == pytest.approx(t0 + 124.3, abs=0.1)  # il fermo dura 4,3 s
    assert meta["fine_osservazione"]["motivo"] == "ripristino più osservazione"
    assert amb.fermato_alle == pytest.approx(ripristino + 120, abs=1.5)  # non il tetto di 10 minuti
    assert amb.fermato_alle - t0 < 60 * RUN["tetto_min"]
    # prima Grafana spenta, la CPU a riposo e il reset, poi il campionamento della CPU e il carico, il guasto in mezzo, il campionamento finisce con il carico
    assert amb.chiamate == ["grafana", "riposo", "reset", "sonde", "campionamento", "carico", "guasto", "campionamento fermato", "analisi"]


def test_il_ripristino_si_riconosce_durante_il_run_con_la_regola_di_fermo_py(tmp_path):
    # un fermo più lungo sposta il ripristino e quindi la fine del run
    amb = Finto(durata_guasto=40)
    _, _, meta = esegui(tmp_path, amb)
    t0 = amb.carico.primo
    assert datetime.fromisoformat(meta["ripristino_accettazione"]).timestamp() == pytest.approx(t0 + 160, abs=0.1)
    assert amb.fermato_alle == pytest.approx(t0 + 160 + 120, abs=1.5)


def test_senza_ripristino_il_run_si_ferma_al_tetto(tmp_path):
    amb = Finto(durata_guasto=1e9)
    _, _, meta = esegui(tmp_path, amb)
    assert meta["fine_osservazione"]["motivo"] == "tetto raggiunto: ripristino non avvenuto"
    assert amb.fermato_alle == pytest.approx(amb.carico.primo + 600, abs=1.5)
    assert "ripristino_accettazione" not in meta and meta["stato"] == "completato"  # run valido, «non ripristinato»


def test_senza_guasto_il_run_dura_senza_guasti_min(tmp_path):
    amb = Finto()
    codice, _, meta = esegui(tmp_path, amb, piano(guasto=None))
    assert codice == 0 and "guasto" not in amb.chiamate
    assert meta["fine_osservazione"]["motivo"] == "durata senza guasti"
    assert amb.fermato_alle == pytest.approx(amb.carico.primo + 300, abs=1.5)


def test_w2_senza_guasto_dura_quanto_il_suo_profilo(tmp_path):
    amb = Finto(durata_propria=720)  # 12 minuti: la fine della finestra del costo
    _, _, meta = esegui(tmp_path, amb, piano(guasto=None, carico="W2"))
    assert meta["fine_osservazione"]["motivo"] == "il carico è finito da solo"
    assert amb.t - amb.carico.primo == pytest.approx(720, abs=3)


def test_con_il_reset_fallito_il_run_non_parte_e_meta_dice_perche(tmp_path):
    amb = Finto(esito_reset={"durata_s": 9.0, "problemi": ["api-1 sta sul nodo dati, D0006 lo vuole su calcolo"]})
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 2
    assert amb.chiamate == ["grafana", "riposo", "reset"]  # niente carico, niente guasto
    assert meta["stato"] == "reset fallito"
    assert "D0006 lo vuole su calcolo" in meta["motivo"]
    assert meta["reset"]["problemi"] and meta["versione"] == "V2"


@pytest.mark.parametrize("acceso,parole", [(True, "risparmio energetico del Mac è acceso"), (None, "`pmset -g` non risponde")])
def test_con_il_risparmio_energetico_non_spento_il_run_non_parte_e_non_fa_il_reset(tmp_path, acceso, parole):
    # #159: il 03/12 due run hanno fatto tutto il carico e sono stati scartati alla fine
    amb = Finto(risparmio_prima=acceso)
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == run.RISPARMIO_NON_SPENTO == 6
    assert amb.chiamate == []  # né la CPU a riposo, né il reset, né il carico
    assert meta["stato"] == "risparmio energetico non spento"
    assert parole in meta["motivo"] and "attacca il caricatore" in meta["motivo"]
    assert "reset" not in meta and "cpu_a_riposo" not in meta and "ts_fine" in meta


def test_il_risparmio_energetico_si_controlla_anche_senza_il_controllo_della_cpu(tmp_path):
    amb = Finto(risparmio_prima=True)
    r = run.Run(piano(), amb, tmp_path / "data" / "locale" / "20261209-100000-prova", controllo_cpu=False)
    assert r.esegui() == run.RISPARMIO_NON_SPENTO and amb.chiamate == []


@pytest.mark.parametrize("grafana,parole", [
    (True, "Grafana è accesa: toglila con `make grafana-togli`"),
    (subprocess.CalledProcessError(1, "kubectl", stderr="connessione rifiutata"), "non riesco a sapere se Grafana è accesa")])
def test_con_grafana_accesa_o_non_verificabile_il_run_non_parte_e_non_fa_il_reset(tmp_path, grafana, parole):
    amb = Finto(grafana=grafana)
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == run.GRAFANA_NON_SPENTA == 7
    assert meta["stato"] == "Grafana non spenta" and parole in meta["motivo"]
    assert amb.chiamate == ["grafana"]  # né la CPU a riposo, né il reset, né il carico


@pytest.mark.parametrize("uscita,accesa", [("", False), ("\n", False), ("pod/grafana-6d4b9-x2lkq\n", True)])
def test_grafana_si_cerca_tra_i_pod_del_namespace_dell_osservabilita(uscita, accesa):
    chiamate = []

    class Ambiente:
        tempo_massimo_kubectl_s = 9

        def kubectl(self, parametri, tempo_massimo_s):
            chiamate.append((parametri, tempo_massimo_s))
            return uscita

    assert run.AmbienteReale.grafana_accesa(Ambiente()) is accesa
    assert chiamate == [(run.CERCA_GRAFANA, 9)]


def test_il_run_cerca_grafana_dove_la_mettono_i_suoi_manifest():
    # un nome o un'etichetta cambiati nei manifest spegnerebbero il controllo senza alcun errore
    cartella = Path(__file__).resolve().parents[2] / "deploy" / "k8s" / "grafana"
    assert "namespace: osservabilita\n" in (cartella / "kustomization.yaml").read_text(encoding="utf-8")
    assert "      labels:\n        app: grafana\n" in (cartella / "grafana.yaml").read_text(encoding="utf-8")
    assert run.CERCA_GRAFANA[1] == "osservabilita" and "app=grafana" in run.CERCA_GRAFANA


@pytest.mark.parametrize("uscita,atteso", [(" lowpowermode         0\n", False), (" lowpowermode         1\n", True), ("", None)])
def test_il_risparmio_energetico_prima_del_run_si_legge_da_pmset(monkeypatch, uscita, atteso):
    chiesti = []
    monkeypatch.setattr(run.scalata, "comando", lambda *argomenti: chiesti.append(argomenti) or uscita)
    assert run.AmbienteReale.risparmio_energetico(None) is atteso
    assert chiesti == [("pmset", "-g")]


def test_con_la_cpu_alta_a_riposo_il_run_non_parte_e_non_fa_il_reset(tmp_path):
    # #154: Teams e l'antivirus tengono il Mac al 35-40 % prima di partire: il Mac non è nelle condizioni di misura
    amb = Finto(cpu_a_riposo=(35.0, 38.0, 41.0, 36.0, 40.0, 37.0, 39.0, 38.0))
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == run.CPU_ALTA_A_RIPOSO == 4
    assert amb.chiamate == ["grafana", "riposo"]  # niente reset, niente carico
    assert meta["stato"] == "CPU alta a riposo" and "reset" not in meta
    assert meta["cpu_a_riposo"]["media_percentuale"] == 38.0 and meta["cpu_a_riposo"]["campioni"] == 8
    assert not meta["cpu_a_riposo"]["parte"] and "38 %" in meta["motivo"] and "chiudi le altre applicazioni" in meta["motivo"]
    assert "ts_fine" in meta


def test_con_la_cpu_bassa_a_riposo_il_run_parte_come_prima(tmp_path):
    amb = Finto(cpu_a_riposo=(12.0, 15.0, 9.0, 14.0, 11.0, 13.0, 10.0))
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 0 and meta["stato"] == "completato"
    assert amb.chiamate[:3] == ["grafana", "riposo", "reset"]
    assert meta["cpu_a_riposo"] == {"campioni": 7, "secondi": 10.0, "soglia_percentuale": 20.0, "media_percentuale": 12.0,
                                    "parte": True}


def test_alla_soglia_il_run_non_parte(tmp_path):
    # come il criterio `cpu` di validita.py: un run che la raggiunge non vale
    amb = Finto(cpu_a_riposo=(20.0,) * 8)
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 4 and amb.chiamate == ["grafana", "riposo"]


def test_se_la_cpu_a_riposo_non_si_misura_il_run_non_parte(tmp_path):
    # top non ha risposto: meno di 3 valori in 10 s. Non si sa, quindi non si parte (come «non verificabile» in validita.py)
    amb = Finto(cpu_a_riposo=(5.0, 6.0))
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 4 and amb.chiamate == ["grafana", "riposo"]
    assert "non si è potuta misurare" in meta["motivo"] and "2 valori" in meta["motivo"]


def test_senza_controllo_cpu_il_run_parte_e_meta_lo_dice(tmp_path):
    # solo per le prove: la CPU alta non ferma il run, ma meta.json dice che il controllo è stato saltato
    amb = Finto(cpu_a_riposo=(90.0,) * 8)
    cartella = tmp_path / "data" / "locale" / "20261127-100000-prova"
    codice = run.Run(piano(), amb, cartella, controllo_cpu=False).esegui()
    meta = json.loads((cartella / "meta.json").read_text(encoding="utf-8"))
    assert codice == 0 and "riposo" not in amb.chiamate
    assert meta["cpu_a_riposo"] == {"saltato": True}


def test_i_valori_della_cpu_si_leggono_dal_file_del_campionatore(tmp_path):
    percorso = tmp_path / "riposo.csv"
    percorso.write_text("ts,cpu_percentuale,user,sys\n2026-12-02T10:00:01.250+00:00,12.5,8.0,4.5\n"
                        "2026-12-02T10:00:02.500+00:00,14.0,9.0,5.0\n", encoding="utf-8")
    assert run.valori_cpu(percorso) == [12.5, 14.0]
    assert run.valori_cpu(tmp_path / "manca.csv") == []


def test_un_reset_che_si_interrompe_con_un_errore_ferma_il_run(tmp_path):
    amb = Finto(esito_reset=run.modulo_reset.ErroreReset("i pod non spariscono entro 180 s"))
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 2 and meta["stato"] == "reset fallito" and "180 s" in meta["motivo"]
    assert amb.chiamate == ["grafana", "riposo", "reset"]


def test_se_jmeter_non_invia_nulla_il_run_finisce_con_errore(tmp_path):
    amb = Finto(carico_che_non_parte=True)
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 1 and meta["stato"] == "errore" and "nessuna richiesta" in meta["motivo"]
    assert "guasto" not in amb.chiamate


def test_un_errore_a_meta_ferma_comunque_il_carico(tmp_path):
    class Rotto(Finto):
        def ts_guasto(self, cartella):
            raise RuntimeError("guasto.json illeggibile")

    amb = Rotto()
    with pytest.raises(RuntimeError):
        esegui(tmp_path, amb)
    assert amb.carico.fermato  # JMeter non resta acceso
    meta = json.loads(next((tmp_path / "data").rglob("meta.json")).read_text())
    assert meta["stato"] == "errore" and "illeggibile" in meta["motivo"]
    # e nemmeno lo script del guasto, lanciato per t0 + 120 s: non deve mandare il segnale a run finito
    assert amb.processo_guasto.fermato and meta["guasto_fermato"] is True


def test_un_errore_prima_del_guasto_non_ha_niente_da_fermare(tmp_path):
    class Rotto(Finto):
        def avvia_carico(self, piano, cartella):
            c = super().avvia_carico(piano, cartella)
            c.nuove = lambda: (_ for _ in ()).throw(RuntimeError("jtl illeggibile"))
            return c

    amb = Rotto()
    with pytest.raises(RuntimeError):
        esegui(tmp_path, amb)
    meta = json.loads(next((tmp_path / "data").rglob("meta.json")).read_text())
    assert amb.processo_guasto is None and meta["guasto_fermato"] is False


def test_meta_ha_commit_computer_configurazione_e_parametri(tmp_path):
    host = {"nome": "mac", "memoria_gib": 16.0, "docker_memoria_gib": 8.0}
    commit = {"hash": "abc123", "modificato": False}
    _, _, meta = esegui(tmp_path, Finto(), piano(), host=host, commit=commit)
    assert meta["commit"] == commit and meta["host"] == host
    assert meta["versione"] == "V2" and meta["guasto"] == "F1" and meta["carico"] == {"nome": "W1", "ritmo": 20.0, "mu1": None}
    assert meta["ripetizione"] == 1 and meta["parametri_run"]["guasto_al_minuto"] == 2
    assert meta["run_id"] == "20261127-100000-prova" and meta["analisi"] == {"esportazione": 0, "fermo": 0, "ritmo": 0, "validita": 0}


@pytest.mark.parametrize("p, motivo", [
    (piano(guasto="F6"), "guasto F6: scegli tra"),
    (piano(guasto="F2", versione="V2"), "non si fa su V2"),
    (piano(guasto="F7", versione="V3"), "non si fa su V3"),
    (piano(versione="V6"), "scegli tra V1, V2, V3, V4a, V4s e V5"),
    (piano("F1", versione="V5"), "non si fa su V5"),
    (piano("F1", versione="V4a"), "non si fa su V4a"),
    (run.Piano("V2", "W1", "F1", 1, None, None, RUN, 99, 2.0), "vuole --ritmo"),
    (run.Piano("V3", "W2", None, 1, None, None, RUN, 99, 2.0), "vuole --mu1"),
])
def test_un_piano_che_non_ha_senso_e_rifiutato(p, motivo):
    with pytest.raises(run.ErroreRun, match=motivo):
        run.controlla_piano(p)


def test_piani_validi():
    for p in (piano(), piano("F4", versione="V3"), piano("F2", versione="V3"), piano("F5"), piano("F7"), piano(None, "W2", "V3"),
              piano("F4", versione="V4a"), piano("F4", versione="V4s"), piano(None, versione="V4s"),
              piano(None, "W2", "V5")):
        run.controlla_piano(p)


@pytest.mark.parametrize("digitato, scritto", [
    ("v4a", "V4a"), ("V4A", "V4a"), ("v4S", "V4s"), ("v2", "V2"), ("v5", "V5"), ("V9", "V9")])
def test_la_versione_si_scrive_come_nella_matrice(digitato, scritto):
    assert run.nome_versione(digitato) == scritto


def test_il_tetto_e_piu_lungo_per_w2_e_per_f6():
    assert piano().tetto_s == 600
    assert piano(None, "W2", "V3").tetto_s == 900
    assert piano("F6", versione="V2").tetto_s == 900


def test_quando_fermarsi():
    p, t0 = piano(), INIZIO
    assert run.quando_fermarsi(p, t0 + 130, t0, None) is None  # guasto in corso, niente ripristino
    assert run.quando_fermarsi(p, t0 + 200, t0, t0 + 125) is None  # ripristinato da 75 s: ancora 45 s da osservare
    assert run.quando_fermarsi(p, t0 + 245, t0, t0 + 125) == "ripristino più osservazione"
    assert run.quando_fermarsi(p, t0 + 600, t0, None).startswith("tetto raggiunto")
    assert run.quando_fermarsi(piano(None), t0 + 299, t0, None) is None
    assert run.quando_fermarsi(piano(None), t0 + 300, t0, None) == "durata senza guasti"


def test_il_ripristino_dopo_il_tetto_conta_il_tetto():
    # ripristinato a 590 s: il run non può durare altri 120 s, finisce al tetto di 600
    assert run.quando_fermarsi(piano(), INIZIO + 600, INIZIO, INIZIO + 590) == "tetto raggiunto"


def test_il_lettore_del_jtl_legge_solo_le_righe_complete(tmp_path):
    jtl = tmp_path / "jmeter.jtl"
    intestazione = "timeStamp,elapsed,label,responseCode,responseMessage,threadName,success,id\n"
    riga1 = '1795770000500,52,POST /ordini,201,"Created, ok",t 1-1,true,a\n'
    riga2 = "1795770000600,2000,POST /ordini,Non HTTP response code: java.net.SocketTimeoutException,Read timed out,t 1-2,false,b\n"
    lettore = run.LettoreJtl(jtl)
    assert lettore.nuove() == []  # il file non c'è ancora
    jtl.write_text(intestazione + riga1 + riga2[:30])  # la seconda riga è a metà
    assert lettore.nuove() == [(1795770000.5, True, 0.052)]
    with open(jtl, "a") as f:
        f.write(riga2[30:])
    assert lettore.nuove() == [(1795770000.6, False, 2.0)]  # esito «timeout»: non riuscita
    assert lettore.nuove() == []
    with open(jtl, "a") as f:
        f.write("riga rotta\n" + riga1)
    assert lettore.nuove() == [(1795770000.5, True, 0.052)]  # la riga che non si legge si salta


def test_l_id_del_run_ha_data_versione_guasto_carico_e_ripetizione():
    ora = datetime(2026, 11, 27, 10, 5, 30, tzinfo=timezone.utc)
    assert run.id_del_run(piano(), ora) == "20261127-100530-V2-F1-W1-r1"
    assert run.id_del_run(piano(None, "W2", "V3"), ora) == "20261127-100530-V3-nessuno-W2-r1"


# --- V3 con 1 e 10 worker fissi (D0025, #130) ---

def con_worker(p, worker):
    return dataclasses.replace(p, worker=worker)


def test_l_id_e_la_variante_dicono_quanti_worker():
    ora = datetime(2026, 12, 5, 10, 5, 30, tzinfo=timezone.utc)
    uno, dieci = con_worker(piano(None, "W2", "V3"), 1), con_worker(piano(None, "W2", "V3"), 10)
    assert run.id_del_run(uno, ora) == "20261205-100530-V3-1w-nessuno-W2-r1"
    assert run.id_del_run(dieci, ora) == "20261205-100530-V3-10w-nessuno-W2-r1"
    assert uno.variante == "1 worker" and dieci.variante == "10 worker" and piano(None, "W2", "V3").variante is None
    # la campagna cerca la cartella dalla fine del nome: un id non deve essere la fine di un altro
    ids = [p.id for p in (piano(None, "W2", "V3"), uno, dieci)]
    assert not any(a != b and a.endswith(b) for a in ids for b in ids)


@pytest.mark.parametrize("p, motivo", [
    (con_worker(piano(None, "W2", "V5"), 10), "solo per V3"),
    (con_worker(piano(None, "W2", "V2"), 1), "solo per V3"),
    (con_worker(piano(None, "W2", "V3"), 0), "almeno un worker"),
])
def test_worker_fuori_da_v3_o_a_zero_e_rifiutato(p, motivo):
    with pytest.raises(run.ErroreRun, match=motivo):
        run.controlla_piano(p)


def test_meta_ha_la_variante(tmp_path):
    _, _, meta = esegui(tmp_path, Finto(), con_worker(piano(None, "W2", "V3"), 10))
    assert meta["versione"] == "V3" and meta["variante"] == "10 worker"
    _, _, meta = esegui(tmp_path, Finto(), piano(None, "W2", "V3"))
    assert meta["variante"] is None


def test_il_reset_vero_accende_i_worker_della_variante(monkeypatch):
    viste = []

    class ResetFinto:
        def __init__(self, kubectl, versione, ingresso, per_zona):
            assert per_zona is False  # in locale le copie dell'API stanno sul nodo `calcolo`
            viste.append(versione)

        def esegui(self):
            return {"durata_s": 1.0, "problemi": []}

    monkeypatch.setattr(run, "leggi_parametri", lambda: {
        "versioni": {"copie_api": 3, "worker_v3": 3, "worker_v5_min": 1, "worker_v5_max": 10}})
    monkeypatch.setattr(run.modulo_reset, "Reset", ResetFinto)
    ambiente = run.AmbienteReale(tempo_massimo_kubectl_s=5)
    ambiente.reset(con_worker(piano(None, "W2", "V3"), 10))
    ambiente.reset(piano(None, "W2", "V3"))
    assert [(v.nome, v.worker) for v in viste] == [("v3", 10), ("v3", 3)]


# --- l'arretrato in V3 e V5 e il guasto che non parte (revisione della #148) ---

def test_in_v3_il_run_aspetta_l_arretrato_oltre_i_due_minuti(tmp_path):
    # l'accettazione non si ferma (fermo 0): il ripristino è subito, ma la coda si svuota 170 s dopo il guasto
    amb = Finto(durata_guasto=0, coda_vuota_dopo=170)
    codice, _, meta = esegui(tmp_path, amb, piano(guasto="F4", versione="V3"))
    assert codice == 0 and meta["stato"] == "completato"
    assert meta["fine_osservazione"]["motivo"] == "ripristino più osservazione"
    assert meta["fine_osservazione"]["ordini_in_attesa"] == 0
    assert amb.fermato_alle - amb.guasto_alle == pytest.approx(170, abs=run.INTERVALLO_CONTROLLO_CODA_S + 1.5)  # non 120


def test_la_coda_si_guarda_solo_dopo_i_due_minuti_e_ogni_pochi_secondi(tmp_path):
    amb = Finto(durata_guasto=0, coda_vuota_dopo=200)
    esegui(tmp_path, amb, piano(guasto="F4", versione="V3"))
    assert min(amb.controlli_coda) >= amb.guasto_alle + 120 - 1.5  # prima non si disturba il broker
    pause = [b - a for a, b in zip(amb.controlli_coda, amb.controlli_coda[1:])]
    assert all(p >= run.INTERVALLO_CONTROLLO_CODA_S - 0.01 for p in pause)


def test_senza_ordini_in_attesa_il_run_di_v3_finisce_come_prima(tmp_path):
    amb = Finto(durata_guasto=0)  # nessun ordine aspetta mai
    _, _, meta = esegui(tmp_path, amb, piano(guasto="F4", versione="V3"))
    assert amb.fermato_alle - amb.guasto_alle == pytest.approx(120, abs=1.5)
    assert meta["fine_osservazione"]["ordini_in_attesa"] == 0


def test_se_l_arretrato_non_si_smaltisce_il_run_si_ferma_al_tetto(tmp_path):
    amb = Finto(durata_guasto=0, coda_vuota_dopo=1e9)
    _, _, meta = esegui(tmp_path, amb, piano(guasto="F4", versione="V3"))
    assert meta["fine_osservazione"]["motivo"] == "tetto raggiunto"
    assert meta["fine_osservazione"]["ordini_in_attesa"] == 1400  # il perché sta in meta.json
    assert amb.fermato_alle == pytest.approx(amb.carico.primo + 600, abs=1.5)


def test_un_broker_che_non_risponde_non_vale_come_nessun_ordine_in_attesa(tmp_path):
    amb = Finto(durata_guasto=0, broker_muto=True)
    _, _, meta = esegui(tmp_path, amb, piano(guasto="F4", versione="V3"))
    assert meta["fine_osservazione"]["motivo"] == "tetto raggiunto"
    assert meta["fine_osservazione"]["ordini_in_attesa"] is None


def test_in_v2_non_si_guarda_la_coda(tmp_path):
    amb = Finto()
    _, _, meta = esegui(tmp_path, amb)
    assert amb.controlli_coda == [] and "ordini_in_attesa" not in meta["fine_osservazione"]


def test_senza_guasto_su_v3_non_si_guarda_la_coda_durante_il_run(tmp_path):
    # il run dura 5 minuti fissi; la coda la aspetta l'esportazione
    amb = Finto(coda_vuota_dopo=1e9)
    amb.guasto_alle = amb.t
    _, _, meta = esegui(tmp_path, amb, piano(guasto=None, versione="V3"))
    assert amb.controlli_coda == [] and meta["fine_osservazione"]["motivo"] == "durata senza guasti"


def test_quando_fermarsi_con_la_coda():
    p = piano(guasto="F4", versione="V3")
    t0, t_r = 1000.0, 1120.0
    dopo = t_r + 120
    assert run.quando_fermarsi(p, dopo, t0, t_r, in_attesa=0) == "ripristino più osservazione"
    assert run.quando_fermarsi(p, dopo, t0, t_r, in_attesa=5) is None
    assert run.quando_fermarsi(p, dopo, t0, t_r, in_attesa=None) is None  # «non so» non vuol dire che nessuno aspetta
    assert run.quando_fermarsi(p, t0 + 600, t0, t_r, in_attesa=5) == "tetto raggiunto"
    assert run.quando_fermarsi(p, dopo - 1, t0, t_r, in_attesa=0) is None  # i due minuti restano


def test_se_lo_script_del_guasto_esce_male_il_run_non_e_completato(tmp_path):
    amb = Finto(codice_guasto=1)
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 3
    assert meta["stato"] == "guasto fallito" and "codice 1" in meta["motivo"] and "guasto.txt" in meta["motivo"]
    assert "guasto.json non c'è" in meta["motivo"]
    assert meta["guasto_codice_uscita"] == 1
    assert meta["fine_osservazione"]["motivo"] == "guasto fallito"
    assert amb.fermato_alle - amb.carico.primo < 120  # non si aspetta il tetto di 10 minuti
    assert amb.chiamate[-1] == "analisi"  # i dati si esportano lo stesso, per capire cosa è successo


def test_uno_script_che_esce_male_dopo_il_guasto_non_butta_via_la_misura(tmp_path):
    # il kill è avvenuto (guasto.json ha l'istante) ma il container non è ripartito nello stesso pod, per esempio
    # in back-off, o in V4 il failover non è finito entro l'attesa: arresto.py esce con 1 e la misura è valida
    amb = Finto(codice_guasto=1, json_subito=True)
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 0 and meta["stato"] == "completato"
    assert meta["guasto_codice_uscita"] == 1
    assert len(meta["avvisi"]) == 1 and "codice 1" in meta["avvisi"][0] and "guasto.txt" in meta["avvisi"][0]
    assert "ripristino_accettazione" in meta  # il run è continuato fino al ripristino
    assert meta["fine_osservazione"]["motivo"] == "ripristino più osservazione"


def test_uno_script_che_esce_bene_ma_senza_guasto_json_e_un_guasto_fallito(tmp_path):
    amb = Finto(guasto_senza_json=True)
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 3 and meta["stato"] == "guasto fallito" and "guasto.json non c'è" in meta["motivo"]
    assert meta["guasto_codice_uscita"] == 0 and meta["avvisi"] == []


def test_un_guasto_riuscito_salva_il_codice_di_uscita(tmp_path):
    _, _, meta = esegui(tmp_path, Finto())
    assert meta["guasto_codice_uscita"] == 0 and meta["stato"] == "completato"


def test_un_processo_reale_che_esce_male_da_il_suo_codice(tmp_path):
    # è quello che `run.py` guarda per sapere se lo script del guasto è riuscito
    import sys
    processo = run.ProcessoReale([sys.executable, "-c", "import sys; print('non trovo il PID'); sys.exit(3)"], tmp_path / "guasto.txt")
    assert processo.attendi(10) == 3 and not processo.vivo()
    assert "non trovo il PID" in (tmp_path / "guasto.txt").read_text()


def test_gli_ordini_in_attesa_sono_i_pronti_non_quelli_in_lavorazione():
    # con il carico acceso ci sono sempre ordini in lavorazione: la coda «vuota» del tutto non arriva (visto in un run vero)
    class Broker(run.AmbienteReale):
        def kubectl(self, parametri, tempo_massimo_s=None):
            return "Timeout: 60.0 seconds ...\nname\tmessages_ready\tmessages_unacknowledged\nordini\t0\t3\nordini.falliti\t7\t0\n"

    assert Broker(tempo_massimo_kubectl_s=7).ordini_in_attesa() == 0

    class SenzaCoda(run.AmbienteReale):
        def kubectl(self, parametri, tempo_massimo_s=None):
            return "name\tmessages_ready\tmessages_unacknowledged\n"

    assert SenzaCoda(tempo_massimo_kubectl_s=7).ordini_in_attesa() is None  # la coda non c'è nell'elenco: non si sa


def test_un_kubectl_che_fallisce_vuol_dire_non_so():
    class Rotto(run.AmbienteReale):
        def kubectl(self, parametri, tempo_massimo_s=None):
            raise run.subprocess.CalledProcessError(1, "kubectl")

    assert Rotto(tempo_massimo_kubectl_s=7).ordini_in_attesa() is None


# --- seconda revisione della #148 ---

def test_se_la_prima_richiesta_e_lenta_il_guasto_resta_al_minuto_2_dalla_prima_partita(tmp_path):
    # la prima richiesta finisce 2 s dopo (avvio a freddo): alla prima lettura non c'è, e t0 sarebbe in ritardo di 0,05 s
    amb = Finto(prima_lenta=2.0)
    _, _, meta = esegui(tmp_path, amb)
    assert datetime.fromisoformat(meta["carico_t0"]).timestamp() == pytest.approx(amb.carico.primo, abs=0.001)
    assert amb.guasto_alle == pytest.approx(amb.carico.primo + 120, abs=0.001)


def test_il_ripristino_non_si_dichiara_con_le_richieste_che_stanno_ancora_per_scadere(tmp_path):
    # Dopo il fermo di 4,3 s il servizio torna per 4 s e poi una copia va e viene fino a 12 s dal guasto. Le richieste
    # scadute arrivano nel jtl 2 s dopo; quelle riuscite subito: guardando tutto quello che c'è, a 9,3 s sembrerebbe
    # che i 5 secondi buoni (da 4,3) ci siano. Il ripristino vero è a 12 s.
    amb = Finto(intermittente=True)
    _, _, meta = esegui(tmp_path, amb)
    ripristino = datetime.fromisoformat(meta["ripristino_accettazione"]).timestamp()
    assert ripristino == pytest.approx(amb.guasto_alle + 12.0, abs=0.1)


def test_le_richieste_mature_sono_quelle_partite_prima_del_timeout_e_di_un_margine():
    ora = 1000.0
    tutte = [(990.0, True, 0.05), (997.0, True, 0.05), (996.0, False, 2.0), (998.5, True, 0.05), (999.9, False, 2.0)]
    # timeout 2 s e margine 1 s: contano solo quelle partite fino a 997 s, in ordine
    assert run.richieste_mature(tutte, ora, 2.0) == [(990.0, True, 0.05), (996.0, False, 2.0), (997.0, True, 0.05)]


def test_se_fermo_o_ritmo_escono_male_il_run_non_e_completato(tmp_path):
    amb = Finto(analisi={"esportazione": 0, "fermo": 0, "ritmo": 1})
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 1 and meta["stato"] == "completato con problemi"
    assert "ritmo è uscito con codice 1" in meta["motivo"] and "ritmo.txt" in meta["motivo"]
    assert "esportazione" not in meta["motivo"] and "fermo" not in meta["motivo"]
    amb = Finto(analisi={"esportazione": 0, "fermo": 1, "ritmo": 0})
    codice, _, meta = esegui(tmp_path / "altro", amb)
    assert codice == 1 and "fermo è uscito con codice 1" in meta["motivo"]
    amb = Finto(analisi={"esportazione": 1, "fermo": 0, "ritmo": 0})
    codice, _, meta = esegui(tmp_path / "terzo", amb)
    assert codice == 1 and "esportazione" in meta["motivo"]


def test_con_tutte_le_analisi_a_posto_il_run_e_completato(tmp_path):
    codice, _, meta = esegui(tmp_path, Finto())
    assert codice == 0 and meta["stato"] == "completato" and "motivo" not in meta


# --- la validità del run (#125) ---

def test_meta_ha_swap_e_carico_del_mac_all_inizio(tmp_path):
    _, _, meta = esegui(tmp_path, Finto())
    assert meta["computer_all_inizio"]["swap_usata_mib"] == 1117.5 and meta["computer_all_inizio"]["carico_1_5_15_min"] == [2.06, 2.15, 2.21]


def test_lo_stato_del_mac_si_annota_anche_a_fine_carico_prima_dell_analisi(tmp_path):
    # validita.py legge il risparmio energetico all'inizio e alla fine del carico: alla fine deve esserci già
    amb = Finto(risparmio_che_si_accende=True)
    _, _, meta = esegui(tmp_path, amb)
    assert meta["computer_all_inizio"]["risparmio_energetico"] is False and meta["computer_a_fine"]["risparmio_energetico"] is True
    assert amb.meta_all_analisi["computer_a_fine"]["risparmio_energetico"] is True


def test_il_campionamento_della_cpu_finisce_con_il_carico_prima_dell_analisi(tmp_path):
    amb = Finto()
    esegui(tmp_path, amb)
    assert amb.chiamate.index("campionamento fermato") < amb.chiamate.index("analisi")
    assert amb.campionamento_fermato_alle == pytest.approx(amb.fermato_alle, abs=0.1)  # nello stesso istante in cui si ferma il carico


def test_i_criteri_scritti_da_validita_restano_in_meta(tmp_path):
    # `Run` riscrive meta.json dalla sua copia in memoria: l'esito di validita.py non deve andare perso
    _, _, meta = esegui(tmp_path, Finto())
    assert meta["criteri_di_validita"] == CRITERI_BUONI


def test_un_criterio_di_validita_non_rispettato_rende_il_run_completato_con_problemi(tmp_path):
    criteri = {"valido": False, "motivi": ["cpu: CPU del computer al massimo 85.0 % (media su 10 s), soglia 70 %"],
               "criteri": {"cpu": {"valido": False, "dettaglio": "CPU al 85 %"}}}
    amb = Finto(analisi={"esportazione": 0, "fermo": 0, "ritmo": 0, "validita": 1}, criteri=criteri)
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 1 and meta["stato"] == "completato con problemi"
    assert meta["motivo"] == "run non valido: cpu: CPU del computer al massimo 85.0 % (media su 10 s), soglia 70 %"
    assert meta["criteri_di_validita"]["valido"] is False  # il run è arrivato in fondo ma la misura non vale


def test_se_validita_non_scrive_niente_meta_dice_none_e_il_motivo_rimanda_al_file(tmp_path):
    amb = Finto(analisi={"esportazione": 0, "fermo": 0, "ritmo": 0, "validita": 2}, criteri=None)
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 1 and meta["criteri_di_validita"] is None and "vedi validita.txt" in meta["motivo"]


def test_con_il_reset_fallito_il_campionamento_non_parte(tmp_path):
    amb = Finto(esito_reset={"durata_s": None, "problemi": ["api non pronta"]})
    esegui(tmp_path, amb)
    assert "campionamento" not in amb.chiamate


def test_se_jmeter_non_invia_nulla_il_campionamento_si_ferma_lo_stesso(tmp_path):
    amb = Finto(carico_che_non_parte=True)
    esegui(tmp_path, amb)
    assert amb.chiamate[-1] == "campionamento fermato"


def test_un_errore_a_meta_ferma_anche_il_campionamento(tmp_path):
    amb = Finto()
    amb.ordini_in_attesa = lambda: (_ for _ in ()).throw(RuntimeError("kubectl è morto"))
    with pytest.raises(RuntimeError):
        esegui(tmp_path, amb, piano(versione="V3"))
    assert amb.chiamate[-1] == "campionamento fermato"


@pytest.mark.parametrize("acceso", [False, True])
def test_lo_stato_del_computer_legge_swap_carico_e_risparmio_energetico(monkeypatch, acceso):
    uscite = {"vm.swapusage": "total = 3072.00M  used = 1700.25M  free = 1371.75M  (encrypted)", "vm.loadavg": "{ 4.12 3.50 3.30 }",
              "-g": f"System-wide power settings:\nCurrently in use:\n lowpowermode         {int(acceso)}\n sleep                1\n"}
    monkeypatch.setattr(run.scalata, "comando", lambda *argomenti: uscite[argomenti[-1]])
    stato = run.stato_computer()
    assert stato["swap_usata_mib"] == 1700.25 and stato["carico_1_5_15_min"] == [4.12, 3.5, 3.3]
    assert stato["swap"].startswith("total = 3072")  # il testo di sysctl resta com'è
    assert stato["risparmio_energetico"] is acceso


def test_lo_stato_del_computer_con_testo_inatteso_non_inventa_numeri(monkeypatch):
    monkeypatch.setattr(run.scalata, "comando", lambda *argomenti: "")
    assert run.stato_computer() == {"swap": "", "swap_usata_mib": None, "carico": "", "carico_1_5_15_min": None,
                                    "risparmio_energetico": None}  # pmset muto: non si sa, e validita.py non dà il run per buono


def test_i_criteri_si_leggono_da_meta_json(tmp_path):
    assert run.leggi_criteri(tmp_path) is None  # niente meta.json
    (tmp_path / "meta.json").write_text(json.dumps({"stato": "completato"}))
    assert run.leggi_criteri(tmp_path) is None
    (tmp_path / "meta.json").write_text(json.dumps({"criteri_di_validita": {"valido": True}}))
    assert run.leggi_criteri(tmp_path) == {"valido": True}


# --- il lettore del jtl con righe su più linee e byte spezzati ---

JTL_INTESTAZIONE = "timeStamp,elapsed,label,responseCode,responseMessage,failureMessage,success,id\n"
JTL_RIGHE = [
    '1795770000500,52,POST /ordini,201,Created,,true,a\n',
    '1795770000600,30,POST /ordini,500,"Internal, Error","Test failed:\nrisposta con è e à, e ""virgolette""\nsu tre righe",false,b\n',
    '1795770000700,40,POST /ordini,201,Created,,true,c\n',
]
JTL_ATTESE = [(1795770000.5, True, 0.052), (1795770000.6, False, 0.03), (1795770000.7, True, 0.04)]


# Le colonne si trovano per nome: il campo su più linee può stare prima di quelli che servono (qui `failureMessage` è
# la prima), e allora una riga spezzata a metà perde timeStamp, elapsed e responseCode.
JTL_FORMATI = [
    (JTL_INTESTAZIONE, JTL_RIGHE, JTL_ATTESE),
    ("failureMessage,timeStamp,elapsed,label,responseCode,success,id\n",
     ['"Test failed:\nè ""x""\nsu tre righe",1795770000500,52,POST /ordini,500,false,a\n',
      ",1795770000600,30,POST /ordini,201,true,b\n",
      '"un\nè",1795770000700,40,POST /ordini,500,false,c\n'],
     [(1795770000.5, False, 0.052), (1795770000.6, True, 0.03), (1795770000.7, False, 0.04)]),
]


@pytest.mark.parametrize("intestazione, righe, attese", JTL_FORMATI)
def test_un_campo_su_piu_linee_non_spezza_la_riga(tmp_path, intestazione, righe, attese):
    jtl = tmp_path / "jmeter.jtl"
    jtl.write_text(intestazione + "".join(righe), encoding="utf-8")
    assert run.LettoreJtl(jtl).nuove() == attese


@pytest.mark.parametrize("intestazione, righe, attese", JTL_FORMATI)
def test_una_lettura_a_meta_di_una_riga_o_di_un_carattere_non_perde_ne_duplica_niente(tmp_path, intestazione, righe, attese):
    # JMeter scrive e noi leggiamo: ogni posizione in cui la lettura può cadere, anche dentro il campo su più linee
    # e dentro «è» e «à» (due byte UTF-8), deve dare le stesse richieste, una volta sola
    dati = (intestazione + "".join(righe)).encode("utf-8")
    for taglio in range(len(dati) + 1):
        jtl = tmp_path / f"jmeter-{taglio}.jtl"
        lettore = run.LettoreJtl(jtl)
        jtl.write_bytes(dati[:taglio])
        trovate = lettore.nuove()
        with open(jtl, "ab") as f:
            f.write(dati[taglio:])
        trovate += lettore.nuove()
        assert trovate == attese, f"lettura tagliata al byte {taglio}"


def test_una_riga_rotta_con_una_virgoletta_sola_non_blocca_il_lettore_per_sempre(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "LIMITE_RECORD_JTL_B", 200)
    jtl = tmp_path / "jmeter.jtl"
    lettore = run.LettoreJtl(jtl)
    jtl.write_text(JTL_INTESTAZIONE + JTL_RIGHE[0] + '1795770000550,1,POST /ordini,500,"mai chiusa\n', encoding="utf-8")
    assert lettore.nuove() == [JTL_ATTESE[0]]
    with open(jtl, "a", encoding="utf-8") as f:
        f.write("x" * 300 + "\n")  # la riga rotta non si chiude: oltre il limite si scarta
    assert lettore.nuove() == []
    with open(jtl, "a", encoding="utf-8") as f:
        f.write(JTL_RIGHE[2])
    assert lettore.nuove() == [JTL_ATTESE[2]]


# --- i processi veri: il gruppo, la porta, il tempo massimo di kubectl ---

def aspetta(condizione, secondi=10.0):
    scadenza = time.monotonic() + secondi
    while not condizione() and time.monotonic() < scadenza:
        time.sleep(0.05)
    return condizione()


def vivo(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def script_con_figlio(tmp_path):
    """Uno «script» come carico.py: lancia un figlio (come JMeter) e ne scrive il PID."""
    return ["-c", "import subprocess, sys, time; f = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']); "
                  "open(sys.argv[1], 'w').write(str(f.pid)); time.sleep(120)", str(tmp_path / "figlio.pid")]


def test_terminare_un_processo_ferma_anche_i_suoi_figli(tmp_path):
    processo = run.ProcessoReale([sys.executable, *script_con_figlio(tmp_path)], tmp_path / "guasto.txt")
    assert aspetta(lambda: (tmp_path / "figlio.pid").exists() and (tmp_path / "figlio.pid").read_text() != "")
    figlio = int((tmp_path / "figlio.pid").read_text())
    assert vivo(figlio)
    processo.termina(attesa_s=3)
    assert not processo.vivo() and aspetta(lambda: not vivo(figlio), 5)  # con terminate() il figlio restava acceso


def test_se_i_comandi_a_jmeter_non_arrivano_si_ferma_tutto_il_gruppo(tmp_path, monkeypatch):
    # come nella prova di Francesco: un carico.py finto con un figlio e una porta su cui non ascolta nessuno
    monkeypatch.setattr(run.CaricoReale, "COMANDI", ((b"Shutdown", 0.2), (b"StopTestNow", 0.2)))
    carico = run.CaricoReale([sys.executable, *script_con_figlio(tmp_path)], tmp_path, run.porta_udp_libera())
    assert aspetta(lambda: (tmp_path / "figlio.pid").exists() and (tmp_path / "figlio.pid").read_text() != "")
    figlio = int((tmp_path / "figlio.pid").read_text())
    inizio = time.monotonic()
    carico.ferma()
    assert time.monotonic() - inizio < 8
    assert not carico.vivo() and aspetta(lambda: not vivo(figlio), 5)


def test_se_carico_py_e_morto_e_jmeter_no_si_ferma_lo_stesso(tmp_path, monkeypatch):
    # carico.py esce (per esempio ucciso) e il suo figlio, JMeter, resta: il gruppo è ancora vivo
    monkeypatch.setattr(run.CaricoReale, "COMANDI", ((b"Shutdown", 0.2), (b"StopTestNow", 0.2)))
    script = ["-c", "import subprocess, sys; f = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']); "
                    "open(sys.argv[1], 'w').write(str(f.pid))", str(tmp_path / "figlio.pid")]
    carico = run.CaricoReale([sys.executable, *script], tmp_path, run.porta_udp_libera())
    assert aspetta(lambda: not carico.vivo())
    figlio = int((tmp_path / "figlio.pid").read_text())
    assert vivo(figlio) and carico.gruppo_vivo()
    carico.ferma()
    assert aspetta(lambda: not vivo(figlio), 5)


def test_i_comandi_vanno_alla_porta_scelta_dal_run(tmp_path, monkeypatch):
    # un JMeter finto che ascolta solo sulla porta del run: Shutdown basta, senza dover uccidere niente
    porta = run.porta_udp_libera()
    script = ["-c", "import socket, sys\ns = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)\n"
                    "s.bind(('127.0.0.1', int(sys.argv[1])))\nopen(sys.argv[2], 'w').write('pronto')\n"
                    "dato, _ = s.recvfrom(100)\nsys.exit(0 if dato == b'Shutdown' else 5)", str(porta), str(tmp_path / "pronto")]
    carico = run.CaricoReale([sys.executable, *script], tmp_path, porta)
    assert aspetta(lambda: (tmp_path / "pronto").exists())
    carico.ferma()
    assert carico.attendi(5) == 0  # ha ricevuto `Shutdown` e basta


def test_la_porta_dei_comandi_e_una_porta_libera_diversa_a_ogni_volta():
    porte = {run.porta_udp_libera() for _ in range(3)}
    assert all(1024 < p < 65536 for p in porte)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", porte.pop()))  # è davvero libera


def test_il_controllo_della_coda_ha_un_tempo_massimo_e_il_reset_no(monkeypatch):
    chiamate = []

    def finto_run(comando, **opzioni):
        chiamate.append(opzioni.get("timeout", "mancante"))
        return run.subprocess.CompletedProcess(comando, 0, stdout="name\tmessages_ready\tmessages_unacknowledged\nordini\t4\t1\n", stderr="")

    monkeypatch.setattr(run.subprocess, "run", finto_run)
    ambiente = run.AmbienteReale(tempo_massimo_kubectl_s=9)
    assert ambiente.ordini_in_attesa() == 4 and chiamate == [9]
    ambiente.kubectl(["rollout", "status", "deployment/api", "--timeout=180s"])  # come il reset: ha già il suo --timeout
    assert chiamate == [9, None]


def test_un_kubectl_appeso_vuol_dire_non_so(monkeypatch):
    def appeso(comando, **opzioni):
        raise run.subprocess.TimeoutExpired(comando, opzioni["timeout"])

    monkeypatch.setattr(run.subprocess, "run", appeso)
    assert run.AmbienteReale(tempo_massimo_kubectl_s=9).ordini_in_attesa() is None


# --- le sonde dell'API (#161) -----------------------------------------------------------------------------------------

PARAMETRI_SONDE = {"sonda_veloce_pronta_periodo_s": 1, "sonda_veloce_viva_periodo_s": 2,
                   "sonda_standard_pronta_periodo_s": 10, "sonda_standard_viva_periodo_s": 10}


def deployment(pronta=1, viva=2):
    api = {"name": "api"}
    if pronta is not None:
        api["readinessProbe"] = {"periodSeconds": pronta}
    if viva is not None:
        api["livenessProbe"] = {"periodSeconds": viva}
    return {"spec": {"template": {"spec": {"containers": [{"name": "altro"}, api]}}}}


def test_con_f7_il_nome_e_la_variante_dicono_le_sonde():
    veloci, standard = piano("F7"), dataclasses.replace(piano("F7"), sonde="standard")
    assert (veloci.id, veloci.variante) == ("V2-veloci-F7-W1-r1", "sonde veloci")
    assert (standard.id, standard.variante) == ("V2-standard-F7-W1-r1", "sonde standard")
    # la campagna trova la cartella dalla fine del nome: nessuno dei due deve finire come l'altro
    assert not f"data-{standard.id}".endswith(veloci.id) and not f"data-{veloci.id}".endswith(standard.id)
    assert (piano("F1").id, piano("F1").variante) == ("V2-F1-W1-r1", None)  # fuori da F7 non cambia niente


@pytest.mark.parametrize("guasto", ["F1", None])
def test_le_sonde_standard_solo_con_f7(guasto):
    run.controlla_piano(dataclasses.replace(piano("F7"), sonde="standard"))
    with pytest.raises(run.ErroreRun, match="solo con il guasto F7"):
        run.controlla_piano(dataclasses.replace(piano(guasto), sonde="standard"))
    with pytest.raises(run.ErroreRun, match="sonde lente"):
        run.controlla_piano(dataclasses.replace(piano("F7"), sonde="lente"))


def test_le_sonde_accese_giuste_non_danno_problemi():
    assert run.giudica_sonde(deployment(), "V2", "veloci", PARAMETRI_SONDE) == {
        "configurazione": "veloci", "pronta_periodo_s": 1, "viva_periodo_s": 2, "problemi": []}
    assert run.giudica_sonde(deployment(10, 10), "V2", "standard", PARAMETRI_SONDE)["problemi"] == []


@pytest.mark.parametrize("accese, dichiarate, comando", [
    ((1, 2), "standard", "`make v2-sonde-standard`"),
    ((10, 10), "veloci", "`make v2`"),
    ((10, 2), "standard", "`make v2-sonde-standard`"),  # una sola delle due sbagliata
    ((1, None), "veloci", "`make v2`"),                 # una sonda che non c'è
    ((None, None), "veloci", "`make v2`"),
])
def test_le_sonde_accese_sbagliate_si_dicono_con_il_comando(accese, dichiarate, comando):
    esito = run.giudica_sonde(deployment(*accese), "V2", dichiarate, PARAMETRI_SONDE)
    assert len(esito["problemi"]) == 1 and comando in esito["problemi"][0]
    assert (esito["pronta_periodo_s"], esito["viva_periodo_s"]) == accese


def test_un_deployment_senza_il_contenitore_api_e_un_problema():
    assert run.giudica_sonde({}, "V2", "veloci", PARAMETRI_SONDE)["problemi"]


def test_un_run_con_le_sonde_sbagliate_non_parte_e_meta_dice_perche(tmp_path):
    sbagliate = run.giudica_sonde(deployment(), "V2", "standard", PARAMETRI_SONDE)
    amb = Finto(sonde=sbagliate)
    codice, _, meta = esegui(tmp_path, amb, dataclasses.replace(piano("F7"), sonde="standard"))
    assert codice == run.SONDE_NON_VERIFICATE == 5
    assert meta["stato"] == "sonde non verificate" and "make v2-sonde-standard" in meta["motivo"]
    assert (meta["variante"], meta["sonde"]["pronta_periodo_s"]) == ("sonde standard", 1)
    assert amb.chiamate == ["grafana", "riposo", "reset", "sonde"]  # niente carico né guasto


def test_sonde_che_non_si_leggono_il_run_non_parte(tmp_path):
    amb = Finto(sonde=run.subprocess.CalledProcessError(1, "kubectl", stderr="deployments.apps \"api\" not found"))
    codice, _, meta = esegui(tmp_path, amb)
    assert codice == 5 and meta["stato"] == "sonde non verificate" and "not found" in meta["motivo"]
    assert "carico" not in amb.chiamate


def test_meta_riporta_le_sonde_di_ogni_run(tmp_path):
    _, _, meta = esegui(tmp_path, Finto())
    assert meta["sonde"] == {"configurazione": "veloci", "pronta_periodo_s": 1, "viva_periodo_s": 2, "problemi": []}


def test_il_controllo_vero_legge_il_deployment_api(monkeypatch):
    comandi = []

    def finto_run(comando, **opzioni):
        comandi.append((comando, opzioni["timeout"]))
        return run.subprocess.CompletedProcess(comando, 0, stdout=json.dumps(deployment(10, 10)), stderr="")

    monkeypatch.setattr(run.subprocess, "run", finto_run)
    monkeypatch.setattr(run, "leggi_parametri", lambda: {"sonde": PARAMETRI_SONDE})
    ambiente = run.AmbienteReale(tempo_massimo_kubectl_s=9)
    assert ambiente.controlla_sonde(dataclasses.replace(piano("F7"), sonde="standard"))["problemi"] == []
    assert ambiente.controlla_sonde(piano("F7"))["problemi"]
    assert comandi[0] == (["kubectl", "--context", "kind-kintsugi", "get", "deployment", "api", "-o", "json"], 9)
