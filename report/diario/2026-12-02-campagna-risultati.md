# 2026-12-02 — Campagna in ordine casuale e risultati.csv

**Chi:** Francesco · **Fase:** F4 · **Durata:** 3 h · **Issue:** #126 · **PR:** #156 (impilata sulla #155)

## Cosa e perché

La campagna (fase F5) ha bisogno di due pezzi: chi lancia i 220 run nell'ordine casuale del protocollo, riprendendo da dove si è fermato, e un file con una riga per run per l'analisi (fase F7).

- `harness/campagna/campagna.py` costruisce il piano da `matrice`, lo mescola con un seme salvato in `data/<ambiente>/campagna.json` e lo esegue a blocchi con `harness/run/run.py`. Come si esegue (blocchi di 3 ore, run di controllo W1 su V2 all'inizio di ogni blocco, run non validi in fondo alla coda, stop al terzo tentativo) è la proposta D0025.
- `analysis/risultati.py data/<ambiente>` scrive `risultati.csv`, una riga per run; `campagna.py` lo lancia a fine blocco.

## Risultato

- **Piano:** `campagna.py --piano` stampa i 220 run nell'ordine; il totale coincide con `run_totali` di `docs/scripts/parametri.py` (220). Con lo stesso seme l'uscita è identica byte per byte (provato due volte con `--seme 2026`). Dei 220, **150 si possono già lanciare**; gli altri 70 aspettano le #129 e #130: V4a e V4s (30), V5 (10), F7 con le sonde standard (10), V3 sotto W2 con 1 e con 10 worker (20). `--piano` lo dice run per run.
- **Scelte di `risultati.csv` non scritte in D0025:**
  - le mediane (tempo end-to-end e latenza del client) sono **del minuto di riferimento**, non di tutto il run: è la finestra che il protocollo usa come base, prima del guasto; gli ordini si scelgono per `id` dal log del client, così l'orologio del cluster di `db.csv` non sposta la finestra;
  - la latenza del client conta **solo le richieste accettate** (2xx): un 503 risponde in pochi millisecondi e con W3 sulle versioni sincrone abbasserebbe la mediana proprio quando il sistema è in difficoltà;
  - i **worker-secondi di W2** sono la somma nel tempo dei worker pronti (`kube_deployment_status_replicas_ready` del deployment `worker`, da `prometheus.csv`), dall'inizio del picco per 10 minuti; se Prometheus non copre la finestra il valore resta vuoto invece di essere stimato;
  - fermo dell'accettazione e del completamento si calcolano separati: se il completamento non si può calcolare (per esempio nessun ordine ricevuto dopo il guasto) l'accettazione resta.
- **Prove:** 22 in `harness/campagna/test_campagna.py` (piano e totale, seme, ripresa dopo un blocco finito per le ore, run non valido rifatto in fondo, stop al terzo tentativo, run da esaminare, controllo non valido, run non ancora lanciabile, `make` che fallisce, file riscritto dopo ogni run) e 14 in `analysis/test_risultati.py` su run costruiti a mano (fermo di 4,3 s, ripristino che non arriva, orologio del cluster spostato di 30 ms, file mancante, W2 con 1 worker e 4 per 2 minuti: 960 worker-secondi). Passo nuovo in CI per `harness/campagna`.

## Problemi e limiti

- **Non provato con il cluster:** su questo PC non c'è una macchina del progetto. Il primo blocco vero va fatto sul MacBook M5; prima conviene `--piano` e un blocco breve di prova (in un'altra cartella di `data/`, con `--ambiente`), per non sporcare la campagna vera.
- **Durata dei cambi di versione non misurata:** con l'ordine casuale la versione cambia quasi a ogni run e `make vX` la ricrea da zero. La stima di 22 ore non lo conta; lo misura la #132 con la durata del reset.
- **Il confronto tra i run di controllo non è automatico:** la tolleranza viene dalla #131. Fino ad allora i run di controllo stanno in `risultati.csv` (ripetizione 0) e si guardano a mano.
- Su Windows la sostituzione di `campagna.json` ha fallito una volta su qualche decina nei test (un antivirus teneva aperto il file): lo script riprova 5 volte. Sul Mac non dovrebbe succedere.
