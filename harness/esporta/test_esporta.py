"""Prove di `esporta.py` senza il cluster: un kubectl finto con lo stato che conta (database, code, eventi).

    pytest -q harness/esporta

La prova vera (un run su V3, ordini messi apposta nella coda dei falliti) è descritta nel diario: richiede kind.
"""

import csv
import json
from datetime import datetime, timezone

import pytest

import esporta

DA = datetime(2026, 11, 27, 9, 0, 0, tzinfo=timezone.utc)
A = datetime(2026, 11, 27, 9, 10, 0, tzinfo=timezone.utc)
ID = [f"00000000-0000-4000-8000-{k:012d}" for k in range(6)]


@pytest.fixture(autouse=True)
def senza_attese(monkeypatch):
    monkeypatch.setattr(esporta.time, "sleep", lambda s: None)


def leggi(percorso):
    with open(percorso, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class ClusterFinto:
    """Un cluster con V3 (o V1/V2 senza coda). Gli ordini 0-3 sono nel database, il 4 e il 5 nella coda dei falliti."""

    def __init__(self, con_coda=True, primario=None, prometheus_rotto=False, categorie_codice=0,
                 sequenza_in_coda=(), coda_non_elencata=False):
        self.con_coda = con_coda
        self.primario = primario
        self.prometheus_rotto = prometheus_rotto
        self.righe_db = [(ID[k], f"2026-11-27 09:01:0{k}.100000+00", f"2026-11-27 09:01:0{k}.150000+00") for k in range(4)]
        self.falliti = [json.dumps({"id": ID[4], "ts_ricezione": "2026-11-27T09:01:04+00:00"}),
                        json.dumps({"id": ID[5].upper(), "ts_ricezione": "2026-11-27T09:01:05+00:00"}), "non è json"]
        self.in_coda = 0
        self.sequenza_in_coda = list(sequenza_in_coda)  # gli ordini in `ordini` a ogni elenco delle code, poi l'ultimo resta
        self.coda_non_elencata = coda_non_elencata
        self.registro: list[str] = []
        self.categorie_codice = categorie_codice

    def indice(self, pezzo: str) -> int:
        return next(i for i, c in enumerate(self.registro) if pezzo in c)

    def categorie(self, cartella):
        self.registro.append("categorie.py")
        return self.categorie_codice, "5 ordini inviati; categorie in categorie.csv"

    def __call__(self, args, input=None):
        self.registro.append(" ".join(args))
        if args[:2] == ["get", "deployment/coda"]:
            return "deployment.apps/coda\n" if self.con_coda else ""
        if args[:2] == ["get", "pods"] and "cnpg.io/instanceRole=primary" in args:
            return f"pod/{self.primario}\n" if self.primario else ""
        if "psql" in args:
            sql = args[-1]
            if "from ordini" in sql and "count" in sql:
                return "n\n" + str(len(self.righe_db)) + "\n"
            if "from ordini" in sql:
                return "id,ts_ricezione,ts_scrittura\n" + "".join(",".join(r) + "\n" for r in self.righe_db)
            if "from duplicati" in sql:
                return "id\n" + ID[1] + "\n"
        if args[:3] == ["exec", "-i", "deploy/worker"]:
            modo = args[-1]
            letti = list(self.falliti)
            if modo == "sposta":
                self.falliti = []
                for corpo in letti:
                    try:
                        self.righe_db.append((json.loads(corpo)["id"].lower(), "2026-11-27 09:09:00+00", "2026-11-27 09:09:01+00"))
                    except ValueError:
                        pass
            return "righe di avvio\n" + json.dumps(letti) + "\n"
        if "list_queues" in args:
            if self.coda_non_elencata:
                return "Timeout: 60.0 seconds ...\nname\tmessages_ready\tmessages_unacknowledged\n"
            if len(self.sequenza_in_coda) > 1:
                self.in_coda = self.sequenza_in_coda.pop(0)
            elif self.sequenza_in_coda:
                self.in_coda = self.sequenza_in_coda[0]
            # metà degli ordini della coda in attesa e metà in lavorazione: il totale è quello che conta
            pronti = self.in_coda // 2
            return (f"Timeout: 60.0 seconds ...\nname\tmessages_ready\tmessages_unacknowledged\n"
                    f"ordini\t{pronti}\t{self.in_coda - pronti}\nordini.falliti\t{len(self.falliti)}\t0\n")
        if args[:3] == ["get", "events", "-o"]:
            return json.dumps({"items": [
                {"type": "Normal", "reason": "Killing", "message": "Stopping\ncontainer api", "count": 1,
                 "involvedObject": {"kind": "Pod", "name": "api-1"}, "lastTimestamp": "2026-11-27T09:05:00Z"},
                {"type": "Normal", "reason": "Created", "message": "Created container", "count": 2,
                 "involvedObject": {"kind": "Pod", "name": "api-2"}, "lastTimestamp": "2026-11-27T08:00:00Z"},
            ]})
        if args[:3] == ["get", "pods", "-o"]:
            return json.dumps({"items": [{"metadata": {"name": "api-2"}, "status": {"conditions": [
                {"type": "Ready", "status": "True", "lastTransitionTime": "2026-11-27T09:05:10Z"}]}}]})
        if args[:2] == ["get", "--raw"]:
            if self.prometheus_rotto:
                raise OSError("Prometheus non risponde")
            return json.dumps({"status": "success", "data": {"result": [
                {"metric": {"__name__": "rabbitmq_detailed_queue_messages_ready", "queue": "ordini", "job": "rabbitmq"},
                 "values": [[1795770000, "3"], [1795770005, "0"]]}]}})
        raise AssertionError(f"comando non previsto: {args}")


def esporta_tutto(cartella, cluster, **opzioni):
    # passo e attesa non hanno un predefinito: i valori sono quelli di config/parametri.yaml
    opzioni = {"passo_s": 5.0, "attesa_coda_s": 300.0, **opzioni}
    return esporta.Esporta(cluster, cartella, DA, A, categorie=cluster.categorie, **opzioni).esegui()


def test_i_file_di_data_readme_ci_sono_con_le_colonne_giuste(tmp_path):
    esito = esporta_tutto(tmp_path, ClusterFinto())
    assert esito["problemi"] == []
    assert [r["id"] for r in leggi(tmp_path / "db.csv")][:2] == [ID[0], ID[1]]
    assert set(leggi(tmp_path / "db.csv")[0]) == {"id", "ts_ricezione", "ts_scrittura"}
    assert [r["id"] for r in leggi(tmp_path / "duplicati.csv")] == [ID[1]]
    assert set(leggi(tmp_path / "events.csv")[0]) == set(esporta.COLONNE_EVENTI)
    assert set(leggi(tmp_path / "prometheus.csv")[0]) == set(esporta.COLONNE_PROMETHEUS)
    assert (tmp_path / "esportazione.json").is_file()


def test_falliti_e_db_si_esportano_prima_della_rielaborazione(tmp_path):
    cluster = ClusterFinto()
    esporta_tutto(tmp_path, cluster)
    # db.csv, i falliti letti, poi lo spostamento nella coda; categorie.py per ultimo
    assert cluster.indice("from ordini order by") < cluster.indice("python - leggi") < cluster.indice("python - sposta")
    assert cluster.indice("python - sposta") < cluster.indice("get events") < cluster.registro.index("categorie.py")
    # e quello che è stato esportato è lo stato di prima: i falliti non sono in db.csv
    assert {r["id"] for r in leggi(tmp_path / "db.csv")} == set(ID[:4])
    assert [r["id"] for r in leggi(tmp_path / "falliti.csv")] == [ID[4], ID[5]]  # in minuscolo, l'illeggibile no


def test_la_rielaborazione_si_conta_a_parte(tmp_path):
    cluster = ClusterFinto()
    esito = esporta_tutto(tmp_path, cluster)
    assert esito["rielaborati"] == {"spostati": 3, "salvati": 2, "ancora_in_coda": 0}
    assert esito["falliti"] == 2 and esito["falliti_illeggibili"] == 1
    assert json.loads((tmp_path / "esportazione.json").read_text())["rielaborati"]["salvati"] == 2


def test_senza_rielaborazione_i_falliti_restano_dove_sono(tmp_path):
    cluster = ClusterFinto()
    esporta_tutto(tmp_path, cluster, rielabora=False)
    assert not any("sposta" in c for c in cluster.registro)
    assert len(cluster.falliti) == 3


@pytest.mark.parametrize("versione", ["V1/V2 (nessuna coda)"])
def test_senza_la_coda_falliti_csv_ha_solo_l_intestazione(tmp_path, versione):
    cluster = ClusterFinto(con_coda=False)
    esito = esporta_tutto(tmp_path, cluster)
    assert esito["problemi"] == []
    assert (tmp_path / "falliti.csv").read_text() == "id,ts_ricezione\n"
    assert not any("deploy/worker" in c or "list_queues" in c for c in cluster.registro)
    assert esito["rielaborati"]["spostati"] == 0


def test_in_v4_si_legge_dal_primario_del_momento(tmp_path):
    cluster = ClusterFinto(con_coda=False, primario="db-2")
    esporta_tutto(tmp_path, cluster)
    assert any(c.startswith("exec pod/db-2 -c postgres -- env PGTZ=UTC psql") for c in cluster.registro)
    assert not any("deploy/db" in c for c in cluster.registro)


def test_il_database_si_legge_in_utc_e_non_da_toxiproxy():
    comando = esporta.Esporta(ClusterFinto(), None, DA, A, passo_s=5.0, attesa_coda_s=300.0).comando_psql()
    assert comando[:3] == ["exec", "deploy/db", "--"] and "PGTZ=UTC" in comando


def test_categorie_con_anomalie_fa_fallire_l_esportazione_ma_i_file_ci_sono(tmp_path):
    esito = esporta_tutto(tmp_path, ClusterFinto(categorie_codice=1))
    assert esito["problemi"] == ["categorie: categorie.py ha trovato delle anomalie: il run va esaminato"]
    assert (tmp_path / "db.csv").is_file() and (tmp_path / "prometheus.csv").is_file()


def test_prometheus_irraggiungibile_non_ferma_gli_altri_passi(tmp_path):
    esito = esporta_tutto(tmp_path, ClusterFinto(prometheus_rotto=True))
    assert [p.split(":")[0] for p in esito["problemi"]] == ["prometheus"]
    assert (tmp_path / "events.csv").is_file() and "categorie" in esito


def test_se_il_database_non_si_legge_la_rielaborazione_non_parte(tmp_path):
    class Rotto(ClusterFinto):
        def __call__(self, args, input=None):
            if "psql" in args:
                raise OSError("database irraggiungibile")
            return super().__call__(args, input)

    cluster = Rotto()
    esito = esporta_tutto(tmp_path, cluster)
    assert esito["problemi"][0].startswith("db:")
    assert not any("sposta" in c for c in cluster.registro)  # i falliti non devono diventare «completati»


def test_il_tempo_di_ogni_passo_e_scritto(tmp_path):
    esito = esporta_tutto(tmp_path, ClusterFinto())
    assert set(esito["secondi_per_passo"]) == {"coda", "db", "falliti", "rielaborazione", "eventi", "prometheus", "categorie"}
    assert esito["durata_s"] >= 0


def test_gli_eventi_nell_intervallo_con_il_pronto_dei_pod():
    cluster = ClusterFinto()
    righe = esporta.righe_eventi(json.loads(cluster(["get", "events", "-o", "json"])),
                                 json.loads(cluster(["get", "pods", "-o", "json"])), DA, A)
    assert [(r[0], r[2]) for r in righe] == [("2026-11-27T09:05:00.000+00:00", "Killing"),
                                              ("2026-11-27T09:05:10.000+00:00", "Ready")]  # Created delle 8:00 è fuori
    assert righe[0][4] == "Stopping container api" and righe[0][5] == "1"
    assert righe[0][6] == righe[0][0]  # accaduto una volta sola: ts_primo = ts


def test_le_serie_di_prometheus_diventano_una_riga_per_misura():
    risposta = {"status": "success", "data": {"result": [
        {"metric": {"__name__": "m", "queue": "ordini", "job": "rabbitmq"}, "values": [[1795770000, "3"], [1795770005, "0"]]}]}}
    assert esporta.righe_prometheus(risposta) == [
        ["2026-11-27T09:00:00.000+00:00", "m", "job=rabbitmq;queue=ordini", "3"],
        ["2026-11-27T09:00:05.000+00:00", "m", "job=rabbitmq;queue=ordini", "0"]]
    with pytest.raises(esporta.ErroreEsportazione, match="boom"):
        esporta.righe_prometheus({"status": "error", "error": "boom"})


def test_l_intestazione_di_psql_deve_essere_quella_attesa():
    with pytest.raises(esporta.ErroreEsportazione, match="inattesa"):
        esporta.csv_di_psql("altra,intestazione\n1,2\n", esporta.COLONNE_DB)
    assert esporta.csv_di_psql("id\nabc\n", ["id"]) == [["abc"]]


def test_l_intervallo_del_run_ha_i_margini(tmp_path):
    (tmp_path / "client.csv").write_text(
        "ts_invio,id,esito,tempo_risposta_s\n2026-11-27T09:00:10+00:00,a,201,0.1\n2026-11-27T09:05:10+00:00,b,201,0.1\n")
    da, a = esporta.intervallo_del_run(tmp_path)
    assert da == datetime(2026, 11, 27, 8, 55, 10, tzinfo=timezone.utc)
    assert a == datetime(2026, 11, 27, 9, 6, 10, tzinfo=timezone.utc)
    with pytest.raises(esporta.ErroreEsportazione, match="manca"):
        esporta.intervallo_del_run(tmp_path / "altra")


def test_i_messaggi_illeggibili_si_contano_a_parte():
    righe, illeggibili = esporta.messaggi_falliti(['{"id": "ABC", "ts_ricezione": "t"}', "x", '{"id": 1}'])
    assert righe == [["abc", "t"]] and illeggibili == 2


# --- la coda `ordini` deve essere vuota prima di leggere il database (revisione della #147) ---

def test_in_v3_si_aspetta_la_coda_vuota_prima_di_leggere_il_database(tmp_path):
    cluster = ClusterFinto(sequenza_in_coda=[7, 3, 0])
    esito = esporta_tutto(tmp_path, cluster)
    assert esito["problemi"] == []
    assert esito["coda_ordini"]["in_coda_all_inizio"] == 7 and esito["coda_ordini"]["in_coda_alla_fine"] == 0
    elenchi = [i for i, c in enumerate(cluster.registro) if "list_queues" in c]
    assert len(elenchi) >= 3  # 7, 3, 0: l'attesa
    assert elenchi[2] < cluster.indice("from ordini order by")  # db.csv dopo la coda vuota
    assert json.loads((tmp_path / "esportazione.json").read_text())["coda_ordini"]["in_coda_alla_fine"] == 0


def test_la_coda_gia_vuota_non_costa_attese(tmp_path):
    cluster = ClusterFinto()
    esito = esporta_tutto(tmp_path, cluster)
    assert esito["coda_ordini"]["in_coda_all_inizio"] == 0 and esito["coda_ordini"]["in_coda_alla_fine"] == 0
    assert esito["secondi_per_passo"]["coda"] < 1


def test_se_la_coda_non_si_svuota_e_un_problema_ma_i_file_ci_sono(tmp_path):
    cluster = ClusterFinto(sequenza_in_coda=[40])
    esito = esporta_tutto(tmp_path, cluster, attesa_coda_s=0.05)
    assert esito["coda_ordini"]["in_coda_alla_fine"] == 40
    assert [p.split(":")[0] for p in esito["problemi"]] == ["coda"]
    assert "ancora nella coda" in esito["problemi"][0]
    assert (tmp_path / "db.csv").is_file() and (tmp_path / "falliti.csv").is_file() and "categorie" in esito
    # con ordini del run ancora in coda i falliti non si rielaborano: i salvati conterebbero anche quelli
    assert not any("sposta" in c for c in cluster.registro)
    assert "rielaborati" not in esito


def test_se_la_coda_si_riempie_dopo_il_controllo_la_rielaborazione_non_parte(tmp_path):
    cluster = ClusterFinto(sequenza_in_coda=[0, 5])  # vuota per il passo «coda», con 5 ordini al controllo successivo
    esito = esporta_tutto(tmp_path, cluster)
    assert [p.split(":")[0] for p in esito["problemi"]] == ["rielaborazione"]
    assert "non si rielabora" in esito["problemi"][0]
    assert not any("sposta" in c for c in cluster.registro)


def test_senza_la_coda_non_si_aspetta_niente(tmp_path):
    cluster = ClusterFinto(con_coda=False)
    esito = esporta_tutto(tmp_path, cluster)
    assert "coda_ordini" not in esito
    assert not any("list_queues" in c for c in cluster.registro)


def test_una_coda_che_non_compare_nell_elenco_non_e_una_coda_vuota(tmp_path):
    cluster = ClusterFinto(coda_non_elencata=True)
    esito = esporta_tutto(tmp_path, cluster)
    assert esito["problemi"][0].startswith("coda:") and "non ha elencato" in esito["problemi"][0]
    assert (tmp_path / "db.csv").is_file()  # il resto si esporta lo stesso


def test_l_elenco_delle_code_distingue_in_attesa_e_in_lavorazione():
    uscita = "Timeout: 60.0 seconds ...\nListing queues for vhost / ...\nname\tmessages_ready\tmessages_unacknowledged\nordini\t5\t3\nordini.falliti\t0\t0\n"
    assert esporta.elenco_code(uscita) == {"ordini": (5, 3), "ordini.falliti": (0, 0)}
    assert esporta.elenco_code("") == {} and esporta.elenco_code("name\tmessages_ready\n") == {}


# --- seconda revisione della #147 ---

def stato_dei_file(cartella):
    return {nome: (cartella / nome).read_text(encoding="utf-8") for nome in ("db.csv", "falliti.csv", "duplicati.csv")}


def test_esportare_due_volte_lo_stesso_run_non_riscrive_db_e_falliti(tmp_path):
    cluster = ClusterFinto()
    prima = esporta_tutto(tmp_path, cluster)
    file_della_prima_volta = stato_dei_file(tmp_path)
    assert prima["rielaborati"] == {"spostati": 3, "salvati": 2, "ancora_in_coda": 0}
    assert len(leggi(tmp_path / "db.csv")) == 4 and len(leggi(tmp_path / "falliti.csv")) == 2

    registro_prima = len(cluster.registro)
    seconda = esporta_tutto(tmp_path, cluster)
    nuovi = cluster.registro[registro_prima:]
    # i file della prima volta, e il suo risultato: la rielaborazione non è sparita
    assert stato_dei_file(tmp_path) == file_della_prima_volta
    assert seconda["rielaborati"] == prima["rielaborati"] and seconda["db"] == 4 and seconda["falliti"] == 2
    assert seconda["problemi"] == [] and seconda["esportazioni"] == 2
    assert json.loads((tmp_path / "esportazione.json").read_text())["rielaborati"]["salvati"] == 2
    # e non si è toccato né il database né la coda: solo eventi, Prometheus e categorie.py
    assert not any("psql" in c or "deploy/worker" in c or "list_queues" in c for c in nuovi)
    assert any("get events" in c for c in nuovi) and "categorie.py" in nuovi


def test_riesportare_per_un_passo_non_riuscito_lo_rifa_senza_toccare_i_falliti(tmp_path):
    esito = esporta_tutto(tmp_path, ClusterFinto(prometheus_rotto=True))
    assert [p.split(":")[0] for p in esito["problemi"]] == ["prometheus"]
    esito = esporta_tutto(tmp_path, ClusterFinto())  # Prometheus risponde
    assert esito["problemi"] == [] and (tmp_path / "prometheus.csv").is_file()
    assert esito["rielaborati"]["salvati"] == 2 and len(leggi(tmp_path / "falliti.csv")) == 2


def test_la_riesportazione_tiene_i_problemi_dei_passi_che_non_ripete(tmp_path):
    esporta_tutto(tmp_path, ClusterFinto())
    scritto = json.loads((tmp_path / "esportazione.json").read_text())
    scritto["problemi"] = ["rielaborazione: OSError: la coda non risponde"]
    (tmp_path / "esportazione.json").write_text(json.dumps(scritto))
    esito = esporta_tutto(tmp_path, ClusterFinto())
    assert esito["problemi"] == ["rielaborazione: OSError: la coda non risponde"]


def test_se_la_prima_esportazione_si_e_fermata_durante_la_rielaborazione_la_seconda_non_riscrive(tmp_path):
    esporta_tutto(tmp_path, ClusterFinto())
    scritto = json.loads((tmp_path / "esportazione.json").read_text())
    scritto.pop("rielaborati")  # il processo è morto dopo aver spostato i falliti e prima di contarli
    scritto["problemi"] = []
    (tmp_path / "esportazione.json").write_text(json.dumps(scritto))
    esito = esporta_tutto(tmp_path, ClusterFinto())
    assert len(leggi(tmp_path / "falliti.csv")) == 2
    assert [p.split(":")[0] for p in esito["problemi"]] == ["rielaborazione"]
    assert "non si sa quanti falliti" in esito["problemi"][0]


def test_se_la_prima_volta_db_non_si_e_letto_la_seconda_rifa_tutto(tmp_path):
    class Rotto(ClusterFinto):
        def __call__(self, args, input=None):
            if "psql" in args:
                raise OSError("database irraggiungibile")
            return super().__call__(args, input)

    prima = esporta_tutto(tmp_path, Rotto())
    assert prima["problemi"][0].startswith("db:") and not (tmp_path / "db.csv").exists()
    cluster = ClusterFinto()
    seconda = esporta_tutto(tmp_path, cluster)  # la rielaborazione non era mai partita: niente da proteggere
    assert seconda["problemi"] == [] and len(leggi(tmp_path / "db.csv")) == 4
    assert seconda["rielaborati"]["salvati"] == 2 and seconda["esportazioni"] == 2


def test_un_esportazione_json_che_non_si_legge_ferma_tutto_senza_riscrivere_niente(tmp_path):
    esporta_tutto(tmp_path, ClusterFinto())
    (tmp_path / "esportazione.json").write_text('{"db": 4, "rielab')  # scritto a metà
    file_della_prima_volta = stato_dei_file(tmp_path)
    cluster = ClusterFinto()
    with pytest.raises(esporta.ErroreEsportazione, match="non si sa se i falliti sono già stati rielaborati"):
        esporta_tutto(tmp_path, cluster)
    assert stato_dei_file(tmp_path) == file_della_prima_volta and cluster.registro == []


def test_esportazione_json_si_scrive_in_un_colpo_solo(tmp_path):
    esporta_tutto(tmp_path, ClusterFinto())
    assert not (tmp_path / "esportazione.json.tmp").exists()
    assert json.loads((tmp_path / "esportazione.json").read_text())["esportazioni"] == 1


def test_un_errore_imprevisto_in_un_passo_finisce_nei_problemi_e_gli_altri_vanno_avanti(tmp_path):
    class Storto(ClusterFinto):
        def __call__(self, args, input=None):
            if args[:3] == ["get", "events", "-o"]:
                return json.dumps({"items": None})  # un TypeError, che il vecchio elenco di errori non prendeva
            return super().__call__(args, input)

    esito = esporta_tutto(tmp_path, Storto())
    assert [p.split(":")[0] for p in esito["problemi"]] == ["eventi"]
    assert "TypeError" in esito["problemi"][0]  # il tipo dell'errore, non solo il testo
    assert (tmp_path / "esportazione.json").is_file() and (tmp_path / "prometheus.csv").is_file() and "categorie" in esito


def test_un_comando_appeso_ferma_solo_il_suo_passo(tmp_path):
    class Appeso(ClusterFinto):
        def __call__(self, args, input=None):
            if args[:2] == ["get", "--raw"]:
                raise esporta.subprocess.TimeoutExpired(["kubectl", *args], 120)
            return super().__call__(args, input)

    esito = esporta_tutto(tmp_path, Appeso())
    assert [p.split(":")[0] for p in esito["problemi"]] == ["prometheus"]
    assert "TimeoutExpired" in esito["problemi"][0] and "120" in esito["problemi"][0]
    assert (tmp_path / "events.csv").is_file() and "categorie" in esito


def test_ogni_kubectl_ha_un_tempo_massimo(monkeypatch):
    chiamate = []

    def finto_run(comando, **opzioni):
        chiamate.append((comando, opzioni))
        return esporta.subprocess.CompletedProcess(comando, 0, stdout="ok", stderr="")

    monkeypatch.setattr(esporta.subprocess, "run", finto_run)
    assert esporta.crea_kubectl("kind-prova", 7)(["get", "pods"], input="x") == "ok"
    comando, opzioni = chiamate[0]
    assert comando == ["kubectl", "--context", "kind-prova", "get", "pods"]
    assert opzioni["timeout"] == 7 and opzioni["input"] == "x" and opzioni["check"] is True


def test_senza_pyyaml_i_numeri_non_si_inventano(monkeypatch):
    monkeypatch.setitem(esporta.sys.modules, "yaml", None)  # come nella CI dei test
    with pytest.raises(SystemExit, match="serve PyYAML per leggere run.attesa_coda_vuota_s.*--attesa-coda-s"):
        esporta.parametro("run", "attesa_coda_vuota_s", None, "--attesa-coda-s")
    assert esporta.parametro("run", "attesa_coda_vuota_s", 12, "--attesa-coda-s") == 12.0  # passato a mano: nessun file


def test_una_chiave_che_manca_in_parametri_yaml_e_un_errore(monkeypatch, tmp_path):
    pytest.importorskip("yaml")
    file = tmp_path / "parametri.yaml"
    file.write_text("run:\n  attesa_coda_vuota_s: 42\n")
    monkeypatch.setattr(esporta, "PARAMETRI", file)
    assert esporta.parametro("run", "attesa_coda_vuota_s", None, "--attesa-coda-s") == 42.0
    with pytest.raises(SystemExit, match="manca run.tempo_massimo_kubectl_s"):
        esporta.parametro("run", "tempo_massimo_kubectl_s", None, "--tempo-massimo-kubectl-s")


def test_un_evento_ripetuto_si_tiene_se_cominciato_nel_run_anche_se_finisce_dopo():
    eventi = {"items": [
        # sonda fallita 5 volte, dalle 9:05:02 alle 9:12:00 (il run finisce alle 9:10): comincia nel run
        {"type": "Warning", "reason": "Unhealthy", "message": "Readiness probe failed", "count": 5,
         "involvedObject": {"kind": "Pod", "name": "api-1"},
         "firstTimestamp": "2026-11-27T09:05:02Z", "lastTimestamp": "2026-11-27T09:12:00Z"},
        # cominciato prima del run e finito dentro: si tiene anch'esso
        {"type": "Warning", "reason": "BackOff", "message": "Back-off", "count": 9,
         "involvedObject": {"kind": "Pod", "name": "api-2"},
         "firstTimestamp": "2026-11-27T08:50:00Z", "lastTimestamp": "2026-11-27T09:02:00Z"},
        # tutto prima del run, tutto dopo il run: fuori
        {"type": "Normal", "reason": "Pulled", "message": "x", "count": 2, "involvedObject": {"kind": "Pod", "name": "a"},
         "firstTimestamp": "2026-11-27T07:00:00Z", "lastTimestamp": "2026-11-27T08:00:00Z"},
        {"type": "Normal", "reason": "Pulled", "message": "y", "count": 2, "involvedObject": {"kind": "Pod", "name": "b"},
         "firstTimestamp": "2026-11-27T09:20:00Z", "lastTimestamp": "2026-11-27T09:30:00Z"},
    ]}
    righe = esporta.righe_eventi(eventi, {"items": []}, DA, A)
    assert [(r[2], r[0], r[6]) for r in righe] == [
        ("BackOff", "2026-11-27T09:02:00.000+00:00", "2026-11-27T08:50:00.000+00:00"),
        ("Unhealthy", "2026-11-27T09:12:00.000+00:00", "2026-11-27T09:05:02.000+00:00")]
    assert esporta.COLONNE_EVENTI[-1] == "ts_primo" and len(righe[0]) == len(esporta.COLONNE_EVENTI)
