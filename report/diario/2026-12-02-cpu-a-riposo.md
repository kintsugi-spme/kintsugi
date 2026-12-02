# 2026-12-02 — run.py: la CPU del Mac a riposo prima del reset

**Chi:** Francesco · **Fase:** F4 · **Durata:** 1 h · **Issue:** #154 · **PR:** vedi registro

## Cosa e perché

Nei 4 run di prova su V2 dell'01/12 tre sono stati scartati dal criterio `cpu` di `validita.py` (99,9-100 %) con i pod sotto 0,2 core: la CPU la occupavano altre applicazioni (voce `2026-12-01-validita-run.md`). Il criterio si guarda a fine run, quindi ogni scarto così costa reset, carico ed esportazione.

Ora `run.py`, prima del reset, misura la CPU del Mac a riposo con lo stesso campionatore di `host.csv` (`riposo.csv`). Se la media raggiunge la soglia il run non parte: `stato: CPU alta a riposo`, codice di uscita 4, e il messaggio dice il valore e di chiudere le altre applicazioni. Il criterio `cpu` di fine run non cambia, perché la CPU può salire anche durante il run.

## Risultato

- **Soglia: 20 %, in media su 10 s** (`run.cpu_riposo_massima_percentuale`, `run.cpu_riposo_misura_s`). È una scelta, non una misura. Durante il run il cluster e JMeter si aggiungono a quello che c'è a riposo; il picco più alto visto in una misura vera è il 47 % su 10 s (scalata di V4s, 30/11), quindi 70 % - 47 % = 23 %, per difetto 20 %. Nelle scalate vere la CPU sta di solito al 15-25 %, nel run di W1 su V3 del 30/11 al 15 % in media: con le altre applicazioni chiuse il controllo non dovrebbe fermare run buoni.
- **Durata: 10 s**, la stessa finestra della soglia del run (`capacita.cpu_finestra_s`): circa 8 valori, uno ogni 1,3 s. Con meno di 3 valori (`top` che non risponde) non si sa, e il run non parte, come «non verificabile» in `validita.py`.
- **Alla soglia non parte**, come il criterio `cpu` («un run che la raggiunge»).
- **`--senza-controllo-cpu`** salta il controllo, solo per le prove; `meta.json` lo dice (`cpu_a_riposo: {"saltato": true}`) e il run viene comunque giudicato a fine run.
- Test con un campionatore finto in `harness/run/test_run.py`: CPU alta (38 % in media) → codice 4, nessun reset; CPU bassa (12 %) → il run va avanti come prima; alla soglia → non parte; 2 valori soli → non parte; controllo saltato → parte e `meta.json` lo dice; lettura di `riposo.csv`. Più i test di prima, con il controllo in testa all'ordine delle chiamate.

## Problemi e limiti

- **Non provato su un Mac vero:** l'ho scritto e provato sul PC Windows con i test e il campionatore finto. Il campionatore è quello di `host.csv`, già usato nei run veri; la prima prova vera va fatta sul MacBook M5, con e senza Teams aperto.
- **La soglia del 20 % non viene da una misura** del rapporto tra CPU a riposo e CPU durante il run: è un margine ricavato da un solo picco (V4s). Se il controllo fermasse run che poi sarebbero stati validi, o lasciasse partire run poi scartati per la CPU, si cambia `run.cpu_riposo_massima_percentuale` con quei numeri.
- Su Windows 4 test di `harness/run` falliscono anche su `main` (`os.killpg` e `signal.SIGKILL` non ci sono): non c'entrano con questa modifica, in CI (Linux) passano.
