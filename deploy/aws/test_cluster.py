"""Il file del cluster AWS (issue #109) rispetta D0009, senza account e senza eksctl. Serve PyYAML.

    pytest -q deploy/aws

La prova completa è `eksctl create cluster -f deploy/aws/cluster.yaml --dry-run`, che però chiede le credenziali AWS.
"""
import json
import re
from pathlib import Path

import yaml

AWS = Path(__file__).resolve().parent
KIND = AWS.parent / "k8s" / "kind-cluster.yaml"
PARAMETRI = yaml.safe_load((AWS.parents[1] / "config" / "parametri.yaml").read_text(encoding="utf-8"))
CLUSTER = yaml.safe_load((AWS / "cluster.yaml").read_text(encoding="utf-8"))
ETICHETTA = {"progetto": "kintsugi"}


def componente(nome: str) -> dict:
    return next(a for a in CLUSTER["addons"] if a["name"] == nome)


def test_kubernetes_e_la_stessa_versione_del_cluster_locale():
    locali = {re.search(r":v(\d+\.\d+)", n["image"]).group(1)
              for n in yaml.safe_load(KIND.read_text(encoding="utf-8"))["nodes"]}
    # Deve essere una stringa: senza virgolette YAML legge un numero, e 1.40 diventerebbe 1.4.
    assert locali == {CLUSTER["metadata"]["version"]}


def test_regione_e_zone():
    regione = CLUSTER["metadata"]["region"]
    assert regione == "eu-north-1"
    assert len(set(CLUSTER["availabilityZones"])) >= 2
    assert all(z[:-1] == regione for z in CLUSTER["availabilityZones"])


def test_nodi_fissi_e_non_burstable():
    for gruppo in CLUSTER["managedNodeGroups"]:
        assert not re.match(r"t\d", gruppo["instanceType"]), "D0009 esclude la famiglia t"
        assert gruppo["minSize"] == gruppo["desiredCapacity"] == gruppo["maxSize"]
        assert set(gruppo["availabilityZones"]) <= set(CLUSTER["availabilityZones"])


def test_un_nodo_per_zona_piu_la_macchina_di_jmeter():
    gruppi = {g["name"]: g for g in CLUSTER["managedNodeGroups"]}
    jmeter = gruppi.pop("jmeter")
    assert sum(g["desiredCapacity"] for g in gruppi.values()) == PARAMETRI["aws"]["aws_nodi"]
    assert len({g["availabilityZones"][0] for g in gruppi.values()}) == PARAMETRI["aws"]["aws_nodi"]
    # Database, broker e Prometheus stanno sull'unico nodo `dati`: i loro dischi non cambiano zona.
    assert sorted(g["labels"]["kintsugi/ruolo"] for g in gruppi.values()) == ["calcolo", "calcolo", "dati"]
    assert jmeter["taints"][0]["effect"] == "NoSchedule"
    assert {g["instanceType"] for g in CLUSTER["managedNodeGroups"]} == {"m7i-flex.large"}


def test_senza_nat_i_nodi_stanno_nelle_sottoreti_pubbliche():
    assert CLUSTER["vpc"]["nat"]["gateway"] == "Disable"
    assert all(g["privateNetworking"] is False for g in CLUSTER["managedNodeGroups"])


def test_etichetta_comune():
    assert CLUSTER["metadata"]["tags"] == ETICHETTA
    assert all(g["tags"] == ETICHETTA for g in CLUSTER["managedNodeGroups"])
    # I dischi li crea il driver, il bilanciatore il controller: non ereditano l'etichetta del cluster.
    dischi = json.loads(componente("aws-ebs-csi-driver")["configurationValues"])
    assert dischi["controller"]["extraVolumeTags"] == ETICHETTA
    assert "--set defaultTags.progetto=kintsugi" in (AWS / "Makefile").read_text(encoding="utf-8")


def test_componenti_con_versione_e_permessi():
    assert all(a.get("version") for a in CLUSTER["addons"])
    assert componente("aws-ebs-csi-driver")["podIdentityAssociations"][0]["permissionPolicyARNs"]
    alb = CLUSTER["iam"]["podIdentityAssociations"][0]
    assert alb["serviceAccountName"] == "aws-load-balancer-controller"
    assert alb["wellKnownPolicies"]["awsLoadBalancerController"] is True
    # Senza l'agente i permessi non arrivano ai pod.
    assert componente("eks-pod-identity-agent")


def test_nessuna_credenziale_nella_cartella():
    chiave = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|aws_secret_access_key\s*=|\b\d{12}\b")
    for f in AWS.rglob("*"):
        # .locale non si versiona: ha l'indirizzo delle immagini e i permessi del cluster.
        if f.is_file() and not {".locale", "__pycache__"} & set(f.relative_to(AWS).parts):
            assert not chiave.search(f.read_text(encoding="utf-8")), f.name
