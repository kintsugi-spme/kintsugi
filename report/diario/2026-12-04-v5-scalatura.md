# 2026-12-04 — V5 sotto W2: scalatura dei worker, reset e costo; V3 con 1 e 10 worker

**Chi:** Gianmarco · **Fase:** F4 · **Durata:** 2 h · **Issue:** #130 · **PR:** #162

## Cosa e perché

V5 è V3 con KEDA, l'autoscaler che aggiunge e toglie worker in base agli ordini in coda (D0015): lo ScaledObject `worker` (`deploy/k8s/overlays/v5`) va da `versioni.worker_v5_min` (1) a `worker_v5_max` (10) worker con la soglia di 35 ordini per worker (#128), e KEDA crea per lui un autoscaler di Kubernetes, `keda-hpa-worker`. In F3 era stata provata solo a mano con i worker rallentati; nella campagna ha i run «W2 V5» che `run.py` rifiutava, perché il reset non sapeva riportarla al minimo.

Il problema del reset: dopo un picco l'autoscaler tiene accesi i worker per `keda.attesa_prima_di_togliere_s` (60 s, la finestra di stabilità), e il reset deve riportarli al minimo. Il reset di V3 spegne i worker (a 0) mentre ricrea il database e svuota le code, e li riaccende alla fine; ma con lo ScaledObject acceso KEDA, che ha il minimo a 1, ne riaccende uno da solo entro 30 s (`keda.controllo_keda_da_0_a_1_s`), cioè nel mezzo della pulizia (prova 3 qui sotto).

Cambiano quattro cose:

- **Reset di V5** (`harness/reset/reset.py`): prima di spegnere l'API e i worker toglie lo ScaledObject (KEDA cancella da solo il suo autoscaler) e ne tiene la definizione presa dal cluster acceso (nome, etichette e `spec`, senza le annotazioni: una pausa di KEDA non resta). Poi il reset è quello di V3, con i worker riaccesi al minimo, e alla fine ricrea lo ScaledObject. Se un passo nel mezzo fallisce, lo ScaledObject si ricrea lo stesso, perché V5 non resti senza autoscaler. I controlli in più: lo ScaledObject pronto e non in pausa, minimo e massimo come in `config/parametri.yaml`, l'autoscaler presente con gli stessi limiti. Se lo ScaledObject non c'è, il reset si ferma prima di toccare il cluster e dice di rifare `make v5`.
- **`run.py` accetta V5**, senza guasti: nella campagna V5 ha solo i run sotto W2.
- **Campagna**: i run «W2 V5» ora si possono lanciare.
- **V3 con 1 e 10 worker fissi** (05/12), i due riferimenti di RQ5 nella matrice («W2 V3 1 worker», «W2 V3 10 worker»). La #130 non li elenca, ma D0025 li assegna alla #129 e alla #130 e nessuna altra issue li copriva. Il deploy resta quello di `make v3`, con 3 worker:
  - `reset.py --worker N` (solo V3, da 1 a `versioni.worker_v5_max`) accende N worker e ne controlla N;
  - `run.py --worker N` lo passa al reset, scrive `variante` in `meta.json` («1 worker») e la mette nel nome del run: `V3-1w-nessuno-W2-r1`, `V3-10w-nessuno-W2-r1`. Serve perché la campagna trova la cartella di un run dalla fine del nome, e «V3 1 worker r1» e «V3 3 worker r1» avrebbero lo stesso nome. Con 3 worker il nome resta quello di sempre;
  - la campagna legge il numero dalla configurazione e passa `--worker`. Tra due run di V3 con worker diversi non rifà `make`: i worker li porta al numero giusto il reset del run;
  - `risultati.csv` ha la colonna `variante`, vuota per i run senza variante. Si chiama `variante` e non `worker` perché la userà anche la #161 (le sonde standard di F7);
  - `make reset` e `make run` hanno `WORKER=`.

## Risultato

**1. Run veri sotto W2** (μ1 = 17,7: 8,85 ordini al secondo, picco a 88,5 per 60 s dal minuto 2), il 04/12 dalle 19:14 alle 19:52, sul MacBook M5 a corrente con il coperchio aperto: due su V5 e uno di controllo su V3 con i suoi 3 worker. I run sono in `data/prova-v5-130/`, fuori da git e fuori dalla campagna. I comandi:

    make -C deploy/k8s v5 PYTHON=python3.14
    python3.14 harness/run/run.py --versione V5 --carico W2 --mu1 17.7 --ripetizione 1 --ambiente prova-v5-130

Tutti e tre sono `completato`, con tutti e sette i criteri di validità rispettati (ritmo: scarto massimo 0,6 %), nessun pod `OOMKilled` e tutti gli 11151 ordini salvati in tempo. Istanti in secondi dall'inizio del picco.

| Run | Reset prima del run | KEDA chiede 5 worker (pronti) | KEDA chiede 10 worker (pronti) | Di nuovo 1 worker | Coda massima | Coda vuota | Worker-secondi |
|---|---|---|---|---|---|---|---|
| V5 r1 (`20261204-181409-V5-nessuno-W2-r1`) | 13,0 s | +13,5 s (+14,0 s) | +28,5 s (+29,1 s) | +88,6 s | 994 a +25 s | +45 s | 1200 |
| V5 r2 (`20261204-182640-V5-nessuno-W2-r2`) | 14,4 s | +12,4 s (+12,9 s) | +27,4 s (+27,9 s) | +87,5 s | 916 a +25 s | +45 s | 1155 |
| V3 r1, 3 worker fissi (`20261204-183926-V3-nessuno-W2-r1`) | 19,3 s | — | — | — | 1992 a +65 s | +110 s | **1800** |

Gli istanti dei worker vengono da `kubectl get deploy worker -w`, annotato con l'orologio del Mac durante i run; le serie di Prometheus, ogni 5 s, danno gli stessi passi entro un campione. Coda e worker-secondi sono di Prometheus (i worker-secondi li calcola `analysis/risultati.py`, dall'inizio del picco per 10 minuti).

- **Criterio 4 di F4, seconda parte:** nel picco i worker salgono da 1 a 5 e poi a 10, e tornano a 1. Il passo è di 15 s (+13,5 → +28,5 s): l'autoscaler controlla ogni 15 s (`keda.controllo_coda_s`) e aggiunge al più 4 worker o il 100 % per volta. I worker nuovi sono pronti 0,5-0,6 s dopo la decisione.
- **Ritorno a 1:** 60 s dopo l'ultima richiesta di 10 worker (+28,5 → +88,6 s): è la finestra di stabilità. La coda era già vuota a +45 s, prima della fine del picco: 10 worker salvano circa 177 ordini al secondo, il doppio di quelli che arrivano nel picco.
- **Il costo, scomposto:** 1 worker per tutti i 600 s della finestra (600 worker-secondi), più 4 worker per 15 s (60) e 9 per circa 60 s (540): 1200.
- **Il controllo su V3 dà esattamente 1800 worker-secondi**, cioè 3 worker × 600 s: il calcolo dei worker-secondi è giusto e vale anche per V5 (punto 3 della #130).

**Scarti dalle previsioni** (capitolo «Previsioni», che non si tocca):

- `T_KEDA`, 3-20 s per i primi worker e 18-35 s per tutti e 10: misurati 12,9-14,0 s e 27,9-29,1 s (worker pronti), dentro tutti e due gli intervalli.
- Coda massima di V5, circa 80μ1 (1416 ordini): misurata 916-994. La previsione mette 20 s con un solo worker; misurati ne bastano circa 13, e 4μ1 × 13 s ≈ 920.
- Coda massima di V3 con 3 worker, circa 120μ1 (2124): misurata 1992, il 6 % in meno. Con l'API in funzione ogni worker salva circa 18,4 ordini al secondo, non 17,7 (tabella dei limiti, 01/12): (88,5 − 3 × 18,4) × 60 s ≈ 2000.
- RQ5 (la domanda di ricerca sull'autoscaling): V5 sta tra V3 con 1 worker e V3 con 10 worker, sia per la coda massima sia per il costo, come prevede il capitolo. Con i run del punto 5 (un run per configurazione, non ancora la campagna):

  | Configurazione | Coda massima | Worker-secondi |
  |---|---|---|
  | V3, 1 worker | 4195 | 600 |
  | V5 (KEDA, da 1 a 10) | 916-994 | 1155-1200 |
  | V3, 3 worker | 1992 | 1800 |
  | V3, 10 worker | 0 | 6000 |

  V5 ha circa un quarto della coda di V3 con 1 worker al doppio del costo, e un quinto del costo di V3 con 10 worker. Ha anche la metà della coda di V3 con 3 worker, a due terzi del costo.
- La stima di 1350-1650 worker-secondi per V5 della revisione del 03/11 (`2026-11-03-revisione-pr-23.md`, non nel capitolo «Previsioni») era più alta del misurato.

**2. Reset di V5 con 10 worker accesi**, il 04/12 alle 19:56, a Mac sveglio. Uno script nella cartella temporanea ha mandato ordini all'API a 90 al secondo per 35 s; finiti gli ordini, con 10 worker accesi e pronti e la coda vuota, `reset.py --versione v5` ha impiegato 13 s ed è uscito con 0. Poi, per 90 s (più della finestra di stabilità), ogni 5 s: 1 worker, l'autoscaler a 1, coda vuota.

**3. Perché il reset toglie lo ScaledObject** (subito dopo, stesso cluster):

- con lo ScaledObject acceso, `kubectl scale deploy worker --replicas=0` con la coda vuota: un worker di nuovo acceso 19 s dopo, da KEDA. Il reset spegne i worker per 13-19 s: senza togliere lo ScaledObject un worker potrebbe ripartire nel mezzo della pulizia;
- `kubectl scale deploy worker --replicas=1` subito dopo un picco, con 10 worker accesi: i worker restano a 1, e l'autoscaler scende da 10 a 1 al controllo dopo (+13 s). La finestra di stabilità ritarda la discesa dei worker, ma non riaccende quelli tolti a mano.

**4. Reset con gli ordini che arrivano ancora** (19:53, una prima prova sbagliata): lo script mandava ordini anche durante il reset. Riaccesa l'API, sono arrivati ordini nuovi e KEDA, ricreato, ha acceso altri worker: il reset è uscito con 1 dopo 15,7 s, con il motivo di ogni controllo fallito (5 worker invece di 1, 51 righe nella tabella `ordini`, 1174 messaggi in coda). Il run successivo non sarebbe partito. Nei run non succede: il carico finisce prima del reset del run dopo.

**5. Run veri di V3 con 1 e 10 worker fissi** (05/12, dalle 10:47 alle 11:12, sul MacBook M5 a corrente con il coperchio aperto), i riferimenti di RQ5. Stesso W2 dei run del punto 1, stessa cartella `data/prova-v5-130/`. I comandi, con V3 accesa da `make v3`:

    python3.14 harness/run/run.py --versione V3 --worker 1 --carico W2 --mu1 17.7 --ripetizione 1 --ambiente prova-v5-130
    python3.14 harness/run/run.py --versione V3 --worker 10 --carico W2 --mu1 17.7 --ripetizione 1 --ambiente prova-v5-130

Tutti e due sono `completato`, con tutti e sette i criteri di validità rispettati (ritmo: scarto massimo 0,6 %), nessun pod `OOMKilled` e tutti gli 11151 ordini salvati in tempo. Istanti dall'inizio del picco.

| Run | Reset prima del run | Coda massima | Coda vuota | Worker-secondi |
|---|---|---|---|---|
| V3 con 1 worker (`20261205-094706-V3-1w-nessuno-W2-r1`) | 19,7 s | 4195 a +65 s | +525 s | 600 |
| V3 con 10 worker (`20261205-095944-V3-10w-nessuno-W2-r1`) | 15,1 s | 0 in ogni campione | — | 6000 |

- **I worker-secondi sono esattamente** 1 × 600 s e 10 × 600 s, come per V3 con 3 worker (1800): il calcolo vale per ogni numero di worker fissi, e il reset ha acceso i worker chiesti per tutto il run.
- **Con 1 worker** la previsione del capitolo è una coda di (5μ1 − μ1) × 60 s = 240μ1, circa 4250 ordini: misurati 4195, l'1 % in meno. Con 18,4 ordini al secondo per worker, come per V3 con 3 worker (punto 1), il conto dà (88,5 − 18,4) × 60 ≈ 4200. Dopo il picco la coda scende di circa 9 ordini al secondo (un worker contro 8,85 in arrivo): si svuota in circa 7 minuti e mezzo, a +525 s, prima della fine del carico (+600 s).
- **Con 10 worker** la capacità (176,7 ordini al secondo, #128) è il doppio del picco: nei campioni di Prometheus, ogni 5 s, la coda non ha mai ordini in attesa.
- La mediana end-to-end (0,055 s) è quella del minuto di riferimento, prima del picco: non dice quanto hanno aspettato in coda gli ordini del picco. Con 1 worker gli ultimi ordini del picco sono arrivati con circa 4200 ordini davanti, cioè circa 7 minuti di attesa.
- Prima dei run, un reset di V3 con `--worker 10` lanciato a mano (05/12, a batteria: non è una misura) è uscito con 0 in 48,5 s, con 10 worker pronti; lo stesso comando su V5 si ferma subito («--worker vale solo per v3»), senza toccare il cluster.

**Test** senza cluster: `harness/reset` 36 (9 nuovi per V5: l'ordine dei passi, con lo ScaledObject tolto prima di spegnere i worker e ricreato dopo averli riaccesi; la definizione ricreata senza stato né annotazioni; lo ScaledObject che manca, che ferma il reset prima di toccare il cluster; lo ScaledObject ricreato anche se un passo fallisce; i controlli di KEDA), `harness/run` 76, `harness/campagna` 25, `analysis` 255. Con le varianti di V3: `harness/reset` 38 (il numero di worker dai parametri e i suoi limiti; 10 worker accesi e controllati), `harness/run` 82 (il nome e la variante del run, che nessun id sia la fine di un altro; `--worker` rifiutato fuori da V3 o a 0; la variante in `meta.json`; il reset vero chiamato con quei worker), `harness/campagna` 28 (`--worker` e nome della cartella per 1 e 10 worker, niente `--worker` per 3; i run con 1, 3 e 10 worker senza rifare `make`; le sonde standard ancora ferme), `analysis` 256 (la colonna `variante`); senza PyYAML, come nella CI, gli stessi con quelli che lo richiedono saltati.

## Problemi e limiti

- **Un run scartato: il Mac era chiuso e a batteria.** Il primo run su V5 (`data/prova-v5-130/20261204-151154-V5-nessuno-W2-r1`, alle 16:11) non vale. Il coperchio era chiuso dalle 14:13 e il Mac a batteria: dormiva e si svegliava per pochi secondi alla volta, anche con il `caffeinate -i` di `run.py` attivo («Clamshell Sleep», poi «Maintenance Sleep» e «DarkWake» in `pmset -g log`). JMeter mandava gli ordini a scatti, con finestre da 10 s senza richieste e poi 16-20 al secondo per recuperare, e il campionamento della CPU del Mac aveva 25 buchi oltre 5 s. `run.py` ha segnato il run non valido per il ritmo (56 finestre su 71 fuori da ±5 %) e per lo stop del Mac: i criteri di validità (#125) hanno fatto il loro lavoro.
  - Il run dice comunque che V5 funziona: KEDA ha chiesto 5 worker 11 s dopo l'inizio del picco e 10 a +32 s, i worker sono tornati a 1 a +145 s, nessun pod `OOMKilled`, tutti gli 11151 ordini salvati.
  - I suoi numeri però non si usano: dopo il picco ogni scatto di ordini riaccendeva da 2 a 5 worker, e il costo (2180 worker-secondi) e la coda massima (1748 ordini a +35 s) ne sono falsati.
  - Il secondo run su V5 e quello di controllo su V3 sono stati fermati a mano: con il Mac in quello stato non sarebbero valsi. Tutti e tre sono stati rifatti dalle 19:14, con il Mac a corrente e aperto (punto 1).
- **Le sonde standard di F7 restano fuori.** D0025 le fa arrivare con la #129 e la #130, nella stessa frase delle varianti di V3, ma è un altro pezzo: un guasto su V2 e un altro deploy (`make v2-sonde-standard`). Ora c'è la issue #161: finché non è fatta, la campagna si ferma al primo dei 10 run «F7 V2 sonde standard» (`campagna.py --piano` lo dice).
- **KEDA 2.21.1 su Kubernetes 1.37** è fuori dalla finestra provata dai suoi autori (tabella dei limiti, 19/11): qui ha fatto quello che il capitolo «Previsioni» si aspettava.
