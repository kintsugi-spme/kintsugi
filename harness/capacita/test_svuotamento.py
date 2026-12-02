"""Prove dello script che misura la capacità dei worker (solo libreria standard, nessun servizio).

    pytest -q harness/capacita
"""

import json

import pytest

import scalata
import svuotamento
from scalata import ErroreScalata


def test_gli_ordini_accettati_sono_quelli_con_risposta_2xx(tmp_path):
    percorso = tmp_path / "riempimento.csv"
    percorso.write_text("ts_invio,id,esito,tempo_risposta_s\n"
                        "2026-12-01T10:00:00+00:00,a,202,0.005\n"
                        "2026-12-01T10:00:00+00:00,b,202,0.005\n"
                        "2026-12-01T10:00:01+00:00,c,503,0.050\n"
                        "2026-12-01T10:00:01+00:00,d,timeout,2.0\n", encoding="utf-8")
    assert svuotamento.ordini_accettati(percorso) == 2


def test_gli_ordini_salvati_per_secondo_si_leggono_dall_uscita_di_psql():
    uscita = "secondo,ordini\n2026-12-01T10:00:00+00:00,17\n2026-12-01T10:00:01+00:00,18\n"
    assert svuotamento.righe_salvati(uscita) == [["2026-12-01T10:00:00+00:00", "17"], ["2026-12-01T10:00:01+00:00", "18"]]


def test_un_intestazione_diversa_da_quella_attesa_e_un_errore():
    with pytest.raises(Exception, match="intestazione"):
        svuotamento.righe_salvati("a,b\n1,2\n")


def test_l_istante_del_database_si_legge_dall_uscita_di_psql():
    quando = svuotamento.istante_db("ora\n2026-12-01T10:00:00.123+00:00\n")
    assert quando.isoformat() == "2026-12-01T10:00:00.123000+00:00"


def pods(*riavvii, fase="Running"):
    return {"items": [{"status": {"phase": fase, "containerStatuses": [{"restartCount": r}]}} for r in riavvii]}


def test_i_riavvii_sono_la_somma_di_tutti_i_container_e_i_lavori_finiti_non_contano():
    assert svuotamento.riavvii(pods(0, 2, 1)) == 3
    assert svuotamento.riavvii(pods(0, 0)) == 0
    assert svuotamento.riavvii({"items": pods(5, fase="Succeeded")["items"] + pods(1)["items"]}) == 1


def deployment(replicas, pronte, aggiornate=None, generazione=3, osservata=3):
    return {"metadata": {"generation": generazione},
            "status": {"observedGeneration": osservata, "replicas": replicas, "readyReplicas": pronte,
                       "updatedReplicas": replicas if aggiornate is None else aggiornate}}


def test_i_worker_sono_pronti_quando_ci_sono_tutte_le_k_copie_e_sono_pronte():
    assert svuotamento.worker_pronti(deployment(3, 3), 3)
    assert not svuotamento.worker_pronti(deployment(3, 2), 3)
    assert not svuotamento.worker_pronti(deployment(1, 1), 3)


def test_subito_dopo_scale_lo_stato_e_quello_di_prima_e_non_vale():
    # `kubectl scale` ha alzato la generazione a 4, ma il controllore non l'ha ancora vista: gli stati dicono ancora 1 pronto
    assert not svuotamento.worker_pronti(deployment(1, 1, generazione=4, osservata=3), 1)


def test_attendi_ripete_finche_la_condizione_e_vera_e_dice_quanto_ha_aspettato():
    tempo = [0.0]
    risposte = iter([False, False, True])

    def dormi(s):
        tempo[0] += s

    aspettato = svuotamento.attendi(lambda: next(risposte), "x", 10, pausa_s=2, orologio=lambda: tempo[0], dormi=dormi)
    assert aspettato == 4


def test_attendi_da_errore_dopo_il_tempo_massimo():
    tempo = [0.0]

    def dormi(s):
        tempo[0] += s

    with pytest.raises(ErroreScalata, match="3 worker pronti: non succede entro 5 s"):
        svuotamento.attendi(lambda: False, "3 worker pronti", 5, pausa_s=2, orologio=lambda: tempo[0], dormi=dormi)


class FintoKubectl:
    """Un kubectl che risponde in base ai comandi, e si ricorda quelli ricevuti."""

    def __init__(self, deploy_pronti_dopo=1):
        self.comandi = []
        self.richieste_deploy = 0
        self.deploy_pronti_dopo = deploy_pronti_dopo

    def __call__(self, argomenti, input=None):
        self.comandi.append(argomenti)
        if argomenti[:2] == ["scale", "deploy/worker"]:
            self.k = int(argomenti[2].split("=")[1])
            return ""
        if argomenti[:3] == ["get", "pods", "-l"]:
            return json.dumps({"items": []})
        if argomenti[:2] == ["get", "deploy/worker"]:
            self.richieste_deploy += 1
            pronte = self.k if self.richieste_deploy >= self.deploy_pronti_dopo else 0
            return json.dumps(deployment(self.k, pronte))
        raise AssertionError(f"comando inatteso: {argomenti}")


def test_scalare_a_k_worker_aspetta_che_siano_tutti_pronti():
    kubectl = FintoKubectl(deploy_pronti_dopo=3)
    svuotamento.scala_worker(kubectl, 10, dormi=lambda s: None)
    assert kubectl.comandi[0] == ["scale", "deploy/worker", "--replicas=10"]
    assert kubectl.richieste_deploy == 3


def test_scalare_a_zero_aspetta_che_non_resti_nessun_pod():
    kubectl = FintoKubectl()
    svuotamento.scala_worker(kubectl, 0, dormi=lambda s: None)
    assert kubectl.comandi[0] == ["scale", "deploy/worker", "--replicas=0"]
    assert ["get", "pods", "-l", "app=worker", "-o", "json"] in kubectl.comandi


def test_la_coda_degli_ordini_si_legge_da_rabbitmqctl():
    uscita = "name\tmessages_ready\tmessages_unacknowledged\nordini.falliti\t0\t0\nordini\t19990\t1\n"
    assert svuotamento.coda_ordini(lambda argomenti: uscita) == (19990, 1)


def test_senza_la_coda_ordini_e_un_errore():
    with pytest.raises(ErroreScalata, match="non ha elencato la coda"):
        svuotamento.coda_ordini(lambda argomenti: "name\tmessages_ready\tmessages_unacknowledged\n")


def computer(**campi):
    base = {"risparmio_energetico": False, "alimentazione": "rete", "batteria_percentuale": 80}
    return {**base, **campi}


def test_un_mac_a_posto_non_ha_avvisi():
    assert scalata.controlli_computer(computer(), prova=False) == []


def test_a_batteria_ma_carica_si_misura_con_un_avviso():
    assert scalata.controlli_computer(computer(alimentazione="batteria", batteria_percentuale=60), prova=False) == ["il Mac è alimentato a batteria"]


def test_con_il_risparmio_energetico_acceso_non_si_misura_salvo_prova():
    with pytest.raises(ErroreScalata, match="risparmio energetico"):
        scalata.controlli_computer(computer(risparmio_energetico=True), prova=False)
    avvisi = scalata.controlli_computer(computer(risparmio_energetico=True), prova=True)
    assert any("PROVA" in a for a in avvisi)


def test_a_batteria_sotto_il_25_per_cento_non_si_misura_salvo_prova():
    scarico = computer(alimentazione="batteria", batteria_percentuale=20)
    with pytest.raises(ErroreScalata, match="sotto il 25 %"):
        scalata.controlli_computer(scarico, prova=False)
    assert scalata.controlli_computer(scarico, prova=True) == ["il Mac è alimentato a batteria"]
