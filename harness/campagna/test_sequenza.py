"""Prove di `sequenza.py` con un esecutore e un confronto finti: nessun cluster, nessun run.py.

    pytest -q harness/campagna
"""

import sequenza  # prima: mette analysis/ nel percorso, per ripetibilita
from campagna import Esecutore, Esito
from sequenza import ripetibilita
from test_campagna import parametri


class Finto(Esecutore):
    """Ogni run vale, tranne quelli in `non_validi`; il run-id è «run-n»."""

    def __init__(self, non_validi=()):
        self.non_validi, self.chiamate = set(non_validi), []

    def accendi(self, versione):
        self.chiamate.append(f"make {versione}")

    def esegui(self, r):
        self.chiamate.append(f"{r.n} {r.configurazione} r{r.ripetizione}")
        if r.n in self.non_validi:
            return Esito(f"run-{r.n}", 1, "completato con problemi", False, False, "cpu: CPU al 99 %")
        return Esito(f"run-{r.n}", 0, "completato", True, True, None)


def confronto(ripetibili=True, errore=None):
    chiesti = []

    def confronta(a, b):
        chiesti.append((a, b))
        if errore and (a, b) == errore:
            raise ripetibilita.NonConfrontabili("guasto.json non ha incertezza_s")
        guasto = "F1" if a == "run-4" else ""
        return {"a": a, "b": b, "guasto": guasto, "ripetibili": ripetibili(a) if callable(ripetibili) else ripetibili,
                "confronti": [{"grandezza": "fermo_accettazione_s" if guasto else "mediana_end_to_end_s", "a": 1.0, "b": 1.0,
                               "differenza": 0.0, "unita": "s" if guasto else "%", "limite": 1.0, "entro": True}]}

    return confronta, chiesti


def test_cinque_run_nell_ordine_e_due_confronti():
    finto, (confronta, chiesti), uscita = Finto(), confronto(), []
    assert sequenza.esegui_sequenza(finto, confronta, parametri(), uscita.append) == 0
    assert finto.chiamate == ["make V2", "1 W1 V2 r1", "2 F1 V2 r1", "3 W1 V2 r2", "4 F1 V2 r2", "5 F1 V2 r3"]
    assert chiesti == [("run-1", "run-3"), ("run-4", "run-5")]
    assert "| Grandezza | run-1 | run-3 |" in "\n".join(uscita)


def test_un_run_non_valido_interrompe_la_sequenza():
    finto, (confronta, chiesti), uscita = Finto(non_validi={2}), confronto(), []
    assert sequenza.esegui_sequenza(finto, confronta, parametri(), uscita.append) == 2
    assert finto.chiamate == ["make V2", "1 W1 V2 r1", "2 F1 V2 r1"] and chiesti == []
    assert "rifà tutta la sequenza" in uscita[-1] and "cpu" in uscita[-1]


def test_con_il_risparmio_energetico_acceso_la_sequenza_si_ferma_al_primo_run():
    # #159: run.py esce con 6 senza fare il reset
    class Acceso(Finto):
        def esegui(self, r):
            self.chiamate.append(f"{r.n} {r.configurazione} r{r.ripetizione}")
            return Esito("run-1", 6, "risparmio energetico non spento", False, None, "spegnilo")

    finto, (confronta, chiesti), uscita = Acceso(), confronto(), []
    assert sequenza.esegui_sequenza(finto, confronta, parametri(), uscita.append) == 2
    assert finto.chiamate == ["make V2", "1 W1 V2 r1"] and chiesti == []
    assert "risparmio energetico non spento, codice 6" in uscita[-1]


def test_un_confronto_fuori_tolleranza_esce_con_1():
    confronta, _ = confronto(ripetibili=lambda a: a != "run-4")
    uscita = []
    assert sequenza.esegui_sequenza(Finto(), confronta, parametri(), uscita.append) == 1
    assert any("NON ripetibili" in u for u in uscita)


def test_un_confronto_impossibile_esce_con_2_ma_fa_l_altro():
    confronta, chiesti = confronto(errore=("run-4", "run-5"))
    uscita = []
    assert sequenza.esegui_sequenza(Finto(), confronta, parametri(), uscita.append) == 2
    assert len(chiesti) == 2 and "non confrontabili" in uscita[-1]


def test_le_ripetizioni_contano_i_run_della_stessa_configurazione():
    run = sequenza.run_della_sequenza()
    assert [(r.configurazione, r.ripetizione, r.guasto) for r in run] == [
        ("W1 V2", 1, None), ("F1 V2", 1, "F1"), ("W1 V2", 2, None), ("F1 V2", 2, "F1"), ("F1 V2", 3, "F1")]
