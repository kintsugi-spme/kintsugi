"""I manifest di AWS (issue #203) sono quelli locali più le differenze dichiarate. Servono PyYAML e kubectl, nessun cluster.

    pytest -q deploy/aws
"""
import copy
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

AWS = Path(__file__).resolve().parent
RADICE = AWS.parents[1]
LOCALE = AWS.parent / "k8s"
PARAMETRI = yaml.safe_load((RADICE / "config" / "parametri.yaml").read_text(encoding="utf-8"))
ZONA = "topology.kubernetes.io/zone"


@pytest.fixture(scope="module", autouse=True)
def file_generati():
    subprocess.run([sys.executable, str(LOCALE / "parametri.py")], check=True, capture_output=True)


def componi(cartella: Path) -> dict[tuple[str, str], dict]:
    testo = subprocess.run(["kubectl", "kustomize", str(cartella)], check=True, capture_output=True, text=True).stdout
    return {(o["kind"], o["metadata"]["name"]): o for o in yaml.safe_load_all(testo)}


def modello(oggetto: dict) -> dict:
    return oggetto["spec"]["template"]["spec"]


@pytest.mark.parametrize("versione", ["v2", "v3"])
def test_ogni_versione_e_quella_locale_piu_le_differenze_dichiarate(versione):
    locale, aws = componi(LOCALE / "overlays" / versione), componi(AWS / "k8s" / versione)
    atteso = copy.deepcopy(locale)
    for nome in ("api", "worker"):
        if ("Deployment", nome) in atteso:
            modello(atteso["Deployment", nome])["containers"][0]["imagePullPolicy"] = "IfNotPresent"
    modello(atteso["Deployment", "api"])["topologySpreadConstraints"] = [
        {"maxSkew": 1, "topologyKey": ZONA, "whenUnsatisfiable": "DoNotSchedule", "labelSelector": {"matchLabels": {"app": "api"}}}]
    # Tutto il resto (copie, risorse, sonde, tempi, volumi) è identico: una differenza nuova fa fallire qui.
    assert aws == atteso


def test_una_copia_dell_api_per_zona_ci_sta():
    cluster = yaml.safe_load((AWS / "cluster.yaml").read_text(encoding="utf-8"))
    zone = {z for g in cluster["managedNodeGroups"] if not g.get("taints") for z in g["availabilityZones"]}
    assert len(zone) == PARAMETRI["versioni"]["copie_api"]


def test_i_controlli_dell_alb_sono_quelli_dei_parametri():
    ingresso = componi(AWS / "k8s" / "fisso")["Ingress", "api"]
    note = {k.removeprefix("alb.ingress.kubernetes.io/"): v for k, v in ingresso["metadata"]["annotations"].items()}
    aws = PARAMETRI["aws"]
    assert note["healthcheck-interval-seconds"] == str(aws["alb_controllo_ogni_s"])
    assert note["healthcheck-timeout-seconds"] == str(aws["alb_controllo_timeout_s"])
    assert note["unhealthy-threshold-count"] == str(aws["alb_fallimenti_di_fila"])
    assert note["healthy-threshold-count"] == str(aws["alb_successi_di_fila"])
    api = modello(componi(AWS / "k8s" / "v2")["Deployment", "api"])["containers"][0]
    assert note["healthcheck-path"] == api["readinessProbe"]["httpGet"]["path"]
    # Non raggiungibile da Internet, e con i pod come destinazioni: senza, il pod readiness gate non si attiva.
    assert (note["scheme"], note["target-type"]) == ("internal", "ip")


def test_l_ingresso_porta_alle_copie_dell_api():
    fisso = componi(AWS / "k8s" / "fisso")
    servizio = fisso["Ingress", "api"]["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]
    service = fisso["Service", servizio["name"]]["spec"]
    api = componi(AWS / "k8s" / "v3")["Deployment", "api"]["spec"]["template"]
    assert service["ports"][0]["port"] == servizio["port"]["number"]
    assert service["ports"][0]["targetPort"] == api["spec"]["containers"][0]["ports"][0]["containerPort"]
    assert service["selector"].items() <= api["metadata"]["labels"].items()


def test_cio_che_resta_acceso_non_ha_l_etichetta_che_make_togli_cancella():
    for oggetto in componi(AWS / "k8s" / "fisso").values():
        assert "app.kubernetes.io/part-of" not in oggetto["metadata"].get("labels", {})


def test_i_dischi_sono_gp3_predefiniti_e_spariscono_con_il_volume():
    disco = componi(AWS / "k8s" / "fisso")["StorageClass", "gp3"]
    assert disco["metadata"]["annotations"]["storageclass.kubernetes.io/is-default-class"] == "true"
    assert (disco["parameters"]["type"], disco["reclaimPolicy"], disco["volumeBindingMode"]) == ("gp3", "Delete", "WaitForFirstConsumer")
    volumi = [o for (tipo, _), o in componi(AWS / "k8s" / "v3").items() if tipo == "PersistentVolumeClaim"]
    assert volumi and all("storageClassName" not in v["spec"] for v in volumi)  # usano la classe predefinita
