"""Prove dello script di pulizia (issue #110) con un comando `aws` finto: nessun account, nessuna rete.

    pytest -q deploy/aws

La prova sull'account vero, vuoto e poi con il cluster acceso (#111), è nel diario.
"""
import os
import re
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "pulizia.sh"
QUI, ALTRA = "eu-north-1", "eu-west-1"
FINTO = "1234" * 3   # un numero di account inventato: test_cluster.py non ne vuole scritti nei file
DIVIETO = (f"An error occurred (UnauthorizedOperation): User: arn:aws:sts::{FINTO}:assumed-role/x is not authorized "
           "with an explicit deny in a service control policy")

# Risponde con il file «servizio operazione regione», se c'è; altrimenti niente, cioè nessuna risorsa.
AWS_FINTO = """#!/bin/bash
regione=nessuna
for ((i = 1; i <= $#; i++)); do [ "${!i}" != --region ] || { j=$((i + 1)); regione=${!j}; }; done
echo "$1 $2 $regione" >>"$FINTA/chiamate"
f="$FINTA/$1 $2 $regione"
[ ! -f "$f" ] || cat "$f"
[ ! -f "$f.err" ] || { cat "$f.err" >&2; exit 254; }
"""


class Account:
    def __init__(self, cartella: Path):
        self.cartella = cartella
        (cartella / "aws").write_text(AWS_FINTO)
        (cartella / "aws").chmod(0o755)
        self.risponde("ec2 describe-regions", QUI, ALTRA)

    def risponde(self, comando, *righe, regione=QUI):
        (self.cartella / f"{comando} {regione}").write_text("".join(r + "\n" for r in righe))

    def fallisce(self, comando, errore, regione=QUI):
        (self.cartella / f"{comando} {regione}.err").write_text(errore + "\n")

    def pulizia(self, **altro):
        ambiente = {**os.environ, "PATH": f"{self.cartella}:{os.environ['PATH']}", "FINTA": str(self.cartella)}
        for nome in ("REGIONE", "TIENI_IMMAGINI"):
            ambiente.pop(nome, None)
        ambiente |= altro
        r = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=ambiente, timeout=60)
        return r.returncode, r.stdout + r.stderr


@pytest.fixture
def account(tmp_path):
    return Account(tmp_path)


def test_account_vuoto(account):
    codice, testo = account.pulizia()
    assert codice == 0
    assert "Non è rimasto nulla" in testo


@pytest.mark.parametrize("comando, riga", [
    ("eks list-clusters", "kintsugi-prova"),
    ("cloudformation describe-stacks", "eksctl-kintsugi-prova-cluster\tDELETE_FAILED"),
    ("ec2 describe-instances", "i-0a\tm7i-flex.large\tstopped"),
    ("ec2 describe-nat-gateways", "nat-0a\tavailable"),
    ("elbv2 describe-load-balancers", "k8s-default-prova\tapplication\tactive"),
    ("elb describe-load-balancers", "vecchio"),
    ("ec2 describe-security-groups", "sg-0a\tk8s-traffic-kintsugi"),
    ("ec2 describe-volumes", "vol-0a\t10\tavailable"),
    ("ec2 describe-snapshots", "snap-0a\t10\tcompleted"),
    ("ec2 describe-addresses", "eipalloc-0a\t192.0.2.1"),
    ("ec2 describe-network-interfaces", "eni-0a\tavailable\tELB app"),
])
def test_ogni_risorsa_rimasta_si_vede(account, comando, riga):
    account.risponde(comando, riga)
    codice, testo = account.pulizia()
    assert codice == 1
    assert riga in testo
    assert "RIMASTE 1 risorse" in testo


@pytest.mark.parametrize("comando", ["ec2 describe-instances", "ec2 describe-nat-gateways"])
def test_macchine_e_nat_anche_nelle_altre_regioni(account, comando):
    account.risponde(comando, "risorsa-altrove", regione=ALTRA)
    codice, testo = account.pulizia()
    assert codice == 1
    assert f"in {ALTRA}" in testo and "risorsa-altrove" in testo


def test_un_controllo_fallito_non_e_un_account_pulito(account):
    account.fallisce("ec2 describe-volumes", "Could not connect to the endpoint")
    codice, testo = account.pulizia()
    assert codice == 2
    assert "Dischi EBS" in testo and "Non è rimasto nulla" not in testo


def test_risorse_rimaste_contano_anche_con_un_controllo_fallito(account):
    account.fallisce("ec2 describe-volumes", "errore")
    account.risponde("eks list-clusters", "kintsugi-prova")
    assert account.pulizia()[0] == 1


def test_regioni_vietate_dall_account_si_dicono_ma_non_fanno_fallire(account):
    for comando in ("ec2 describe-instances", "ec2 describe-nat-gateways"):
        account.fallisce(comando, DIVIETO, regione=ALTRA)
    codice, testo = account.pulizia()
    assert codice == 0
    assert "1 regioni vietate" in testo


def test_un_divieto_nella_nostra_regione_e_un_controllo_mancato(account):
    account.fallisce("ec2 describe-instances", DIVIETO)
    codice, testo = account.pulizia()
    assert codice == 2
    assert FINTO not in testo, "l'identificativo dell'account non si stampa"


@pytest.mark.parametrize("comando, regione", [("sts get-caller-identity", "nessuna"), ("ec2 describe-regions", QUI)])
def test_senza_accesso_o_senza_elenco_delle_regioni_si_ferma(account, comando, regione):
    account.fallisce(comando, "Your session has expired", regione=regione)
    codice, testo = account.pulizia()
    assert codice == 2
    assert "Non è rimasto nulla" not in testo


def test_solo_comandi_di_lettura(account):
    account.pulizia()
    chiamate = (account.cartella / "chiamate").read_text().splitlines()
    assert len(chiamate) == 16   # accesso, regioni, 12 nella nostra regione, 2 nell'altra
    assert all(re.match(r"\S+ (describe|list|get)-", c) for c in chiamate)


def test_le_immagini_contano_salvo_quando_si_tengono_tra_le_sessioni(account):
    account.risponde("ecr describe-repositories", "kintsugi/app", "kintsugi/jmeter")
    codice, testo = account.pulizia()
    assert codice == 1 and "kintsugi/app" in testo
    codice, testo = account.pulizia(TIENI_IMMAGINI="si")
    assert codice == 0 and "tenuto" in testo and "2, da togliere a fine fase" in testo


def test_tenere_le_immagini_non_nasconde_il_resto(account):
    account.risponde("ecr describe-repositories", "kintsugi/app")
    account.risponde("ec2 describe-volumes", "vol-1\t8\tavailable")
    codice, testo = account.pulizia(TIENI_IMMAGINI="si")
    assert codice == 1 and "vol-1" in testo
