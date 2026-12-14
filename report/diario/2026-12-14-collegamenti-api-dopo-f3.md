# 2026-12-14 — L'API lasciava collegamenti in più dopo la caduta del broker

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1 h · **Issue:** #186 · **PR:** #187

## Cosa e perché

In un run di prova di F3 su V3 (`20261214-160046-V3-F3-W1-r1`, codice di `main` `69d3004`) le tre copie dell'API avevano un collegamento ciascuna verso il broker prima del guasto e 6, 14 e 3 dopo, fino alla fine del run. I collegamenti si sono contati da dentro i pod (porta 5672 in `/proc/net/tcp`). `app/broker.py` chiamava `connect_robust` a ogni pubblicazione che trovava il canale chiuso: interrotta dalla scadenza di 1,5 s, la libreria continuava a riprovare in sottofondo e si collegava al ritorno del broker.

Nel run l'effetto non si vedeva nelle risposte (mediana 5 ms e p95 8 ms prima e dopo, nessun rifiuto dopo il ripristino). Si corregge prima di creare la campagna, che resta legata al commit.

## Risultato

L'API usa `aio_pika.connect`, che interrotta si chiude, e chiude il collegamento di prima prima di aprirne uno nuovo.

- **Test:** due nuovi in `app/test_broker.py` (broker che non risponde; collegamento tagliato tra API e RabbitMQ vero). Falliscono sul codice di prima: un tentativo interrotto resta aperto, e dopo il taglio i collegamenti sono 2 invece di 1.
- **Sul cluster**, con 27 ordini/s e il broker fatto cadere 12 volte (9 kill, 3 chiusure ordinate): dopo ogni caduta ogni copia ha un solo collegamento e l'API torna ad accettare. Dopo il primo kill di un pod l'ultimo rifiuto arriva a 2,4–2,5 s, come nei run di F3 (accettazione ferma 2,2–2,7 s); con la chiusura ordinata a 1,4–1,5 s.
- **Run completo** (`20261214-164747-V3-F3-W1-r1`, commit `53497db`, valido): un collegamento per copia dall'inizio alla fine; accettazione ferma 2,1 s, completamento 2,7 s, 57 richieste rifiutate; dopo il ripristino mediana 5 ms e p95 8 ms come prima.

## Problemi e limiti

- **Kill ripetuti sullo stesso pod.** Al secondo e terzo kill del broker senza ricreare il pod i rifiuti sono durati 12–16 s e 28–30 s: Kubernetes aspetta sempre di più prima di riavviare il container (`BackOff` negli eventi). Nei run non succede: il reset ricrea il broker e ogni run di F3 ha un solo riavvio.
