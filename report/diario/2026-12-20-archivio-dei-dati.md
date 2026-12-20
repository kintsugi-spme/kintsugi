# 2026-12-20 — Archivio dei dati fuori dal repository: il comando, il posto e la prima prova

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 2 h · **Issue:** #172 · **PR:** #PR_DA_METTERE

## Cosa e perché

I dati dei run esistono solo sul MacBook di Gianmarco: `data/` è ignorata da git, e sul Mac non c'erano né Time Machine, né iCloud sulla Scrivania, né dischi esterni. L'archivio della campagna del 18/12 stava sullo stesso disco dei dati, quindi proteggeva da una cancellazione ma non da un guasto del Mac. Francesco, intanto, ha bisogno dei dati per l'analisi (#176, #177). La #172 chiede un comando che comprima una cartella di `data/` con la somma di controllo, la scelta del posto e l'archivio della verifica di M4.

## Risultato

- **Il comando** è `harness/archivio/archivio.py`, con `make archivia` e `make ripristina`. Scrive `archivio-<nome>-<data>.tar.gz` e accanto un `.sha256` nel formato di `shasum`, quindi chi riceve il file può controllarlo anche senza il nostro codice. Il ripristino confronta la somma prima di estrarre, estrae in una cartella temporanea e non scrive mai sopra una cartella che ha già dei file. Con `--parti MB` divide l'archivio per un servizio con un limite per file. Usa solo la libreria standard di Python: niente `tar` né `shasum`. Venti test; senza il controllo della somma, senza il controllo dei percorsi o senza il rifiuto di una destinazione piena falliscono quelli che li riguardano.
- **Il posto** è una scelta non ovvia. Non una release di GitHub: il repository è pubblico, quindi lo sarebbero anche i dati, e i `meta.json` hanno il nome del computer. Non un drive condiviso: non ce n'è uno. I due file si passano nella chat privata tra Gianmarco e Francesco e ognuno li tiene in `data/`: oggi i dati stanno sul Mac, nella chat e sul computer di Francesco. Gianmarco ha mandato l'archivio della campagna il 20/12 e Francesco gli ha confermato che è tutto a posto.
- **Le prove.** L'archivio della campagna, fatto a mano con `tar` il 18/12, si ripristina con il nuovo comando in una cartella vuota: 4.682 file, uguali all'originale (manca solo il `.DS_Store` di Finder, che non è un dato). Le due cartelle della verifica di M4 si archiviano in 2 secondi ciascuna, da 140 e 146 MB a 15,2 e 15,4 MB, e ripristinate in una cartella vuota sono uguali all'originale (254 e 253 file).

## Problemi e limiti

- **La issue indicava la cartella sbagliata.** Citava `verifica-m4-20261209-144854` (la prima esecuzione), ma il diario del 09/12 dice che la verifica valida è quella del 10/12, `verifica-m4-20261210-163204`. Le ho archiviate tutte e due. La terza (`verifica-m4-20261210-154543`, 93 MB) è il tentativo interrotto per la CPU alta e non è archiviata.
- **Il posto non è un archivio garantito.** Una chat non assicura di conservare un file per sempre: le copie fuori dal Mac sono due (la chat e il computer di Francesco). Se un domani serve di più, il comando non cambia, cambia solo dove si mettono i file.
- **Le altre cartelle di `data/`** (prove, scalate di capacità, le prove con `kubectl` del 19/12) non sono archiviate: si fa quando servono, con lo stesso comando.
- **Non provato su Windows.** Usa solo la libreria standard e percorsi di `pathlib`, ma l'ho provato solo sul Mac.
