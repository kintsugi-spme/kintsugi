# Registro delle PR

Una riga per ogni PR fusa (#70): chi l'ha fatta, in che fase, quante ore e cosa cambia, in una frase. Il racconto sta nella PR: descrizione, commenti della revisione, prove. Le ore servono a confrontare, alla fine, lo sforzo previsto con quello reale.

La riga la aggiunge l'autore nella PR stessa, prima della fusione. Le ore comprendono il lavoro e le correzioni dopo la revisione; le ore di chi rivede si scrivono nella riga della PR rivista, tra parentesi (per esempio `2 (+0,5 rev.)`). Una PR impilata ha la sua riga, con la PR in cui è stata fusa.

Le righe fino alla #102 sono state ricostruite il 21/11 dalle PR e dalle voci del diario: «—» vuol dire che le ore non erano scritte da nessuna parte. Le fasi seguono `report/fasi-e-milestone.md` (F0 è la preparazione).

Il numero della PR è un link: la descrizione, la revisione e le prove sono lì. Per la consegna (M7) le descrizioni delle PR si esportano in un file del repository, così il racconto non resta solo su GitHub.

| Data | Chi | Fase | PR | Ore | Cosa |
|---|---|---|---|---|---|
| 23/10 | Francesco | F1 | [#12](https://github.com/kintsugi-spme/kintsugi/pull/12) | — | Decisioni D0001-D0004: sincrono o con coda, coda, riprova, doppi |
| 25/10 | Gianmarco | F0 | [#15](https://github.com/kintsugi-spme/kintsugi/pull/15) | 1 | Diario: la macchina di Gianmarco |
| 26/10 | Gianmarco | F1 | [#16](https://github.com/kintsugi-spme/kintsugi/pull/16) | — | Riferimenti dei documenti e approvazioni aggiornati |
| 27/10 | Francesco | F1 | [#18](https://github.com/kintsugi-spme/kintsugi/pull/18) | 3 | Documento v0.8: revisione formale, definizioni di misura e nuovi diagrammi |
| 27/10 | Gianmarco | F1 | [#19](https://github.com/kintsugi-spme/kintsugi/pull/19) | 2 | Decisioni di architettura e di deployment accettate |
| 01/11 | Francesco | F1 | [#21](https://github.com/kintsugi-spme/kintsugi/pull/21) | 3 | Documento v0.9: previsioni complete e valori dei carichi |
| 02/11 | Francesco | F1 | [#24](https://github.com/kintsugi-spme/kintsugi/pull/24) (nella [#23](https://github.com/kintsugi-spme/kintsugi/pull/23)) | 1 | Relazione di sintesi per i docenti (prima bozza) |
| 03/11 | Francesco | F1 | [#39](https://github.com/kintsugi-spme/kintsugi/pull/39) | — | data/README: istante di scrittura come in D0005 |
| 03/11 | Francesco | F1 | [#23](https://github.com/kintsugi-spme/kintsugi/pull/23) | 1 | Incoerenze di #20, documentazione AWS (#22), valori di KEDA, 220 run e relazione di sintesi |
| 03/11 | Francesco | F1 | [#40](https://github.com/kintsugi-spme/kintsugi/pull/40) | — | Licenze: MIT per il codice, CC BY 4.0 per la documentazione |
| 04/11 | Gianmarco | F1 | [#43](https://github.com/kintsugi-spme/kintsugi/pull/43) | 4 | Diario: review delle PR #21, #23, #39 e #40 |
| 04/11 | Gianmarco | F1 | [#45](https://github.com/kintsugi-spme/kintsugi/pull/45) | — | Penultimo controllo prima del tag m1 |
| 04/11 | Gianmarco | F1 | [#42](https://github.com/kintsugi-spme/kintsugi/pull/42) | 4 | Parametri del progetto in un file solo |
| 04/11 | Gianmarco | F1 | [#44](https://github.com/kintsugi-spme/kintsugi/pull/44) | — | Riferimenti al repository aggiornati |
| 04/11 | Francesco | F0 | [#47](https://github.com/kintsugi-spme/kintsugi/pull/47) | 2 | Repository pronto per i contributi esterni |
| 04/11 | Francesco | F1 | [#48](https://github.com/kintsugi-spme/kintsugi/pull/48) | 1,5 | Controlli automatici sulle PR: base main, numeri coerenti, PDF che compilano |
| 04/11 | Gianmarco | F1 | [#50](https://github.com/kintsugi-spme/kintsugi/pull/50) | 4 | Diario: controllo finale e tag m1 |
| 04/11 | Francesco | F1 | [#49](https://github.com/kintsugi-spme/kintsugi/pull/49) | 0,5 | Diario: tag m1 e chiusura di M1 |
| 05/11 | Gianmarco | F2 | [#51](https://github.com/kintsugi-spme/kintsugi/pull/51) | 3 | App: scheletro con modalità sync/async |
| 06/11 | Gianmarco | F2 | [#52](https://github.com/kintsugi-spme/kintsugi/pull/52) | 0,5 | Database: tabella degli ordini |
| 06/11 | Francesco | F2 | [#53](https://github.com/kintsugi-spme/kintsugi/pull/53) | 1 | App: sonde /healthz e /readyz senza dipendenze (D0007) |
| 06/11 | Francesco | F2 | [#54](https://github.com/kintsugi-spme/kintsugi/pull/54) | 1,5 | App: Dockerfile e immagine unica per API e worker (D0012) |
| 07/11 | Gianmarco | F2 | [#58](https://github.com/kintsugi-spme/kintsugi/pull/58) | 0,5 | Python 3.14 in tutti gli ambienti |
| 07/11 | Gianmarco | F2 | [#59](https://github.com/kintsugi-spme/kintsugi/pull/59) | 1,5 | Client minimo per inviare ordini |
| 07/11 | Gianmarco | F2 | [#56](https://github.com/kintsugi-spme/kintsugi/pull/56) | 2 | API asincrona: pubblicazione su RabbitMQ (V3) |
| 07/11 | Gianmarco | F2 | [#57](https://github.com/kintsugi-spme/kintsugi/pull/57) | 0,5 | Database: vincolo di unicità e tabella dei doppi |
| 08/11 | Francesco | F2 | [#60](https://github.com/kintsugi-spme/kintsugi/pull/60) | 2,5 | Worker: consumo dalla coda e salvataggio |
| 08/11 | Francesco | F2 | [#62](https://github.com/kintsugi-spme/kintsugi/pull/62) | 2 | API sincrona e deadline lato server: V1 e V2 (#30, #31) |
| 08/11 | Francesco | F2 | [#61](https://github.com/kintsugi-spme/kintsugi/pull/61) | 1 | Sintesi: sezione sul codice e sull'ambiente di prova |
| 09/11 | Gianmarco | F2 | [#65](https://github.com/kintsugi-spme/kintsugi/pull/65) | 0,5 | Worker: riprova e coda dei falliti |
| 09/11 | Gianmarco | F2 | [#64](https://github.com/kintsugi-spme/kintsugi/pull/64) | 2 | docker-compose per V1, V2 e V3 |
| 09/11 | Gianmarco | F2 | [#63](https://github.com/kintsugi-spme/kintsugi/pull/63) | 3 | Diario: revisione delle PR #60, #62 e #61 |
| 09/11 | Francesco | F2 | [#66](https://github.com/kintsugi-spme/kintsugi/pull/66) | 2 | Analisi: script delle categorie degli ordini |
| 10/11 | Gianmarco | F2 | [#67](https://github.com/kintsugi-spme/kintsugi/pull/67) | 1 | CI: test con PostgreSQL e RabbitMQ veri |
| 10/11 | Francesco | F2 | [#71](https://github.com/kintsugi-spme/kintsugi/pull/71) | 0,5 | Documenti rimasti indietro: README, docs/README, config/README |
| 11/11 | Gianmarco | F2 | [#68](https://github.com/kintsugi-spme/kintsugi/pull/68) | 0,5 | Verifica dei criteri di M2 |
| 12/11 | Gianmarco | F3 | [#88](https://github.com/kintsugi-spme/kintsugi/pull/88) | 1 | Kubernetes: manifest comuni e parametri dal file unico |
| 12/11 | Gianmarco | F3 | [#87](https://github.com/kintsugi-spme/kintsugi/pull/87) | 1 | Kubernetes: cluster kind e immagine dell'app nei nodi |
| 12/11 | Gianmarco | F3 | [#89](https://github.com/kintsugi-spme/kintsugi/pull/89) | 0,5 | Analisi: calcolo di fermo e ripristino |
| 12/11 | Francesco | F3 | [#90](https://github.com/kintsugi-spme/kintsugi/pull/90) | 2 | Guasti: SIGKILL dal nodo per il guasto F1 |
| 13/11 | Francesco | F3 | [#92](https://github.com/kintsugi-spme/kintsugi/pull/92) | 2 | Documenti: Kubernetes in breve, minacce del guasto F1, grafici per la presentazione |
| 15/11 | Gianmarco | F3 | [#95](https://github.com/kintsugi-spme/kintsugi/pull/95) | 0,5 | Diario: revisione della PR #94 |
| 15/11 | Francesco | F3 | [#94](https://github.com/kintsugi-spme/kintsugi/pull/94) | 1 | Kubernetes: overlay V1 e comandi per avviarla e toglierla |
| 16/11 | Gianmarco | F3 | [#96](https://github.com/kintsugi-spme/kintsugi/pull/96) | 1 | Harness minimo: controllo del ritmo inviato e --durata nel client |
| 16/11 | Gianmarco | F3 | [#97](https://github.com/kintsugi-spme/kintsugi/pull/97) | 1 | Kubernetes: overlay V2 con più copie dell'API e make v2 |
| 17/11 | Gianmarco | F3 | [#100](https://github.com/kintsugi-spme/kintsugi/pull/100) (nella [#98](https://github.com/kintsugi-spme/kintsugi/pull/98)) | 1 | Kubernetes: posizione dei pod sui nodi, D0006 |
| 18/11 | Gianmarco | F3 | [#99](https://github.com/kintsugi-spme/kintsugi/pull/99) | 0,5 | CONTRIBUTING: PR impilate con un solo proprietario, verifica della base in CI |
| 18/11 | Gianmarco | F3 | [#98](https://github.com/kintsugi-spme/kintsugi/pull/98) | 2 | Kubernetes: overlay V3 con RabbitMQ, API asincrona e worker |
| 18/11 | Gianmarco | F3 | [#101](https://github.com/kintsugi-spme/kintsugi/pull/101) | 1 | Kubernetes: sonde di liveness e readiness dell'API, valori da parametri.yaml |
| 20/11 | Gianmarco | F3 | [#103](https://github.com/kintsugi-spme/kintsugi/pull/103) (nella [#102](https://github.com/kintsugi-spme/kintsugi/pull/102)) | 1,5 | Misura a vuoto dei tempi di avvio: avvio.py e tabella nel diario |
| 20/11 | Gianmarco | F3 | [#104](https://github.com/kintsugi-spme/kintsugi/pull/104) (nella [#102](https://github.com/kintsugi-spme/kintsugi/pull/102)) | 2 | Kubernetes: KEDA e overlay V5, make keda e make v5 |
| 21/11 | Gianmarco | F3 | [#102](https://github.com/kintsugi-spme/kintsugi/pull/102) | 2 | Kubernetes: richieste e limiti di CPU e memoria per ogni pod |
| 22/11 | Francesco | F3 | [#105](https://github.com/kintsugi-spme/kintsugi/pull/105) | 3,5 | Kubernetes: V4a e V4s con CloudNativePG, make v4a, make v4s e make cnpg |
| 22/11 | Francesco | F3 | [#106](https://github.com/kintsugi-spme/kintsugi/pull/106) | 1,5 | Diario più leggero: registro delle PR, voce solo quando serve, niente diari delle revisioni |
| 24/11 | Gianmarco | F3 | [#107](https://github.com/kintsugi-spme/kintsugi/pull/107) | 3 | Kubernetes: verifica dei criteri di F3 con make verifica |
| 24/11 | Francesco | F4 | [#134](https://github.com/kintsugi-spme/kintsugi/pull/134) | 1,5 | Banco di prova: tempo di servizio di 0,05 s in tutte le versioni, decisione D0018 |
| 24/11 | Francesco | F4 | [#135](https://github.com/kintsugi-spme/kintsugi/pull/135) (nella [#134](https://github.com/kintsugi-spme/kintsugi/pull/134)) | 3 | Banco di prova: Toxiproxy tra applicazione e database in tutte le versioni |
| 24/11 | Francesco | F4 | [#136](https://github.com/kintsugi-spme/kintsugi/pull/136) (nella [#134](https://github.com/kintsugi-spme/kintsugi/pull/134)) | 2,5 | Banco di prova: Prometheus e kube-state-metrics sul nodo dati, decisione D0019 |
| 25/11 | Gianmarco | F4 | [#137](https://github.com/kintsugi-spme/kintsugi/pull/137) | 2 | CI: controllo dei manifest Kubernetes e regola sui controlli di ogni PR |
| 26/11 | Gianmarco | F4 | [#138](https://github.com/kintsugi-spme/kintsugi/pull/138) | 1 | Harness: reset verificato prima di ogni run (V1, V2, V3), make reset |
| 26/11 | Francesco | F4 | [#139](https://github.com/kintsugi-spme/kintsugi/pull/139) | 3 | Banco di prova: JMeter a ritmo costante per W1 e W3, decisione D0020 |
| 26/11 | Francesco | F4 | [#140](https://github.com/kintsugi-spme/kintsugi/pull/140) (nella [#139](https://github.com/kintsugi-spme/kintsugi/pull/139)) | 3 | Banco di prova: profilo W2 con JMeter e controllo del ritmo per un profilo |
| 26/11 | Francesco | F4 | [#141](https://github.com/kintsugi-spme/kintsugi/pull/141) (nella [#139](https://github.com/kintsugi-spme/kintsugi/pull/139)) | 2 | Banco di prova: guasti F2, F3 e F4 dal nodo, criterio 2 di F4 (ritmo con il database fermo su V1) |
| 26/11 | Francesco | F4 | [#142](https://github.com/kintsugi-spme/kintsugi/pull/142) (nella [#139](https://github.com/kintsugi-spme/kintsugi/pull/139)) | 2 | Banco di prova: guasto F7 (blocco di una copia dell'API) e V2 con le sonde standard |
| 26/11 | Francesco | F4 | [#143](https://github.com/kintsugi-spme/kintsugi/pull/143) (nella [#139](https://github.com/kintsugi-spme/kintsugi/pull/139)) | 2 | Banco di prova: guasto F5 (latenza verso il database con Toxiproxy), latenza e durata in parametri.yaml |
| 27/11 | Francesco | F4 | [#145](https://github.com/kintsugi-spme/kintsugi/pull/145) | 3 | Guasto F5: latenza a 100 ms perché ogni ordine fa 4 scambi con il database (k misurato), decisione D0021 |
| 27/11 | Gianmarco | F4 | [#146](https://github.com/kintsugi-spme/kintsugi/pull/146) | 2 | Analisi: fermo e ripristino anche del completamento (accettato e salvato in tempo), da db.csv e ts_nodo |
| 27/11 | Gianmarco | F4 | [#147](https://github.com/kintsugi-spme/kintsugi/pull/147) (nella [#146](https://github.com/kintsugi-spme/kintsugi/pull/146)) | 1 | Harness: esportazione di fine run (database, coda dei falliti, eventi, Prometheus) con rielaborazione dei falliti |
| 27/11 | Gianmarco | F4 | [#148](https://github.com/kintsugi-spme/kintsugi/pull/148) (nella [#146](https://github.com/kintsugi-spme/kintsugi/pull/146)) | 3 | Harness: un run completo con un solo comando (make run), guasto al minuto 2 e ripristino riconosciuto durante il run |
| 29/11 | Francesco | F4 | [#150](https://github.com/kintsugi-spme/kintsugi/pull/150) | 1 | Analisi: ritmo.py non va più in errore con richieste dopo la fine del profilo, le conta ed esce con codice 1 |
| 30/11 | Gianmarco | F4 | [#151](https://github.com/kintsugi-spme/kintsugi/pull/151) | 3 | Misura della capacità di V1, V2, V3, V4a e V4s, ritmi di W1 e W3 e soglia di CPU del Mac, decisione D0022 |
| 01/12 | Gianmarco | F4 | [#152](https://github.com/kintsugi-spme/kintsugi/pull/152) (nella [#151](https://github.com/kintsugi-spme/kintsugi/pull/151)) | 2 | Capacità di un worker (μ1) con 1, 3 e 10 worker, ritmi di W2 e soglia di KEDA, decisione D0023 |
| 01/12 | Gianmarco | F4 | [#153](https://github.com/kintsugi-spme/kintsugi/pull/153) (nella [#151](https://github.com/kintsugi-spme/kintsugi/pull/151)) | 1 | Validità di un run: sette criteri controllati a fine run, CPU del Mac in host.csv, riavvii dell'API fuori dal guasto, risparmio energetico del Mac, decisione D0024 |
| 02/12 | Francesco | F4 | [#155](https://github.com/kintsugi-spme/kintsugi/pull/155) | 1 | Run: non parte se la CPU del Mac è già alta a riposo, prima del reset (soglia del 20 %, scelta) |
| 02/12 | Francesco | F4 | [#156](https://github.com/kintsugi-spme/kintsugi/pull/156) (nella [#155](https://github.com/kintsugi-spme/kintsugi/pull/155)) | 3 | Campagna in ordine casuale a blocchi con run di controllo (campagna.py) e risultati.csv, decisione D0025 |
| 03/12 | Francesco | F4 | [#157](https://github.com/kintsugi-spme/kintsugi/pull/157) | 2 | Ripetibilità: tolleranza (10 % sulle mediane, 1 s più l'incertezza sul fermo), confronto tra due run e sequenza dei cinque run su V2, decisione D0026 |
| 03/12 | Francesco | F4 | [#158](https://github.com/kintsugi-spme/kintsugi/pull/158) (nella [#157](https://github.com/kintsugi-spme/kintsugi/pull/157)) | 2 | Verifica dei criteri di M4 con make verifica-m4 (criterio 4 in attesa delle #129 e #130) |
| 04/12 | Gianmarco | F4 | [#160](https://github.com/kintsugi-spme/kintsugi/pull/160) | 3 | V4 sotto il guasto F4: failover del database (SIGKILL al gestore del primario e cancellazione forzata del pod, eccezione di D0016), reset che ricrea il cluster di PostgreSQL, quattro run veri sotto W1 |
| 04/12 | Gianmarco | F4 | [#162](https://github.com/kintsugi-spme/kintsugi/pull/162) (nella [#160](https://github.com/kintsugi-spme/kintsugi/pull/160)) | 2 | V5 sotto W2: reset che toglie e ricrea lo ScaledObject di KEDA, V3 con 1 e 10 worker fissi (`--worker`, colonna `variante`), cinque run veri sotto W2 |
| 07/12 | Gianmarco | F4 | [#163](https://github.com/kintsugi-spme/kintsugi/pull/163) | 2 | Riscaldamento dei run da 1 minuto a 30 secondi dopo la misura della stabilità (analysis/stabilita.py, 22 run), durata del reset per versione e campagna a circa 23 ore, decisione D0027 |
| 08/12 | Gianmarco | F4 | [#164](https://github.com/kintsugi-spme/kintsugi/pull/164) | 2 | Run di F7 con le sonde standard (`--sonde`, deploy acceso dalla campagna), controllo dei periodi delle sonde prima di ogni run, ripetibilità che confronta anche la variante |
| 09/12 | Gianmarco | F4 | [#165](https://github.com/kintsugi-spme/kintsugi/pull/165) (nella [#164](https://github.com/kintsugi-spme/kintsugi/pull/164)) | 1 | Run: non parte se il risparmio energetico del Mac è acceso o non si legge, prima del reset (codice 6); campagna e sequenza si fermano senza contarlo come tentativo |
| 09/12 | Gianmarco | F4 | [#166](https://github.com/kintsugi-spme/kintsugi/pull/166) | 2 | Grafana 12.4.9 con un cruscotto del run (ordini in coda, worker, CPU e memoria per pod): `make grafana` e `make grafana-togli`, sorgente dati e cruscotto da file, test e passo nella CI, tolta prima della campagna (D0019) |
| 09/12 | Gianmarco | F4 | [#167](https://github.com/kintsugi-spme/kintsugi/pull/167) | 4 | Criterio 4 della verifica di M4 (failover di V4 con due run F4 per modalità, scalatura di V5) e `make verifica-m4` sul codice finale (71 minuti, dopo due esecuzioni che non contano): cinque criteri soddisfatti, criterio 3 (F1 su V2) fuori dalla previsione e spiegato; chiude insieme #131 e #133 perché i run sono gli stessi |
| 11/12 | Gianmarco | F5 | [#180](https://github.com/kintsugi-spme/kintsugi/pull/180) | 2 | D0026 (tolleranza di ripetibilità) accettata; in D0025 la regola per tagliare run a campagna avviata, con il formato di `tagliati`; testi superati di D0025 e del capitolo 07 sistemati (#168) |
| 11/12 | Gianmarco | F5 | [#181](https://github.com/kintsugi-spme/kintsugi/pull/181) | 2 | `make stato-campagna`: run validi per configurazione, tentativi scartati, confronto dei run di controllo e controllo di `tagliati` contro i run che mancano dalla coda, con i test (#169) |
| 12/12 | Francesco | F5 | [#182](https://github.com/kintsugi-spme/kintsugi/pull/182) | 1 | `risultati.csv`: coda massima (V3 e V5, da `prometheus.csv`), uscita dal Service della copia bloccata (F7) e promozione vista dello standby (F4 su V4), da `guasto.json`, con i test (#170) |
| 14/12 | Gianmarco | F5 | [#184](https://github.com/kintsugi-spme/kintsugi/pull/184) | 1,5 | Il worker dà 2 s al collegamento con il broker e poi ritenta: dopo F3 un tentativo senza risposta lo teneva fuori per più di un minuto; test, voce di diario e limite dello strumento (#183) |
| 14/12 | Gianmarco | F5 | [#185](https://github.com/kintsugi-spme/kintsugi/pull/185) | 1,5 | Prima della campagna: versioni degli strumenti e un run vero per i tipi mai provati (sovraccarico, arresto del worker e del broker, database lento), tutti validi; da un blocco visto con l'arresto del broker è nata la #183 (#171) |
| 14/12 | Gianmarco | F5 | [#187](https://github.com/kintsugi-spme/kintsugi/pull/187) | 1 | L'API tiene un solo collegamento al broker per copia anche dopo che il broker cade (in un run di F3 passavano da 3 a 23), con due test, voce di diario e limite dello strumento (#186) |
| 15/12 | Gianmarco | F5 | [#188](https://github.com/kintsugi-spme/kintsugi/pull/188) | 1 | La campagna è creata (seme 820000650, commit `bb2017d`) e il blocco 1 è fatto: 20 run validi su 20, nessuno scartato; voce di diario con seme, commit e risultato (#173) |
| 16/12 | Gianmarco | F5 | [#189](https://github.com/kintsugi-spme/kintsugi/pull/189) | 1 | Fatti i primi quattro blocchi della campagna: 75 run validi su 220, nessun run della campagna scartato; voce di diario con i controlli, il tentativo scartato per CPU alta e la notte con il Mac senza corrente (#173) |
| 17/12 | Francesco | F5 | [#190](https://github.com/kintsugi-spme/kintsugi/pull/190) | 1,5 | `analysis/configurazioni.py`: per ogni configurazione della matrice run validi, mediana e intervallo interquartile di fermi, ordini falliti e persi, mediane, worker-secondi e coda massima, in `configurazioni.csv` e in Markdown, con i test (#176) |
| 18/12 | Gianmarco | F5 | [#191](https://github.com/kintsugi-spme/kintsugi/pull/191) | 1 | Fatti i blocchi 5-8 della campagna: 136 run validi su 220, 84 in coda; punto di controllo dopo il blocco 6 con la decisione di continuare senza tagliare; un run scartato per CPU alta e rifatto valido (#174) |
| 18/12 | Gianmarco | F5 | [#192](https://github.com/kintsugi-spme/kintsugi/pull/192) | 1 | Campagna finita: 220 run validi su 220, nessun taglio, nessun ordine perso, 6 tentativi scartati per CPU alta; versioni ricontrollate (kubectl v1.34.1 invece di v1.37.1), risultati.csv rigenerato e copia di sicurezza dei dati (#175) |
| 19/12 | Gianmarco | F5 | [#193](https://github.com/kintsugi-spme/kintsugi/pull/193) | 0,5 | La fine di M5 passa dal 16/12 al 23/12, ultimo giorno di S9, nella tabella delle milestone, nella roadmap, nel diagramma di Gantt, nel report e nel README: al punto di controllo della campagna (#174) era stata fissata al 20/12, poi spostata al 23/12 su proposta di Francesco |
| 20/12 | Gianmarco | F5 | [#194](https://github.com/kintsugi-spme/kintsugi/pull/194) | 2 | Comando per archiviare e ripristinare una cartella di `data/` con la somma di controllo (`harness/archivio`, `make archivia`, `make ripristina`), con venti test e un passo nella CI; posto e istruzioni in `data/README.md`; archiviate le due verifiche di M4; voce di diario (#172) |
| 20/12 | Gianmarco | F6 | [#195](https://github.com/kintsugi-spme/kintsugi/pull/195) | 1 | La prova AWS (M3b), scaduta il 02/12 senza essere fatta, passa dopo M5: M3b a S10 · 30/12 e M6 a S11 · 06/01/2027, in tabelle, roadmap, diagramma di Gantt e README; nei capitoli il riferimento alla «prova di S6» diventa «prova di M3b». PR impilata sulla #193 (#178) |
| 21/12 | Gianmarco | F5 | [#196](https://github.com/kintsugi-spme/kintsugi/pull/196) | 6 | Analisi preliminare di RQ1-RQ5: cinque voci di diario, una per domanda di ricerca, con previsione del capitolo, misurato (mediana e IQR) e scarti spiegati o «non spiegata»; trovati due run che la mediana nasconde (V1 con F4 fermo 65,7 s, V4s fermo 5,1 s) (#177) |
| 22/12 | Gianmarco | F6 | [#197](https://github.com/kintsugi-spme/kintsugi/pull/197) | 3 | Decisione D0028 (accettata il 23/12): sessioni AWS complete (2 o 3) dopo la prova di M3b, con costi stimati (circa 8,4-14,4 dollari in tutto), ore e riapertura dopo la prova; voce di diario sui costi e i loro limiti (#178) |
| 23/12 | Gianmarco | F5 | [#198](https://github.com/kintsugi-spme/kintsugi/pull/198) | 1 | Verifica dei criteri di M5, tutti e tre soddisfatti: 220 run validi su 220, `analysis/risultati.py` che esce con 0 e decisione sulla fase AWS accettata (D0028, #197) (#179) |
| 28/12 | Gianmarco | F6 | [#208](https://github.com/kintsugi-spme/kintsugi/pull/208) | 2 | Prova del cluster AWS: creato in 19 min 31 s, disco EBS e ALB provati, distrutto in 13 min 54 s, pulizia con codice 0 (#111) |
| 28/12 | Gianmarco | F6 | [#199](https://github.com/kintsugi-spme/kintsugi/pull/199) | 1 | Account AWS aperto: piano gratuito con EKS incluso, 120 dollari di crediti, regione Stoccolma, allarme di budget attivo; scritti gli scostamenti dalla issue (piano gratuito invece di Paid, ruolo con permessi pieni invece di un utente limitato) e aggiornata la fase F6 del piano (#108) |
| 28/12 | Gianmarco | F6 | [#200](https://github.com/kintsugi-spme/kintsugi/pull/200) | 1 | File `eksctl` del cluster della prova AWS (`deploy/aws/cluster.yaml`) con README, sette prove e un passo nella CI; D0009 aggiornata: Stoccolma invece dell'Irlanda, `m7i-flex.large` per la sola prova perché il piano gratuito rifiuta le `m5`, nessun NAT gateway (#109) |
| 28/12 | Gianmarco | F6 | [#201](https://github.com/kintsugi-spme/kintsugi/pull/201) | 1 | Script che elenca, senza cancellare, le risorse AWS rimaste a pagamento (`deploy/aws/pulizia.sh`), con ventuno prove senza account; sull'account vuoto esce con 0 in 12 s (#110) |
| 28/12 | Gianmarco | F6 | [#207](https://github.com/kintsugi-spme/kintsugi/pull/207) | 2 | Piano delle sessioni AWS (`report/piano-sessioni-aws.md`): 10 giri di 7 configurazioni in due sessioni su `m7i-flex.large`, parametri dell'ALB, criteri per partire e fermarsi, costo stimato circa 7 dollari; guasto F6 non eseguito; aggiornate D0009 e D0028 (#202) |
| 28/12 | Gianmarco | F6 | [#209](https://github.com/kintsugi-spme/kintsugi/pull/209) | ? | V2 e V3 pronte per EKS: manifest per AWS con le sole differenze dichiarate, quattro macchine in tre zone, ALB interno, dischi EBS, immagine nel registro, comandi per accendere e distruggere; provate su kind, sul cluster vero con la prova generale (#203) |
