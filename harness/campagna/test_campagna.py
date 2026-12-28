"""Prove di `campagna.py`: piano, seme, ripresa, run non validi in coda, con un esecutore finto.

    pytest -q harness/campagna

Nessun cluster, nessun `make` e nessun run.py: `Finto` dà a ogni run l'esito che la prova vuole e fa avanzare un
orologio. I parametri sono scritti qui (in CI non c'è PyYAML); una prova legge il vero parametri.yaml, se PyYAML c'è.
"""

import json
import sys
from pathlib import Path

import pytest

import campagna

MATRICE = [
    {"gruppo": "Senza guasti, W1", "ripetizioni": 2, "configurazioni": ["W1 V1", "W1 V2"]},
    {"gruppo": "Con guasti", "ripetizioni": 3, "configurazioni": ["F1 V2", "F4 V3"]},
]
RUN = {"riscaldamento_min": 1, "riferimento_min": 1, "guasto_al_minuto": 2, "osservazione_dopo_ripristino_min": 2,
       "ripristino_secondi_consecutivi": 5, "tetto_min": 10, "tetto_min_f6_e_w2": 15, "senza_guasti_min": 5}


def parametri(matrice=MATRICE, ore=3, tentativi=3):
    return {"matrice": matrice, "run": RUN,
            "campagna": {"blocco_ore": ore, "run_di_controllo": "W1 V2", "tentativi_massimi": tentativi},
            "tempi": {"soglia_secondo_disponibile_percentuale": 99, "timeout_client_s": 2},
            "carichi": {"w1_ritmo_ordini_s": 27, "w3_ritmo_v1_ordini_s": 135, "w3_ritmo_v2_ordini_s": 420,
                        "w3_ritmo_v3_ordini_s": 82},
            "capacita": {"mu1_ordini_s": 17.7},
            "versioni": {"copie_api": 3, "worker_v3": 3, "worker_v5_min": 1, "worker_v5_max": 10}}


VALIDO = ("completato", True)


class Finto(campagna.Esecutore):
    """Ogni run dura 6 minuti. `esiti` dà, per configurazione (o per `n`, un run solo), gli esiti dei tentativi uno dopo
    l'altro; finiti quelli, il run vale."""

    def __init__(self, esiti=None, controllo=VALIDO, durata_s=360, make_rotto=False):
        self.t = 1_796_000_000.0
        self.esiti = {k: list(v) for k, v in (esiti or {}).items()}
        self.controllo, self.durata_s, self.make_rotto = controllo, durata_s, make_rotto
        self.lanciati: list[tuple[int, str, int]] = []  # (n, configurazione, ripetizione)
        self.accese: list[str] = []
        self.risultati_aggiornati = 0

    def orologio(self):
        return self.t

    def accendi(self, versione):
        if self.make_rotto:
            raise campagna.ErroreCampagna(f"make {versione.lower()} è uscito con codice 2")
        self.accese.append(versione)
        self.t += 120

    def esegui(self, r):
        self.lanciati.append((r.n, r.configurazione, r.ripetizione))
        self.t += self.durata_s
        if r.controllo:
            stato, criteri = self.controllo
        else:
            coda = self.esiti.get(r.n) if r.n in self.esiti else self.esiti.get(r.configurazione)
            stato, criteri = coda.pop(0) if coda else VALIDO
        codice = {"completato": 0, "completato con problemi": 1, "reset fallito": 2, "guasto fallito": 3,
                  "CPU alta a riposo": 4, "risparmio energetico non spento": 6,
                  "Grafana non spenta": 7}.get(stato, 1)
        meta = {"stato": stato, "motivo": None if stato == "completato" else "un motivo",
                "criteri_di_validita": None if criteri is None else {"valido": criteri}}
        return campagna.esito_da_meta(f"run-{len(self.lanciati)}", codice, meta)

    def aggiorna_risultati(self):
        self.risultati_aggiornati += 1


def nuova(tmp_path, p=None, esecutore=None, seme=7):
    c = campagna.Campagna(tmp_path / "campagna.json", p or parametri(), esecutore or Finto())
    c.crea(seme)
    return c


# --- il piano --------------------------------------------------------------------------------------------------------

def test_il_piano_ha_ripetizioni_per_configurazioni_run_come_run_totali():
    piano = campagna.costruisci_piano(MATRICE)
    assert len(piano) == campagna.run_totali(MATRICE) == 2 * 2 + 3 * 2
    assert [r.n for r in piano] == list(range(1, 11))
    assert [(r.configurazione, r.ripetizione) for r in piano[:3]] == [("W1 V1", 1), ("W1 V1", 2), ("W1 V2", 1)]


def test_le_configurazioni_si_leggono_come_guasto_o_carico_piu_versione_e_variante():
    assert campagna.leggi_configurazione("F1 V2") == ("V2", "W1", "F1", None)  # i guasti stanno sotto W1
    assert campagna.leggi_configurazione("W3 V1") == ("V1", "W3", None, None)
    assert campagna.leggi_configurazione("W2 V3 1 worker") == ("V3", "W2", None, "1 worker")
    assert campagna.leggi_configurazione("F7 V2 sonde standard") == ("V2", "W1", "F7", "sonde standard")
    with pytest.raises(campagna.ErroreCampagna):
        campagna.leggi_configurazione("V2")
    with pytest.raises(campagna.ErroreCampagna):
        campagna.leggi_configurazione("X1 V2")


def test_il_piano_della_vera_matrice_ha_run_totali_run():
    yaml = pytest.importorskip("yaml")  # in CI non c'è: la prova gira dove c'è PyYAML
    dati = yaml.safe_load((Path(campagna.PARAMETRI)).read_text(encoding="utf-8"))
    piano = campagna.costruisci_piano(dati["matrice"])
    assert len(piano) == campagna.run_totali(dati["matrice"]) == 220
    assert len({(r.configurazione, r.ripetizione) for r in piano}) == 220
    assert [r.configurazione for r in piano if campagna.perche_non_si_lancia(r, dati)] == []  # dalla #161 si lanciano tutti


def test_con_lo_stesso_seme_lo_stesso_ordine_con_un_altro_seme_no():
    piano = campagna.costruisci_piano(MATRICE)
    assert campagna.mescola(piano, 42) == campagna.mescola(piano, 42)
    assert campagna.mescola(piano, 42) != campagna.mescola(piano, 43)
    assert sorted(campagna.mescola(piano, 42)) == list(range(1, 11))  # tutti, una volta sola


def test_il_seme_e_l_ordine_sono_salvati_nel_file_della_campagna(tmp_path):
    c = nuova(tmp_path, seme=12345)
    salvato = json.loads((tmp_path / "campagna.json").read_text(encoding="utf-8"))
    assert salvato["seme"] == 12345 and salvato["run_totali"] == 10
    assert salvato["coda"] == campagna.mescola(campagna.costruisci_piano(MATRICE), 12345)
    with pytest.raises(campagna.ErroreCampagna, match="una volta sola"):
        c.crea(99)


def test_una_campagna_con_un_altra_matrice_non_si_riapre(tmp_path):
    nuova(tmp_path)
    altra = parametri(matrice=MATRICE[:1])
    with pytest.raises(campagna.ErroreCampagna, match="non è più quella"):
        campagna.Campagna(tmp_path / "campagna.json", altra, Finto()).apri()


def test_ritmo_e_argomenti_di_run_py_vengono_dai_parametri():
    p = parametri()
    w3 = campagna.RunDelPiano(1, "g", "W3 V2", 4, "V2", "W3", None, None)
    assert campagna.argomenti_di_run(w3, p, "locale") == ["--versione", "V2", "--carico", "W3", "--ripetizione", "4",
                                                          "--ambiente", "locale", "--ritmo", "420"]
    f1 = campagna.RunDelPiano(2, "g", "F1 V2", 1, "V2", "W1", "F1", None)
    assert campagna.argomenti_di_run(f1, p, "locale")[-4:] == ["--guasto", "F1", "--ritmo", "27"]
    w2 = campagna.RunDelPiano(3, "g", "W2 V3 3 worker", 1, "V3", "W2", None, "3 worker")
    assert campagna.argomenti_di_run(w2, p, "locale")[-2:] == ["--mu1", "17.7"]
    assert "--worker" not in campagna.argomenti_di_run(w2, p, "locale")  # 3 worker: V3 com'è


def test_v3_con_1_e_10_worker_passa_worker_a_run_py_e_lo_mette_nel_nome_della_cartella():
    p = parametri()
    for worker in (1, 10):
        testo = f"W2 V3 {worker} worker"
        r = campagna.RunDelPiano(1, "g", testo, 2, *campagna.leggi_configurazione(testo))
        assert campagna.argomenti_di_run(r, p, "locale") == ["--versione", "V3", "--carico", "W2", "--ripetizione", "2",
                                                             "--ambiente", "locale", "--worker", str(worker), "--mu1", "17.7"]
        assert campagna.piano_di_run(r, p).id == f"V3-{worker}w-nessuno-W2-r2"
    tre = campagna.RunDelPiano(1, "g", "W2 V3 3 worker", 2, *campagna.leggi_configurazione("W2 V3 3 worker"))
    assert campagna.piano_di_run(tre, p).id == "V3-nessuno-W2-r2"


def test_il_numero_di_worker_si_legge_dalla_variante():
    assert campagna.worker_della_variante("1 worker") == 1 and campagna.worker_della_variante("10 worker") == 10
    for variante in (None, "3 worker", "sonde veloci", "sonde standard", "tanti worker", "1 worker fissi"):
        assert campagna.worker_della_variante(variante) is None


def test_la_versione_passa_a_run_py_in_maiuscolo_come_nel_nome_della_cartella():
    # run.py mette in maiuscolo --versione (V4A) e la cartella del run finisce con piano.id: con «V4a» la campagna
    # non troverebbe la cartella del run appena fatto.
    r = campagna.RunDelPiano(1, "g", "F4 V4a", 1, *campagna.leggi_configurazione("F4 V4a"))
    assert campagna.piano_di_run(r, parametri()).id == "V4a-F4-W1-r1"


def test_quello_che_run_py_non_fa_ancora_si_dice_con_il_motivo():
    p = parametri()
    def motivo(testo):
        return campagna.perche_non_si_lancia(campagna.RunDelPiano(1, "g", testo, 1, *campagna.leggi_configurazione(testo)), p)
    assert motivo("F1 V2") is None and motivo("W2 V3 3 worker") is None and motivo("F7 V2 sonde veloci") is None
    assert motivo("F4 V4a") is None and motivo("F4 V4s") is None and motivo("W1 V4a") is None  # #129
    assert motivo("W2 V5") is None  # #130
    assert motivo("W2 V3 1 worker") is None and motivo("W2 V3 10 worker") is None  # #130
    assert "da 1 a 10" in motivo("W2 V3 11 worker")
    assert "solo per V3" in motivo("W2 V5 10 worker")
    assert motivo("F7 V2 sonde standard") is None  # #161
    assert "solo con il guasto F7" in motivo("F1 V2 sonde standard")
    assert "non la fa ancora" in motivo("F7 V2 sonde lente")


# --- i blocchi ---------------------------------------------------------------------------------------------------------

def test_un_blocco_fa_il_controllo_e_poi_i_run_nell_ordine_della_coda(tmp_path):
    amb = Finto()
    c = nuova(tmp_path, esecutore=amb)
    ordine = list(c.stato["coda"])
    motivo = c.blocco()
    assert motivo == "campagna finita: la coda è vuota"
    assert amb.lanciati[0] == (0, "W1 V2", 0)  # il run di controllo, ripetizione 0
    assert [n for n, _, _ in amb.lanciati[1:]] == ordine
    assert c.stato["coda"] == [] and sorted(c.fatti()) == list(range(1, 11))
    assert amb.accese[0] == "V2" and amb.risultati_aggiornati == 1
    # la versione si ricrea solo quando cambia da un run al successivo
    versioni = ["V2"] + [c.piano[n].versione for n in ordine]
    assert len(amb.accese) == 1 + sum(1 for a, b in zip(versioni, versioni[1:]) if a != b)


def test_dopo_le_ore_del_blocco_non_parte_un_run_nuovo_e_il_blocco_dopo_riprende(tmp_path):
    amb = Finto()  # 2 minuti per make, 6 per run: in 0,5 ore stanno il controllo e qualche run
    c = nuova(tmp_path, p=parametri(ore=0.5), esecutore=amb)
    motivo = c.blocco()
    fatti_primo = c.fatti()
    assert motivo.startswith("blocco finito: passate 0.5 ore") and 0 < len(fatti_primo) < 10
    # ripresa: un altro lancio, dal file salvato, comincia dal primo run della coda
    amb2 = Finto()
    ripresa = campagna.Campagna(tmp_path / "campagna.json", parametri(ore=10), amb2)
    ripresa.apri()
    primo_in_coda = ripresa.stato["coda"][0]
    assert ripresa.blocco() == "campagna finita: la coda è vuota"
    assert amb2.lanciati[0][0] == 0 and amb2.lanciati[1][0] == primo_in_coda  # di nuovo il controllo, poi la coda
    assert sorted(ripresa.fatti()) == list(range(1, 11)) and len(ripresa.stato["blocchi"]) == 2


def test_un_run_non_valido_torna_in_fondo_alla_coda_e_si_ripete(tmp_path):
    amb = Finto(esiti={"F1 V2": [("completato con problemi", False)]})  # il primo tentativo di un F1 V2 non vale (CPU)
    c = nuova(tmp_path, esecutore=amb)
    primo_f1 = next(n for n in c.stato["coda"] if c.piano[n].configurazione == "F1 V2")
    assert c.blocco() == "campagna finita: la coda è vuota"
    tentativi = [e for e in c.stato["eseguiti"] if e["n"] == primo_f1]
    assert [e["valido"] for e in tentativi] == [False, True]
    assert [n for n, _, _ in amb.lanciati][-1] == primo_f1  # rifatto per ultimo: era in fondo alla coda
    assert sorted(c.fatti()) == list(range(1, 11))


def test_reset_fallito_e_guasto_fallito_si_ripetono_come_i_non_validi():
    for stato in ("reset fallito", "guasto fallito"):
        assert campagna.da_ripetere(campagna.esito_da_meta("r", 2, {"stato": stato}))
    assert campagna.da_ripetere(campagna.esito_da_meta("r", 1, {"stato": "completato con problemi",
                                                                 "criteri_di_validita": {"valido": False}}))
    assert not campagna.da_ripetere(campagna.esito_da_meta("r", 0, {"stato": "completato", "criteri_di_validita": {"valido": True}}))


def test_al_terzo_tentativo_non_valido_dello_stesso_run_la_campagna_si_ferma(tmp_path):
    n = next(r.n for r in campagna.costruisci_piano(MATRICE) if r.configurazione == "F4 V3")
    amb = Finto(esiti={n: [("reset fallito", None)] * 3})
    c = nuova(tmp_path, esecutore=amb)
    motivo = c.blocco()
    assert motivo.startswith("fermata: il run n.") and "da 3 tentativi" in motivo and "qualcosa non va" in motivo
    bloccato = c.stato["coda"][0]
    assert c.piano[bloccato].configurazione == "F4 V3" and c.tentativi(bloccato) == 3


@pytest.mark.parametrize("stato,criteri,parola", [
    ("CPU alta a riposo", None, "CPU alta a riposo"),       # codice 4: si chiudono le applicazioni e si rilancia
    ("errore", None, "errore"),                             # run.py si è interrotto
    ("risparmio energetico non spento", None, "codice 6"),  # si spegne, si attacca il caricatore e si rilancia (#159)
    ("sonde non verificate", None, "sonde non verificate"),  # codice 5: sul cluster c'è un altro deploy (#161)
    ("Grafana non spenta", None, "codice 7"),               # si toglie con make grafana-togli e si rilancia (#115)
    ("completato con problemi", True, "completato con problemi"),  # esportazione con anomalie, criteri rispettati
    ("completato", None, "completato"),                     # validita.py non ha scritto i criteri
])
def test_un_run_da_esaminare_ferma_la_campagna_e_resta_il_primo_della_coda(tmp_path, stato, criteri, parola):
    c = nuova(tmp_path, esecutore=Finto(esiti={cfg: [(stato, criteri)] for cfg in ("W1 V1", "W1 V2", "F1 V2", "F4 V3")}))
    primo = c.stato["coda"][0]
    motivo = c.blocco()
    assert motivo.startswith("fermata: il run run-2 va esaminato") and parola in motivo
    assert c.stato["coda"][0] == primo and c.fatti() == []


def test_un_run_di_controllo_non_valido_ferma_il_blocco_prima_della_matrice(tmp_path):
    amb = Finto(controllo=("completato con problemi", False))
    c = nuova(tmp_path, esecutore=amb)
    coda = list(c.stato["coda"])
    motivo = c.blocco()
    assert motivo.startswith("fermata: il run di controllo") and len(amb.lanciati) == 1
    assert c.stato["coda"] == coda
    assert c.stato["eseguiti"][0]["n"] == 0 and not c.stato["eseguiti"][0]["valido"]


def test_un_blocco_si_ferma_prima_di_un_run_che_run_py_non_sa_ancora_fare(tmp_path):
    matrice = [{"gruppo": "F7, sonde lente", "ripetizioni": 2, "configurazioni": ["F7 V2 sonde lente"]}]
    amb = Finto()
    c = nuova(tmp_path, p=parametri(matrice=matrice), esecutore=amb)
    motivo = c.blocco()
    assert "non si può ancora lanciare" in motivo and "sonde lente" in motivo
    assert amb.lanciati == [(0, "W1 V2", 0)]  # solo il controllo


def test_i_run_di_v3_con_1_3_e_10_worker_si_fanno_senza_rifare_make(tmp_path):
    matrice = [{"gruppo": "W2", "ripetizioni": 2,
                "configurazioni": ["W2 V3 3 worker", "W2 V3 1 worker", "W2 V3 10 worker"]}]
    amb = Finto()
    c = nuova(tmp_path, p=parametri(matrice=matrice), esecutore=amb)
    assert c.blocco() == "campagna finita: la coda è vuota"
    assert len(amb.lanciati) == 7  # il controllo e i 6 run
    assert amb.accese == ["V2", "V3"]  # i worker li porta al numero giusto il reset di ogni run


def test_se_make_non_riesce_il_blocco_si_ferma_e_lo_scrive(tmp_path):
    c = nuova(tmp_path, esecutore=Finto(make_rotto=True))
    motivo = c.blocco()
    assert "make v2" in motivo
    salvato = json.loads((tmp_path / "campagna.json").read_text(encoding="utf-8"))
    assert salvato["blocchi"][0]["motivo"] == motivo and salvato["blocchi"][0]["fine"]


def test_il_file_della_campagna_si_riscrive_dopo_ogni_run(tmp_path):
    class Contatore(Finto):
        def esegui(self, r):
            if r.n:  # quando parte un run della matrice, il file ha già il run prima
                salvato = json.loads((tmp_path / "campagna.json").read_text(encoding="utf-8"))
                self.visti.append(len(salvato["eseguiti"]))
            return super().esegui(r)
    amb = Contatore()
    amb.visti = []
    nuova(tmp_path, esecutore=amb).blocco()
    assert amb.visti == list(range(1, 11))  # 1 = il controllo, poi uno in più a ogni run


def test_a_coda_vuota_un_blocco_non_fa_nulla(tmp_path):
    amb = Finto()
    c = nuova(tmp_path, esecutore=amb)
    c.blocco()
    lanciati = len(amb.lanciati)
    assert c.blocco() == "campagna finita: la coda è vuota" and len(amb.lanciati) == lanciati


# --- revisione di Gianmarco (#156) ------------------------------------------------------------------------------------

def test_le_fermate_da_esaminare_non_contano_come_tentativi(tmp_path):
    # due volte «CPU alta a riposo» (si chiudono le applicazioni e si rilancia), poi un tentativo vero non valido
    n = next(r.n for r in campagna.costruisci_piano(MATRICE) if r.configurazione == "F4 V3")
    amb = Finto(esiti={n: [("CPU alta a riposo", None), ("CPU alta a riposo", None), ("completato con problemi", False)]})
    c = nuova(tmp_path, esecutore=amb)
    c.stato["coda"].remove(n)
    c.stato["coda"].insert(0, n)
    for _ in range(3):
        motivo = c.blocco()
    assert "da 3 tentativi" not in motivo and c.tentativi(n) == 1
    assert n in c.fatti()  # rimesso in fondo alla coda dopo il tentativo vero, poi rifatto e valido


def test_si_lancia_solo_dallo_stesso_commit_senza_modifiche(tmp_path):
    c = campagna.Campagna(tmp_path / "campagna.json", parametri(), Finto())
    with pytest.raises(campagna.ErroreCampagna, match="modifiche"):
        c.controlla_codice({"hash": "aaa", "modificato": True})
    c.controlla_codice({"hash": "aaa", "modificato": False})  # campagna nuova: va bene qualsiasi commit
    c.crea(7, {"hash": "aaa", "modificato": False})
    riaperta = campagna.Campagna(tmp_path / "campagna.json", parametri(), Finto())
    riaperta.apri()
    riaperta.controlla_codice({"hash": "aaa", "modificato": False})
    with pytest.raises(campagna.ErroreCampagna, match="git switch --detach aaa"):
        riaperta.controlla_codice({"hash": "bbb", "modificato": False})
    with pytest.raises(campagna.ErroreCampagna, match="modifiche"):
        riaperta.controlla_codice({"hash": "aaa", "modificato": None})  # git non risponde: non si sa


# --- le sonde di F7 (#161) ---------------------------------------------------------------------------------------------

F7 = [{"gruppo": "F7", "ripetizioni": 2, "configurazioni": ["F7 V2 sonde standard", "F7 V2 sonde veloci"]}]


def test_le_sonde_standard_si_accendono_con_il_loro_make_e_poi_si_torna_a_v2(tmp_path):
    amb = Finto()
    c = nuova(tmp_path, p=parametri(matrice=F7), esecutore=amb)
    c.stato["coda"] = [1, 2, 3, 4]  # due run con le standard, poi due con le veloci
    assert c.blocco().startswith("campagna finita")
    assert amb.accese == ["V2", "V2-sonde-standard", "V2"]  # il controllo, le standard, di nuovo V2: mai due volte di fila


@pytest.mark.parametrize("testo, nome, variante", [
    ("F7 V2 sonde standard", "V2-standard-F7-W1-r2", "sonde standard"),
    ("F7 V2 sonde veloci", "V2-veloci-F7-W1-r2", "sonde veloci"),
    ("F1 V2", "V2-F1-W1-r2", None),
    ("W2 V3 1 worker", "V3-1w-nessuno-W2-r2", "1 worker"),
])
def test_gli_argomenti_della_campagna_danno_in_run_py_lo_stesso_nome_di_run(testo, nome, variante, monkeypatch):
    # la campagna cerca la cartella del run dalla fine del nome: run.py, dagli argomenti, deve darle quel nome
    run, p, visti = campagna.modulo_run, parametri(), []
    p["run"] = {**p["run"], "tempo_massimo_kubectl_s": 10}

    class Spia:
        meta = {"stato": "completato"}

        def __init__(self, piano, *altro, **opzioni):
            visti.append(piano)

        def esegui(self):
            return 0

    r = campagna.RunDelPiano(1, "g", testo, 2, *campagna.leggi_configurazione(testo))
    monkeypatch.setattr(run, "Run", Spia)
    monkeypatch.setattr(run, "leggi_parametri", lambda: p)
    monkeypatch.setattr(run, "info_host", dict)
    monkeypatch.setattr(run, "info_commit", dict)
    monkeypatch.setattr(run.shutil, "which", lambda _: None)
    monkeypatch.setattr(sys, "argv", ["run.py", *campagna.argomenti_di_run(r, p, "locale")])
    with pytest.raises(SystemExit) as uscita:
        run.main()
    assert uscita.value.code == 0
    assert visti[0].id == campagna.piano_di_run(r, p).id == nome and visti[0].variante == variante



# --- le sessioni su AWS (#204, report/piano-sessioni-aws.md) ---

AWS = {"configurazioni": ["W1 V2", "F1 V3", "W2 V3"], "aws_giri": 4, "aws_giri_per_sessione": 2}


def sessione(tmp_path, esecutore=None, seme=7, crea=True, **opzioni):
    c = campagna.CampagnaAWS(tmp_path / "campagna.json", {**parametri(), "aws": AWS}, esecutore or Finto(), **opzioni)
    c.crea(seme) if crea else c.apri()
    return c


def giri_di(c, numeri):
    return [c.piano[n].ripetizione for n in numeri]


def test_il_piano_vero_di_aws_ha_i_run_dei_documenti():
    pytest.importorskip("yaml")  # in CI non c'è: la prova gira dove c'è PyYAML
    veri = campagna.leggi_parametri()
    piano = campagna.costruisci_piano_aws(veri["aws"])
    sys.path.insert(0, str(campagna.RADICE / "docs" / "scripts"))
    import parametri as documenti
    assert len(piano) == documenti.valori()["aws_run_totali"]
    assert all(campagna.perche_non_si_lancia(r, veri) is None for r in piano)


def test_ogni_giro_ha_tutte_le_configurazioni_in_ordine_casuale(tmp_path):
    c = sessione(tmp_path)
    coda = c.stato["coda"]
    assert giri_di(c, coda) == [1, 1, 1, 2, 2, 2, 3, 3, 3, 4, 4, 4]
    for i in range(0, 12, 3):
        assert {c.piano[n].configurazione for n in coda[i:i + 3]} == set(AWS["configurazioni"])
    piano = campagna.costruisci_piano_aws({**AWS, "aws_giri": 10})
    ordine = campagna.mescola_a_giri(piano, 7)
    assert ordine == campagna.mescola_a_giri(piano, 7) != campagna.mescola_a_giri(piano, 8)
    configurazioni = {r.n: r.configurazione for r in piano}
    assert len({tuple(configurazioni[n] for n in ordine[i:i + 3]) for i in range(0, 30, 3)}) > 1  # non sempre lo stesso ordine


def test_una_sessione_fa_i_suoi_giri_e_la_seconda_riprende(tmp_path):
    e = Finto()
    assert sessione(tmp_path, e).blocco() == "sessione finita: fatti i giri 1, 2, 6 run in coda"
    assert [r[0] for r in e.lanciati].count(0) == 1 and len(e.lanciati) == 7  # il run di controllo e due giri
    seconda = Finto()
    assert sessione(tmp_path, seconda, crea=False).blocco() == "campagna finita: la coda è vuota"
    assert [r[2] for r in seconda.lanciati] == [0, 3, 3, 3, 4, 4, 4]


def test_un_run_non_valido_torna_in_fondo_alla_sessione_e_non_dopo_l_altra(tmp_path):
    c = sessione(tmp_path)
    primo = c.stato["coda"][0]
    c.e.esiti = {primo: [("completato con problemi", False)]}
    c.blocco()
    fatti = [r[0] for r in c.e.lanciati]
    assert fatti[1] == primo and fatti[-1] == primo and len(fatti) == 8
    assert giri_di(c, c.stato["coda"]) == [3, 3, 3, 4, 4, 4]


def test_un_giro_comincia_solo_se_resta_il_tempo_per_finirlo(tmp_path):
    # un run dura 6 minuti e cambiare versione 2: il primo giro è stimato 47 minuti, dal secondo conta quello fatto
    assert "non resta il tempo per il giro 1" in sessione(tmp_path, ore=0.5).blocco()
    altra = tmp_path / "altra"
    c = sessione(altra, ore=1.0)
    motivo = c.blocco()
    assert motivo == "sessione finita: fatti i giri 1, 2, 6 run in coda"
    terza = tmp_path / "terza"
    lento = sessione(terza, Finto(durata_s=1200), ore=1.2)
    assert "non resta il tempo per il giro 2" in lento.blocco()
    assert giri_di(lento, lento.stato["coda"]) == [2, 2, 2, 3, 3, 3, 4, 4, 4]


def test_su_aws_make_e_run_py_sono_quelli_di_aws(monkeypatch, tmp_path):
    comandi = []
    monkeypatch.setattr(campagna.subprocess, "run", lambda c, **k: comandi.append(c) or campagna.subprocess.CompletedProcess(c, 0))
    r = campagna.costruisci_piano_aws(AWS)[0]
    for piattaforma in ("aws", "locale"):
        e = campagna.EsecutoreReale(parametri(), "x", piattaforma)
        e.cartella_dati = tmp_path / "vuota"
        e.accendi("V2")
        e.esegui(r)
    assert comandi[0][2].endswith("deploy/aws") and comandi[1][-2:] == ["--piattaforma", "aws"]
    assert comandi[2][2].endswith("deploy/k8s") and "--piattaforma" not in comandi[3]
