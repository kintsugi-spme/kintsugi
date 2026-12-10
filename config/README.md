# Valori numerici del progetto

`parametri.yaml` contiene i numeri che definiscono gli esperimenti: tempi e soglie, carichi, struttura di un run, matrice dei run, obiettivo di disponibilità, valori di KEDA. Ogni numero è scritto qui una sola volta e il resto del progetto lo legge, invece di ripeterlo a mano nei vari file.

## Perché sta qui e non in `docs/`

Perché questi numeri non sono solo del documento: sono i parametri degli esperimenti. Il documento li descrive, ma li devono usare anche gli strumenti che li eseguono. Tenerli in `docs/` farebbe sembrare che servano soltanto al PDF.

## Dove si usa

| Dove | Come | Stato |
|---|---|---|
| Documento di architettura e relazione di sintesi (`docs/`) | `\parametro{chiave}` nei file LaTeX; `docs/scripts/parametri.py` scrive le macro a ogni `make` | in uso |
| `README.md` e `report/fasi-e-milestone.md` | numero tra due marcatori (esempio in `docs/README.md`); `make controlla` (in `docs/`) verifica che coincida | in uso |
| Banco di misura (`harness/`, fase F4) | legge la matrice per sapere quali run lanciare e la struttura di un run (riscaldamento, minuto del guasto, tetti) | previsto |
| Docker Compose (`deploy/compose/`) | il `Makefile` legge la deadline dell'API (`tempi.deadline_api_s`) e il tempo di servizio (`tempi.tempo_servizio_s`) e li passa ai container come `DEADLINE_S` e `SERVICE_TIME_S` | in uso |
| Client provvisorio (`harness/client/`) | legge il timeout del client (`tempi.timeout_client_s`), se non si passa `--timeout` | in uso |
| Reset prima di ogni run (`harness/reset/reset.py`) | legge le copie dell'API (`versioni.copie_api`) e dei worker (`versioni.worker_v3`) per sapere come deve essere la versione dopo il reset | in uso |
| Manifest Kubernetes (`deploy/k8s/`) | `deploy/k8s/parametri.py` scrive `base/parametri.env` e un ConfigMap generato dà ai pod la deadline dell'API (`tempi.deadline_api_s`) e il tempo di servizio di API e worker (`tempi.tempo_servizio_s`, D0018); gli overlay V2 e V3 leggono da lì le copie dell'API (`versioni.copie_api`) e dei worker (`versioni.worker_v3`) | in uso |
| Manifest Kubernetes: sonde dell'API (`deploy/k8s/base/`) | `deploy/k8s/parametri.py` scrive nello stesso `parametri.env` timeout, soglia e periodi (`sonde.*`); `base/kustomization.yaml` li copia nelle sonde dell'API con `replacements`. Si usa la configurazione «veloce»; la «standard» è già nel ConfigMap, per il guasto F7 | in uso |
| Manifest Kubernetes: KEDA (`deploy/k8s/overlays/v5/`) | `deploy/k8s/parametri.py` scrive nello stesso `parametri.env` i worker da 1 a 10 (`versioni.worker_v5_*`) e i valori di KEDA (`keda.*`); `overlays/v5/kustomization.yaml` li copia nello ScaledObject con `replacements`. La soglia in ordini per worker è provvisoria fino a F4 | in uso |
| Manifest Kubernetes: osservabilità (`deploy/k8s/osservabilita/`) | `deploy/k8s/parametri.py` scrive `osservabilita/prometheus.yml` da `prometheus.modello.yml`, con l'intervallo di raccolta (`osservabilita.intervallo_raccolta_s`, D0019) | in uso |
| Grafana (`deploy/k8s/grafana/`, #115) | `deploy/k8s/parametri.py` scrive `grafana/sorgente.yml` da `sorgente.modello.yml` con lo stesso intervallo di raccolta, il passo più fitto dei grafici | in uso |
| Guasto F5 (`harness/faults/latenza.py`) | legge latenza e durata (`guasti.f5_latenza_ms`, `guasti.f5_durata_s`), se non si passano `--latenza-ms` e `--durata` | in uso |
| Analisi: fermo e ripristino (`analysis/fermo.py`) | legge i secondi consecutivi (`run.ripristino_secondi_consecutivi`) e la soglia del 99% (`tempi.soglia_secondo_disponibile_percentuale`); per il completamento anche il limite (`tempi.limite_completamento_s`) e quelli della sensibilità (`tempi.limite_completamento_sensibilita_s`, con `--sensibilita`) | in uso |
| Run completo (`harness/run/run.py`) | legge la sezione `run` (riscaldamento, riferimento, minuto del guasto, osservazione dopo il ripristino, tetti, durata senza guasti) e la soglia del 99% per riconoscere il ripristino durante il run, il timeout del client (`tempi.timeout_client_s`) per sapere quali richieste sono già nel log di JMeter, il tempo massimo di `kubectl` nel controllo della coda (`run.tempo_massimo_kubectl_s`) e, prima del reset, la soglia e la durata della misura della CPU del Mac a riposo (`run.cpu_riposo_massima_percentuale`, `run.cpu_riposo_misura_s`, #154) | in uso |
| Esportazione di fine run (`harness/esporta/esporta.py`) | legge l'intervallo di raccolta di Prometheus (`osservabilita.intervallo_raccolta_s`) come passo delle serie esportate e, in V3 e V5, il tempo massimo di attesa della coda `ordini` vuota prima di leggere il database (`run.attesa_coda_vuota_s`) e il tempo massimo di ogni comando `kubectl` (`run.tempo_massimo_kubectl_s`). Senza PyYAML esce con un messaggio, a meno che si passino `--attesa-coda-s`, `--passo-s` e `--tempo-massimo-kubectl-s`: nessun valore di riserva nel codice | in uso |
| Analisi: ritmo inviato (`analysis/ritmo.py`) | legge la tolleranza sul ritmo del client (`carichi.ritmo_tolleranza_percentuale`), se non si passa `--tolleranza` | in uso |
| Sonde accese prima di un run (`harness/run/run.py`; #161, D0007) | i periodi di readiness e liveness delle due configurazioni (`sonde.sonda_veloce_*`, `sonde.sonda_standard_*`), per confrontarli con quelli del Deployment `api` sul cluster: se non coincidono il run non parte | in uso |
| Validità di un run (`analysis/validita.py`, `harness/run/run.py`; #125) | `validita.py` legge la tolleranza sul ritmo (`carichi.ritmo_tolleranza_percentuale`), la soglia e la finestra di CPU del computer (`capacita.soglia_cpu_computer_percentuale`, `capacita.cpu_finestra_s`, D0022) e il buco più lungo ammesso nel campionamento della CPU, cioè lo stop del Mac (`run.host_buco_massimo_s`) | in uso |
| Scalata della capacità (`harness/jmeter/carico.py`, `harness/capacita/scalata.py`, `analysis/capacita.py`; #127, D0022) | `carico.py --profilo gradini` legge la durata di un gradino (`capacita.durata_gradino_s`); `analysis/capacita.py` legge i secondi di assestamento (`capacita.assestamento_gradino_s`), la tolleranza sul ritmo (`carichi.ritmo_tolleranza_percentuale`) la soglia del 99% (`tempi.soglia_secondo_disponibile_percentuale`), la crescita massima della coda (`capacita.crescita_coda_massima_percentuale`), la finestra e la soglia di CPU del computer (`capacita.cpu_finestra_s`, `capacita.soglia_cpu_computer_percentuale`); `capacita.capacita_*_ordini_s` sono le capacità misurate e `carichi.w1_ritmo_ordini_s`, `carichi.w3_ritmo_*_ordini_s` i ritmi che ne derivano (`docs/scripts/parametri.py` controlla che restino coerenti) | in uso |
| Capacità dei worker (`harness/capacita/svuotamento.py`, `analysis/capacita_worker.py`; #128, D0023) | `svuotamento.py` legge quanti ordini mettere in coda e a che ritmo (`capacita.svuotamento_ordini_in_coda`, `svuotamento_ritmo_riempimento_ordini_s`) e `capacita_worker.py` le finestre di misura (`capacita.svuotamento_*`), la tolleranza sul ritmo e la soglia di CPU. Le capacità misurate (`capacita.mu1_ordini_s`, `capacita_3_worker_ordini_s`, `capacita_10_worker_ordini_s`), i ritmi di W2 (`carichi.w2_ritmo_*`) e la soglia di KEDA (`keda.soglia_ordini_per_worker`) li controlla `docs/scripts/parametri.py` | in uso |
| Campagna e risultati (`harness/campagna/campagna.py`, `analysis/risultati.py`; #126, D0025) | `campagna.py` legge la matrice (`matrice`: il piano, con il totale uguale a `run_totali`), la durata di un blocco, il run di controllo e i tentativi massimi di un run non valido (`campagna.*`), e i ritmi dei carichi da passare a `run.py` (`carichi.w1_ritmo_ordini_s`, `carichi.w3_ritmo_*_ordini_s`, `capacita.mu1_ordini_s`); `risultati.py` legge i secondi consecutivi e la soglia del ripristino, il limite di completamento, riscaldamento e riferimento (`run.*`) e la finestra del costo di W2 (`carichi.w2_inizio_picco_minuto`, `carichi.w2_finestra_costo_min`, con il passo di Prometheus `osservabilita.intervallo_raccolta_s`) | in uso |
| Ripetibilità (`analysis/ripetibilita.py`, `harness/campagna/sequenza.py`; #131, D0026) | `ripetibilita.py` legge la tolleranza sulle mediane e quella sul fermo (`ripetibilita.*`) e, attraverso `risultati.py`, le stesse chiavi di `risultati.csv`; `sequenza.py` lancia i cinque run su V2 sotto W1 come `campagna.py` | in uso |
| Stabilità dopo il reset (`analysis/stabilita.py`; #132, D0027) | la tolleranza sulle mediane (`ripetibilita.tolleranza_mediane_percentuale`); i tempi di riscaldamento e riferimento li prende da `meta.json` del run, non da qui | in uso |
| Verifica dei criteri di M4 (`harness/campagna/verifica_m4.py`, `make verifica-m4`; #133) | i ritmi e le chiavi di `campagna.py` per i run, la tolleranza sulle mediane (`ripetibilita.tolleranza_mediane_percentuale`) anche per confrontare la capacità dei worker rimisurata con `capacita.mu1_ordini_s`, `capacita.capacita_3_worker_ordini_s` e `capacita.capacita_10_worker_ordini_s`; il minimo di worker di V5 (`versioni.worker_v5_min`) per il criterio 4 | in uso |
| Analisi: calcoli di fine campagna (`analysis/`) | la sensibilità a 1 s e 5 s su tutti i run della campagna (F7): per un run c'è già `fermo.py --sensibilita` | previsto |

Le righe «previsto» e «da decidere» sono possibilità, non ancora scelte.

## Regole

Sono in testa a `parametri.yaml`: una chiave per significato, un numero entra solo se compare in più punti o cambia dopo F4, niente macro dove il testo è congelato o è storia.

## Come si usa

- Cambiare un numero: si modifica `parametri.yaml`, poi `make` in `docs/` rigenera le macro e `python3 docs/scripts/parametri.py controlla` verifica i Markdown (con `--fix` li corregge).
- Vedere chiavi e valori: `python3 docs/scripts/parametri.py elenca`.
- Serve PyYAML: `pip install pyyaml`.
