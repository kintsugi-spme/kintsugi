"""Il cruscotto di Grafana (issue #115) chiede solo cose che Prometheus raccoglie: senza cluster e senza PyYAML.

    pytest -q deploy/k8s

Un nome sbagliato o una metrica scartata da Prometheus non dà errore: il grafico resta vuoto, e lo si scopre solo
guardando un run.
"""
import json
import re
from pathlib import Path

K8S = Path(__file__).resolve().parent
GRAFANA = K8S / "grafana"


def cruscotto() -> dict:
    return json.loads((GRAFANA / "run.json").read_text(encoding="utf-8"))


def espressioni() -> list[str]:
    return [s["expr"] for p in cruscotto()["panels"] for s in p["targets"]]


def metriche(espressione: str) -> set[str]:
    return set(re.findall(r"\b(?:rabbitmq|container|kube)_\w+", espressione))


def raccolte() -> set[str]:
    """I nomi che prometheus.modello.yml tiene (`action: keep` su `__name__`)."""
    modello = (K8S / "osservabilita" / "prometheus.modello.yml").read_text(encoding="utf-8")
    filtri = re.findall(r'source_labels: \[__name__\], regex: "([^"]+)", action: keep', modello)
    assert len(filtri) == 2, "il modello di Prometheus è cambiato: aggiorna questa prova"
    return {nome for filtro in filtri for nome in filtro.split("|")}


def test_il_cruscotto_mostra_coda_copie_cpu_e_memoria():
    usate = set().union(*(metriche(e) for e in espressioni()))
    assert {"rabbitmq_detailed_queue_messages_ready", "kube_deployment_status_replicas_ready",
            "container_cpu_usage_seconds_total", "container_memory_working_set_bytes"} <= usate


def test_ogni_metrica_del_cruscotto_e_raccolta_da_prometheus():
    modello = (K8S / "osservabilita" / "prometheus.modello.yml").read_text(encoding="utf-8")
    assert "family: [queue_coarse_metrics]" in modello  # da qui vengono le rabbitmq_detailed_queue_messages*
    tenute = raccolte()
    for espressione in espressioni():
        nomi = metriche(espressione)
        assert nomi, f"nessuna metrica riconosciuta in: {espressione}"
        for nome in nomi:
            assert nome in tenute or nome.startswith("rabbitmq_detailed_queue_messages"), nome


def test_la_cpu_si_media_su_un_minuto():
    # il kubelet la aggiorna ogni 11-18 s: con finestre più corte (anche $__rate_interval, 20 s) il grafico ha buchi
    [cpu] = [e for e in espressioni() if "container_cpu_usage_seconds_total" in e]
    assert cpu.endswith("[1m]))")


def test_ogni_grafico_usa_la_sorgente_dati_del_repository():
    sorgente = (GRAFANA / "sorgente.modello.yml").read_text(encoding="utf-8")
    uid = re.search(r"^\s+uid: (\S+)$", sorgente, re.MULTILINE).group(1)
    assert all(p["datasource"]["uid"] == uid for p in cruscotto()["panels"])


def test_la_porta_del_service_e_quella_che_kind_porta_sul_computer():
    servizio = (GRAFANA / "grafana.yaml").read_text(encoding="utf-8")
    porta = re.search(r"nodePort: (\d+)", servizio).group(1)
    assert f"containerPort: {porta}   # NodePort di Grafana" in (K8S / "kind-cluster.yaml").read_text(encoding="utf-8")
