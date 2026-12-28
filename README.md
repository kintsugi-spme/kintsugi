<div align="center">

# 🏺 Kintsugi
### Laboratorio di affidabilità e asincronia su Kubernetes e AWS

*Cinque architetture, sette guasti, <!-- num:run_totali -->220<!-- /num --> esperimenti: come ridondanza, code asincrone, replica dei dati ed elasticità cambiano l'impatto dei guasti su un servizio distribuito*

![Kubernetes](https://img.shields.io/badge/Kubernetes-kind%20%7C%20EKS-326CE5?logo=kubernetes&logoColor=white)
![AWS](https://img.shields.io/badge/AWS-EKS%20%2B%20ALB-FF9900?logo=amazonwebservices&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-CloudNativePG-4169E1?logo=postgresql&logoColor=white)
![RabbitMQ](https://img.shields.io/badge/RabbitMQ-Broker-FF6600?logo=rabbitmq&logoColor=white)
![KEDA](https://img.shields.io/badge/KEDA-Autoscaling-0F3F71)
![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![JMeter](https://img.shields.io/badge/JMeter-Open%20model-D22128?logo=apachejmeter&logoColor=white)
![Controlli](https://github.com/kintsugi-spme/kintsugi/actions/workflows/controlli.yml/badge.svg)

**Autori:** Terrecuso Francesco (DE5000005), Vellotti Gianmarco (DE5000041)
**Corso:** Software Project Management & Evolution — Università degli Studi di Napoli Federico II
**Docenti:** Prof. Sergio Di Martino, Prof. Luigi Libero Lucio Starace

</div>

## 1. Obiettivo

Kintsugi è un **servizio di ordini volutamente semplice**, usato come veicolo per esperimenti di affidabilità. Si iniettano guasti controllati e si misura come reagiscono cinque architetture, confrontando i risultati con **previsioni scritte prima di misurare**. Oggetto della valutazione è l'architettura, non il codice.

| | Domanda di ricerca | Confronto |
|---|---|---|
| **RQ1** | Ridondanza senza stato: quanto downtime si evita passando da 1 a N repliche? | V1 / V2 |
| **RQ2** | Sincrono o asincrono: cosa cambia in latenza end-to-end, ordini persi e recupero? | V2 / V3 |
| **RQ3** | Rilevamento: quanto dipende il ripristino dal tipo di guasto e dai parametri delle sonde? | tutte |
| **RQ4** | Ridondanza con stato: quanto downtime evita il failover, e quanti dati si perdono? | V2 / V4 |
| **RQ5** | Elasticità: l'autoscaling sulla coda dà un compromesso migliore tra coda massima e costo, durante un picco? | V3 / V5 |
| **RQ6** | Trasferibilità: quali risultati si ripetono su AWS, e perché gli altri cambiano? | locale / AWS |

> Il nome viene dall'arte giapponese di riparare la ceramica rotta con l'oro, mettendo in evidenza le crepe invece di nasconderle: ogni guasto misurato mostra dove l'architettura cede e come si ricompone.

---

## 2. Architetture

Ogni versione cambia **un solo fattore** rispetto a quella da cui deriva, così ogni differenza misurata ha una causa attribuibile. Tutte sono configurazioni dello stesso codice.

```
V1  sincrona, 1 istanza
 │  + repliche dell'API
 ▼
V2  sincrona, N repliche ─────────────────────┐
 │  + coda asincrona                          │  + database replicato
 ▼                                            ▼
V3  asincrona                                V4  failover automatico
 │  + autoscaling sulla coda                     (V4a replica asincrona · V4s sincrona)
 ▼
V5  asincrona elastica
```

| Versione | Cosa cambia | Domanda |
|---|---|---|
| **V1** | Riferimento: l'API scrive nel database e risponde | RQ1 |
| **V2** | N repliche dell'API dietro un bilanciatore | RQ1, RQ2 |
| **V3** | L'API pubblica su RabbitMQ; i worker scrivono nel database | RQ2 |
| **V4** | PostgreSQL primario + standby con failover (CloudNativePG) | RQ4 |
| **V5** | Worker scalati da KEDA sulla lunghezza della coda (confrontata anche con V3 a 1 e a 10 worker fissi) | RQ5 |

```
                  ┌─────────────────────┐
 JMeter ─────────▶│  Service / Ingress  │  (AWS: ALB)
 (modello aperto) └──────────┬──────────┘
                             ▼
                  ┌─────────────────────┐  V1 · V2 · V4: scrittura sincrona
                  │      API  × N       │────────────────────────────┐
                  └──────────┬──────────┘                            ▼
                             │ V3 · V5: publish + conferma    ┌──────────────────┐
                             ▼                                │    PostgreSQL    │
                  ┌─────────────────────┐   ┌────────────┐    │  V4: primario    │
                  │  RabbitMQ  (+ DLQ)  │──▶│ Worker × M │───▶│    └▶ standby    │
                  └──────────┬──────────┘   └─────▲──────┘    └──────────────────┘
                             │ lunghezza coda     │ V5: scala 1…M
                             └──────▶  KEDA  ─────┘
```

### L'applicazione

Un solo programma Python (FastAPI) e una sola immagine Docker, che parte come API o come worker a seconda della configurazione. Non c'è frontend: il client è JMeter, e la demo dal vivo è la dashboard Grafana.

| Endpoint | Funzione |
|---|---|
| `POST /ordini` | Riceve un ordine con ID generato dal client; `201` (sincrono), `202` (asincrono) o `503` immediato se scatta la deadline |
| `GET /healthz` | Liveness: il processo risponde (nessuna dipendenza) |
| `GET /readyz` | Readiness: l'avvio è completato |

---

## 3. Esperimenti

| Guasto | Descrizione | Classe | Versioni |
|---|---|---|---|
| **F1** | Crash di un'istanza dell'API | crash | V1, V2, V3 |
| **F2** | Crash di tutti i worker | crash | V3 |
| **F3** | Crash del broker | crash | V3 |
| **F4** | Crash del database (V4: del primario) | crash | V1–V4 |
| **F5** | Latenza verso il database (Toxiproxy) | degrado | V2, V3 |
| **F6** | Perdita di un nodo *(opzionale)* | nodo | V2, V3 |
| **F7** | Blocco di un'istanza dell'API, con due configurazioni delle sonde | blocco | V2 |

- **Iniezione realistica:** `SIGKILL` e `SIGSTOP` inviati dal nodo, non `kubectl delete pod` (che è una terminazione ordinata).
- **Carico a modello aperto** (W1 costante, W2 picco, W3 sovraccarico), per evitare la *coordinated omission*.
- **<!-- num:run_totali -->220<!-- /num --> run** in ordine casuale (circa <!-- num:ore_campagna_circa -->23<!-- /num --> ore di macchina), con reset verificato prima di ogni run.

| Ambiente | Infrastruttura |
|---|---|
| **A — locale** | kind a 3 nodi (control plane + 2 worker) su Docker Desktop |
| **B — AWS** | EKS su 2–3 zone, ALB con pod readiness gate, generatore di carico su EC2 nella stessa regione |

---

## 4. Metodo

- **SLI e SLO:** disponibilità di accettazione e di completamento con obiettivo del <!-- num:obiettivo_percentuale -->99,9<!-- /num -->% su <!-- num:finestra_giorni -->30<!-- /num --> giorni; ogni guasto si legge come quota del budget di errore consumata.
- **Previsioni preregistrate:** downtime, richieste fallite e ordini persi si prevedono con modelli espliciti e si committano prima della campagna.
- **Minacce alla validità:** interne, di costrutto, esterne e delle conclusioni, ognuna con la sua mitigazione.
- **Decisioni tracciate:** ogni scelta è un ADR nel documento di architettura.

---

## 5. Struttura del repository

```
kintsugi/
├── app/                  # API e worker (un solo codice: MODE=sync|async, ROLE=api|worker)
├── config/               # valori numerici del progetto, scritti una volta sola (vedi config/README.md)
├── deploy/
│   ├── compose/          # V1, V2 e V3 sul computer con Docker Compose (fase F2)
│   ├── k8s/
│   │   ├── base/         # schema del database; manifest comuni: database e API
│   │   └── overlays/     # v1/, v2/, v2-sonde-standard/ (solo F7), v3/, v4a/, v4s/, v5/
│   └── aws/              # infrastruttura come codice per EKS
├── harness/
│   ├── client/           # client minimo di F2 (provvisorio, prima di JMeter)
│   ├── jmeter/           # carico con JMeter: carico.jmx e carico.py (W1 e W3 a ritmo costante, W2 con il picco)
│   └── faults/           # iniezione dei guasti: F1-F4 e F7 (arresto.py), F5 (latenza.py), tempi di avvio a vuoto (avvio.py)
├── analysis/             # categorie degli ordini, fermo e ripristino, ritmo inviato, statistiche
├── data/                 # risultati dei run (non versionati)
├── docs/                 # documento di architettura (LaTeX → PDF)
└── report/
    ├── piano-sessioni-aws.md
    ├── fasi-e-milestone.md
    ├── diario/           # diario delle operazioni
    ├── diagrammi/        # grafici dei risultati
    └── presentazione/
        └── grafici/      # schemi draw.io per le slide (solo .drawio: le immagini si esportano da draw.io)
```

---

## 6. Guida rapida

### 6.1 Prerequisiti

| Strumento | Uso |
|---|---|
| Docker Desktop | Runtime dei container (5–8 GB di memoria) |
| kind, kubectl, Helm | Cluster Kubernetes locale |
| JMeter 5.5+ | Generazione del carico a modello aperto |
| Python 3.14 | Applicazione e analisi: la versione sta in `.python-version` ed è la stessa in locale, nella CI e nell'immagine Docker (D0011) |
| TeX Live + `latexmk` | Documentazione |

Per preparare l'ambiente Python (con `pyenv`, che legge `.python-version` da solo):

```bash
pyenv install 3.14
python --version
python -m venv .venv
source .venv/bin/activate
pip install -r app/requirements-dev.txt
```

`python --version` deve rispondere `3.14.x` entrando nella cartella del repository; se risponde un'altra versione, l'ambiente virtuale va ricreato.

### 6.2 Documento di architettura

```bash
cd docs
make
```

Genera due PDF: `docs/main.pdf` (architettura, decisioni (ADR), modello dei guasti, protocollo di misura, previsioni e minacce alla validità) e `docs/main-sintesi.pdf` (la versione breve per i docenti). `make sintesi` compila solo la sintesi.

### 6.3 Provare l'applicazione sul computer

V1, V2 e V3 si avviano con Docker Compose (dettagli in [`deploy/compose/README.md`](deploy/compose/README.md)):

```bash
cd deploy/compose
make v3 SERVICE_TIME_S=0.2      # oppure v1, v2
python3 ../../harness/client/cliente.py --url http://localhost:8000/ordini --richieste 100 --ritmo 10 --timeout 2
make giu                        # ferma tutto e cancella i dati
```

I test dell'applicazione:

```bash
cd app
pytest -q
```

Le prove che usano PostgreSQL e RabbitMQ veri si saltano se non si indicano i loro indirizzi (i comandi sono nelle prime righe dei file di prova); nella CI girano tutte.

### 6.4 Cluster ed esperimenti

Il cluster kind a 3 nodi e l'immagine dell'app si preparano con un comando (dettagli in [`deploy/k8s/Makefile`](deploy/k8s/Makefile)). `make v1` … `make v5` portano nei manifest i numeri di `config/parametri.yaml` e richiedono PyYAML (`pip install pyyaml`). Le copie dell'API hanno le sonde `/readyz` e `/healthz` (D0007), con i valori della configurazione «veloce» di `parametri.yaml`: `make v1` … `make v5` aspettano che siano pronte.

```bash
cd deploy/k8s
make immagine   # crea il cluster, controlla i nodi, carica kintsugi:dev
make v1         # V1 da zero sul cluster (fa anche il passo precedente, se serve)
make v2         # oppure V2, con più copie dell'API: toglie la versione accesa e riparte da zero
make v2-sonde-standard   # V2 con le sonde standard dell'API, solo per il guasto F7
make v3         # oppure V3: l'API mette gli ordini in coda (RabbitMQ), risponde 202 e i worker li salvano
make v4a        # oppure V4a: come V2, con PostgreSQL primario e standby (CloudNativePG), replica asincrona
make v4s        # oppure V4s: come V4a, con replica sincrona
make v5         # oppure V5: come V3, con i worker da 1 a 10 secondo la coda (KEDA, installato alla prima volta)
python3 ../../harness/client/cliente.py --url http://localhost:8080/ordini --richieste 100 --ritmo 10 --timeout 2
python3 ../../harness/jmeter/carico.py --ritmo 50 --durata 180 --uscita <cartella>/client.csv   # JMeter 5.5 o più
python3 ../../harness/jmeter/carico.py --profilo w2 --mu1 17.7 --uscita <cartella>/client.csv   # W2: base, picco, base
make osservabilita  # Prometheus e kube-state-metrics sul nodo dati (D0019); lo fanno anche make v1 … make v5
make grafana    # un cruscotto per guardare un run, su http://localhost:3000; non serve alle misure: con Grafana accesa un run non parte (make grafana-togli)
make togli      # toglie la versione accesa, dati compresi; il cluster, l'operatore di V4, KEDA e l'osservabilità restano
make verifica   # i criteri di F3: V1-V3 funzionano e un crash F1 dà fermo e ripristino con i millisecondi (circa 10 minuti)
make verifica-m4   # i cinque criteri di F4, prima della campagna; file e riassunto in data/verifica-m4-<ora>/ (circa 70 minuti)
make reset VERSIONE=v2   # riporta la versione accesa allo stato iniziale e lo verifica (V1-V5): code e tabelle vuote, pod ricreati
make run VERSIONE=V2 GUASTO=F1 CARICO=W1 RITMO=20   # un run completo (V1-V5): reset, JMeter, guasto, esportazione e analisi in data/locale/
make run VERSIONE=V3 WORKER=10 CARICO=W2 MU1=17.7    # V3 con 1 o 10 worker fissi (i riferimenti di V5): li accende il reset
make stato-campagna   # a che punto è la campagna: run validi per configurazione, scarti e run di controllo (tra un blocco e l'altro)
make giu        # cancella il cluster
```

`make v4a` e `make v4s` installano anche l'operatore CloudNativePG e `make v5` installa KEDA, se mancano, alla versione fissata nel `Makefile`. Gli esperimenti arrivano con le milestone M3–M4.

---

## 7. Roadmap

| Milestone | Scadenza | Obiettivo |
|---|---|---|
| **M1** | 04/11/2026 | Architettura, decisioni, previsioni |
| **M2** | 11/11/2026 | Applicazione minima V1–V3 |
| **M3** | 25/11/2026 | V1–V3 su kind a 3 nodi; primo guasto misurato |
| **M4** | 09/12/2026 | Banco di prova completo; failover di V4 e scalatura di V5 verificati |
| **M5** | 23/12/2026 | Campagna di misura locale (<!-- num:run_totali -->220<!-- /num --> run) |
| **M3b** | 30/12/2026 | Prova AWS: account e allarme di budget, cluster creato e distrutto, costi noti |
| **M6** | 06/01/2027 | Sessioni su AWS |
| **M7** | 13/01/2027 | Consegna |

Avanzamento: [milestone su GitHub](https://github.com/kintsugi-spme/kintsugi/milestones).

---

## 8. Contribuire

1. Ogni attività parte da una **issue** assegnata a una milestone.
2. Lo sviluppo avviene su un branch breve (`feat/`, `fix/`, `docs/`, `ci/`, `exp/`).
3. Le modifiche rientrano in `main` tramite **pull request** rivista dall'altro autore.
4. Ogni decisione architetturale diventa un **ADR** in `docs/chapters/decisioni/`.

Segnalazioni, domande e idee sono benvenute nelle [Discussions](https://github.com/kintsugi-spme/kintsugi/discussions); le modifiche di chi non è un autore si accettano dopo la presentazione del progetto. Le regole sono in [`CONTRIBUTING.md`](CONTRIBUTING.md).

---

## 9. Licenza

- **Codice** (`app/`, `deploy/`, `harness/`, `analysis/` e gli script): [MIT](LICENSE).
- **Documentazione** (`docs/`, `report/` e i file Markdown): [CC BY 4.0](LICENSE-DOCS.md). Chi la riusa deve citare gli autori.
