# 2026-12-18 — Campagna finita: 220 run validi su 220

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1 h · **Issue:** #175 · **PR:** #192

## Cosa e perché

La #175 chiede i blocchi dopo il punto di controllo, con i run da rifare, fino a 220 run validi, e quattro cose a campagna finita: versioni ricontrollate, `risultati.csv` rigenerato, `data/campagna/` archiviata, e seme, commit e scarti nel diario. I blocchi fino all'ottavo sono nelle voci [dei blocchi 1-4](2026-12-16-campagna-blocchi-1-4.md) e [dei blocchi 5-8](2026-12-18-campagna-blocchi-5-8.md).

Qui i blocchi hanno il numero dello script (dal 10 al 17), per poterli ritrovare in `campagna.json`.

## Risultato

**Campagna finita il 18/12 alle 23:20: 220 run validi su 220, nessun taglio.** Seme 820000650, commit `bb2017dba8aacebba5fc7b1c4c54203530e06b63` per tutti i blocchi.

| Blocco (script) | Quando | Run della campagna validi | Controllo: end-to-end, client |
|---|---|---|---|
| 10 | 17/12, 21:02-22:45 | 14 | 0,0 %, 0,0 % |
| 11 | 18/12, 09:41-09:46 | 0 (1 scartato) | 0,4 %, 1,7 % |
| 12 | 18/12, 10:46-12:58 | 21 | 0,2 %, 0,0 % |
| 13 | 18/12, 13:42-15:44 | 22 | 0,2 %, 0,0 % |
| 14 | 18/12, 19:47-19:52 | 0 (1 scartato) | 0,4 %, 0,0 % |
| 15 | 18/12, 20:08-22:10 | 19 | 0,2 %, 0,0 % |
| 16 | 18/12, 22:15-22:43 | 5 | 0,2 %, 0,0 % |
| 17 | 18/12, 22:53-23:20 | 3 | 0,2 %, 0,0 % |

- **Controlli:** 16 validi in tutta la campagna, uno per blocco, tutti entro il 10 % (lo scarto più alto è 1,7 %).
- **Tentativi:** 242 in tutto. Validi 236 (220 della campagna e 16 controlli), scartati 6.
- **Ordini persi:** nessuno nei run validi.
- **Doppioni:** in 11 run, tutti su V3 (10 di F3 e 1 di F4), registrati a parte come prevede D0004.

## I tentativi scartati

Tutti e sei per la stessa ragione: CPU del Mac a riposo sopra il 20 %. Lo script ha fermato la campagna ogni volta, il run è rimasto primo in coda ed è stato rifatto.

| Quando | Run | CPU a riposo | Processi di macOS più attivi |
|---|---|---|---|
| 16/12 09:52 | controllo | 23,8 % | `spotlightknowledged`, `duetexpertd` |
| 17/12 08:35 | F4 su V2, rip. 7 | 27,3 % | `spotlightknowledged`, `XProtectRemediatorPirrit` |
| 17/12 22:45 | F7 su V2 (sonde veloci), rip. 4 | 29,5 % | `XProtectRemediator` |
| 18/12 09:46 | lo stesso | 40,3 % | `mediaanalysisd`, `spotlightknowledged` |
| 18/12 19:52 | F5 su V3, rip. 2 | 22,4 % | `signpost_reporter` |
| 18/12 22:43 | F1 su V3, rip. 3 | 27,9 % | `XProtectRemediator` (due processi) |

I processi sono quelli visti subito dopo lo scarto, non durante la misura. Sono servizi di sistema e non li abbiamo fermati.

## Versioni (D0013)

Ricontrollate il 18/12 a campagna finita.

| Strumento | Versione |
|---|---|
| macOS | 26.6.2 (25G83) |
| Python | 3.14.3 |
| Docker | 28.5.2, 10 CPU e 8.322.101.248 byte |
| kind | v0.33.0 |
| Kubernetes del cluster | v1.37.0 |
| Helm | v4.3.1 |
| JMeter | 5.6.3 (OpenJDK 21.0.9) |
| kubectl usato dalla campagna | **v1.34.1** |

Sono quelle del 13/12, tranne `kubectl`. È stata una mia mancanza di attenzione: prima di lanciare i blocchi non ho controllato quale `kubectl` rispondeva. I blocchi sono partiti da una shell in cui `/usr/local/bin` viene prima di `/opt/homebrew/bin`, quindi `make` e il banco di prova hanno usato il `kubectl` incluso in Docker Desktop, v1.34.1, e non il v1.37.1 di Homebrew riportato il [25/10](2026-10-25-preparazione-macchina-gianmarco.md) e il [13/12](2026-12-13-prove-tipi-mai-provati.md). È tre versioni minori sotto il cluster, quando Kubernetes ne garantisce una.

`kubectl` è semplicemente il comando con cui si comanda Kubernetes: il cluster misurato era alla v1.37.0, come registrato. In questo caso la differenza non è nulla di che, perché i comandi lanciati sono gli stessi e hanno gli stessi effetti con le due versioni. Il 19/12 ho confrontato le due: `kubectl kustomize` di tutte le cartelle di `deploy/k8s` dà output identico; `apply`, `scale`, `delete` e `cordon`, provati a vuoto con `--dry-run=server`, mandano le stesse richieste con lo stesso contenuto, e così `rollout restart`, provato su un deployment vuoto creato apposta e poi tolto; `get`, `logs`, `wait` e `rollout status` danno le stesse risposte; `exec`, che lancia un programma dentro un pod, nella prova (una query al database e l'elenco delle code) ha dato lo stesso risultato. Gli ordini non passano da `kubectl` (entrano da `localhost:8080`), tutti i blocchi hanno usato lo stesso e nei loro log non ci sono avvisi sulla versione. Per me i run restano validi, e anche per Francesco (parere del 20/12 sulla #175): la campagna non si rifà.

Il 19/12 ho rifatto alcuni run con `kubectl` 1.37.1, con gli stessi comandi della campagna e in cartelle a parte. Controllo, F7 V2 sonde veloci, F4 V4a e W2 V5 sono in linea con la campagna (in un run di F4 V4a la promozione è uscita di 12 ms; nelle due ripetizioni è rientrata). Il fermo di F1 V2 invece è risultato più alto: 0,20-0,36 s con la 1.37.1, contro 0-0,20 s della campagna. Alternando le due versioni lo stesso giorno anche la 1.34.1 dà 0,12-0,31 s, quindi non dipende da `kubectl`. La causa non l'ho trovata: è tra i limiti, più sotto.

## Dati

- **`risultati.csv`:** rigenerato con `python analysis/risultati.py data/campagna`, con il codice di `analysis/` uguale a quello di `main`. Ha 242 righe, 236 valide; rispetto a quello scritto a fine blocco cambiano solo i percorsi nella colonna `problemi`, ora relativi.
- **Copia di sicurezza:** `data/archivio-campagna-2026-12-18.tar.gz`, 411 MB (4.682 file), SHA-256 `4d5e15ba177e4b93e74698835585019bfc5b2c8d47e6e47ff1ff0a15e6a5c575`. Estratta in una cartella vuota dà file identici a `data/campagna/`.

## Problemi e limiti

- **L'archivio è fuori dal Mac solo dal 20/12.** Il 18/12 la copia era sullo stesso disco dei dati: proteggeva da una cancellazione, non da un guasto del Mac, e Francesco non la poteva scaricare. Il 20/12 l'ho mandata a Francesco per chat e lui ha confermato che è a posto: ora i dati stanno sul Mac, nella chat e sul suo computer. Il comando per archiviare e ripristinare e il posto sono nella PR #194 (issue #172).
- **Lo script che decide quando parte un blocco non è nel repository.** Aspetta la CPU libera almeno all'85 % per 10 controlli di fila, controlla corrente, commit, coperchio e nodi, e poi lancia `campagna.py` senza modificarla. Chi volesse ripetere la campagna allo stesso modo deve rifarlo a partire da questa descrizione.
- **Docker Desktop chiuso fra un blocco e l'altro.** La sera del 17/12 e la mattina del 18/12 prima di un lancio era chiuso. Riaperto, il cluster è tornato con gli stessi tre nodi. Nessun run era in corso.
- **Il 19/12 il fermo di F1 V2 è risultato più alto e non ne ho trovato la causa.** Nei 9 run di quel giorno (3 con la 1.37.1 da soli, poi 3 e 3 alternando le due versioni) il fermo dell'accettazione ha mediana 0,31 s e va da 0,12 a 0,36 s, con 1-7 ordini falliti. Nei 10 della campagna ha mediana 0,11 s e va da 0 a 0,20 s, con 0-3 ordini falliti. I 10 della campagna sono già sparsi su quattro giorni (1 il 15/12, 2 il 16, 2 il 17, 5 il 18), quindi la differenza fra un giorno e l'altro non basta a spiegarlo. Quel giorno la CPU a riposo era uguale (6,2-9,8 % contro 5,7-10,6 %), il carico del Mac simile e il cluster quello creato il 16/12, lo stesso di 9 dei 10 run della campagna; la swap era a 0 MiB (nella campagna 255-2.073 MiB), ma non so se c'entri. Le altre applicazioni aperte non le ho registrate. La #177 confronta con la previsione il valore della campagna: va letto sapendo che il 19/12 è uscito più alto.
