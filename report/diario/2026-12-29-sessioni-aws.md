# 2026-12-29 — Le due sessioni AWS: 70 run validi su 70

**Chi:** Gianmarco · **Fase:** F6 · **Durata:** 3 h · **Issue:** #205 · **PR:** da aprire

## Cosa e perché

La #205 chiede di eseguire i run del [piano delle sessioni](../piano-sessioni-aws.md): 10 giri delle 7 configurazioni, con i dati copiati, il cluster distrutto e i costi annotati dopo ogni sessione. Le due sessioni si sono fatte lo stesso giorno, con il cluster distrutto e ricreato in mezzo. Qui c'è come sono andate; il confronto con i run locali e la risposta a RQ6 sono nella #206.

## Risultato

**70 run validi su 70, nessuno scartato, nessun taglio.** Più 2 run di controllo, uno per sessione, validi. Seme 3970285602, commit `f8eb33947fddc31f9efef053e2d50fd39f9b826b` per tutti.

| | Prima sessione | Seconda sessione |
|---|---|---|
| Giri | 1-5 | 6-10 |
| Creazione del cluster e installazione | 9:54-10:14 | 14:47-15:07 |
| Run | 10:14-13:53 | 15:07-18:43 |
| Distruzione | 13:54-14:47, non riuscita al primo tentativo | 18:45-18:59 |
| Run validi, con il controllo | 36 su 36 | 36 su 36 |
| Ordini inviati | 249.389 | 249.459 |
| Ordini persi | 0 | 0 |
| Ordini doppi | 11 | 10 |
| CPU media del nodo più carico, per run | 6,9-10,4 % | 7,0-12,2 % |
| Quota tolta da AWS (*steal*), media massima di un run | 0,11 % | 0,02 % |
| Scarto massimo tra gli orologi | 0,39 ms | 0,34 ms |
| Incertezza massima dell'istante del guasto | 29,1 ms | 21,7 ms |
| Pulizia (`deploy/aws/pulizia.sh`) | codice 0 | codice 0 |
| Costo reale | in media 2,2 USD | in media 2,2 USD |

- **I due run di controllo coincidono:** tempo end-to-end uguale (0,0543 s), latenza del client 0,063 e 0,062 s, cioè l'1,6 % di differenza contro il 10 % ammesso (D0026). L'ambiente non è cambiato tra una sessione e l'altra.
- **Le `m7i-flex.large` non hanno rallentato:** la CPU è rimasta lontana dal 70 % oltre il quale ci si ferma.
- **I doppi** sono 2 in ognuno dei 10 run con F3 (crash del broker) e 1 in un run con F2 (crash dei worker), registrati a parte come prevede D0004.

**Costo reale del 29/12**, letto in Cost Explorer il 30/12 (AWS lo segna ancora come provvisorio). Le due sessioni sono dello stesso giorno e Cost Explorer non le separa.

| Voce | Quantità fatturata | USD |
|---|---|---|
| Macchine `m7i-flex.large` | 30,12 ore | 3,065 |
| Control plane di EKS | 8,09 ore | 0,809 |
| ALB, con il traffico | 8 ore | 0,234 |
| Indirizzi pubblici | 30,99 ore | 0,155 |
| Dischi | 0,76 GB al mese | 0,063 |
| Traffico tra zone | 2,83 GB | 0,023 |
| **Le due sessioni** | | **4,35** |
| Letture di Cost Explorer (4) e registro delle immagini | | 0,041 |
| **Totale del giorno** | | **4,39** |

- **Sotto la stima:** 2,2 USD a sessione contro i 2,6 previsti nella #112, perché durante la creazione e la distruzione non si paga tutto.
- **I prezzi unitari sono quelli del listino**, come il 28/12. La sola voce che la stima non aveva è il traffico tra zone, 2 centesimi.
- **Tutto coperto dai crediti:** pagati 0 USD. Ne restano 134,74.

## Criteri della #205

| Criterio | Esito |
|---|---|
| 1. Ogni configurazione ha i run validi del piano | **soddisfatto**: 10 per ognuna delle 7 |
| 2. Ogni run valido supera il controllo delle categorie | **soddisfatto**: `python analysis/risultati.py data/aws` dice «72 run, 72 validi» |
| 3. Pulizia con codice 0 dopo ogni sessione | **soddisfatto**; restano nel registro le due immagini, da togliere a fine fase |
| 4. Durata, costo reale, scarti e problemi nel diario | **soddisfatto**: questa voce |
| 5. Dati archiviati come quelli locali | **soddisfatto**: stesso comando e stessa somma di controllo. I file sono stati mandati a Francesco, che controlla la somma nella revisione della PR |

**Archivio:** `data/archivio-aws-2026-12-29.tar.gz`, 85 MB (1.602 file), SHA-256 `7c44e079fc16f1b2e9b056af2446b70366c00d35bf997ff6385299a16acde4c9`. Ripristinato in una cartella vuota è identico a `data/aws/`.

## Problemi e limiti

- **La prima distruzione si è fermata a metà.** Una scheda di rete creata dal componente di rete di EKS (`vpc-cni`) è rimasta orfana dopo lo spegnimento del suo nodo, e la sottorete non si poteva cancellare. Il Mac inoltre era in stop con il coperchio chiuso dalle 14:11, quindi l'errore si è visto solo alle 14:34. Macchine, ALB, dischi e control plane erano già spariti. Ho tolto a mano la scheda di rete, il gruppo di sicurezza del cluster e l'ultima pila di CloudFormation, dopo aver controllato che avessero le etichette del nostro cluster. La seconda volta, con il Mac sveglio, è andata bene da sola in 14 minuti.
- **Un run ha 5 letture della CPU in meno:** `20261229-102330-V3-nessuno-W2-r2`, per una connessione interrotta mentre si leggevano i nodi. Il run è valido: riguarda solo `nodi.csv`.
- **Le due sessioni sono dello stesso giorno e della stessa regione.** Non dicono se i risultati cambiano in un altro giorno o altrove.
- **I log dell'applicazione non si salvano**, come in locale: di un run anomalo restano ordini, eventi e metriche.
