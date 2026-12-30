# Piano delle sessioni AWS (M6)

*Quali run si fanno su AWS, su quali macchine, in che ordine e quando ci si ferma. Scritto prima di qualsiasi misura su AWS (issue #202). La scelta di fare le sessioni è in D0028 (quante sessioni fare su AWS), macchine e regione in D0009 (strumenti e regione per AWS).*

## In breve

| Cosa | Valore |
|---|---|
| Configurazioni | 7 |
| Giri | <!-- num:aws_giri -->10<!-- /num --> (un giro = un run per configurazione), <!-- num:aws_giri_per_sessione -->5<!-- /num --> per sessione |
| Run in tutto | <!-- num:aws_run_totali -->70<!-- /num --> |
| Sessioni | 2, più una prova generale che non conta come misura |
| Macchine | <!-- num:aws_nodi -->3<!-- /num --> nodi, uno per zona, e una per JMeter: tutte `m7i-flex.large` |
| Regione | Stoccolma (`eu-north-1`) |
| Durata di una sessione | circa 5 ore (stima) |
| Costo | circa 3 USD a sessione, circa 7 USD in tutto (stima), dai crediti |

## Configurazioni

Sono quelle di D0028, con gli stessi ordini al secondo del locale: si confrontano gli stessi esperimenti.

| Configurazione | A cosa serve | Durata in locale |
|---|---|---|
| V2, carico W1, senza guasti | riferimento | 5,2 min |
| V3, carico W1, senza guasti | riferimento | 5,2 min |
| V2, W1, guasto F1 (crash dell'API) | prima parte della previsione di RQ6: il fermo è più lungo su AWS | 4,2 min |
| V3, W1, guasto F1 | lo stesso con la coda | 4,2 min |
| V3, W1, guasto F2 (crash di un worker) | seconda parte: zero ordini persi | 4,2 min |
| V3, W1, guasto F3 (crash del broker) | seconda parte: zero ordini persi | 4,2 min |
| V3, carico W2, senza guasti | la coda assorbe il picco | 12,2 min |

La durata è la mediana tra l'inizio di un run e quello del successivo nella campagna locale, cambio di versione compreso. Un giro fa 39,4 minuti.

**Il guasto F6 (perdita di un nodo) non si fa.** È facoltativo e primo nel piano di taglio; il tempo va alle ripetizioni. Il limite resta dichiarato nel capitolo sulla validità.

## Ordine

- **A giri:** ogni giro contiene le 7 configurazioni in ordine casuale, con un seme salvato. In locale (D0025, ordine e blocchi) i run sono mescolati tutti insieme. Qui no, perché una sessione può interrompersi: a giri, ogni configurazione ha circa lo stesso numero di run e ogni sessione le contiene tutte.
- **Run di controllo:** V2 con W1 senza guasti, all'inizio di ogni sessione, fuori dal totale. Confrontato con quello dell'altra sessione dice se l'ambiente è cambiato (tolleranza di D0026).
- **Run non validi:** in fondo alla coda della sessione, al massimo tre tentativi, come in locale.
- **Stesso commit** per tutte e due le sessioni.

## Macchine e nodi

- **`m7i-flex.large`** (2 vCPU, 8 GiB) anche per le misure. Il piano gratuito rifiuta le `m5`, e il piano a pagamento non si può annullare.
- **Il limite:** AWS garantisce il 40 % della CPU e promette il 100 % per il 95 % del tempo su 24 ore. Un uso alto e prolungato può abbassare la velocità massima. Per questo ogni run registra la CPU dei nodi e della macchina di JMeter, compresa la quota che AWS toglie (*steal*).
- **Tre nodi in tre zone**, come nel capitolo «Deployment»: una copia dell'API per zona; database, broker e Prometheus nella stessa zona. In locale le tre copie stanno di preferenza sullo stesso nodo: è una delle differenze da dichiarare.
- **JMeter su una macchina a parte**, nella stessa rete.

## Bilanciatore (ALB)

| Parametro | Valore | Vuol dire |
|---|---|---|
| Controllo ogni | <!-- num:alb_controllo_ogni_s -->15<!-- /num --> s | l'ALB chiede a ogni copia se è pronta (`/readyz`) |
| Attesa massima della risposta | <!-- num:alb_controllo_timeout_s -->5<!-- /num --> s | oltre, il controllo è fallito |
| Fallimenti di fila per togliere una copia | <!-- num:alb_fallimenti_di_fila -->2<!-- /num --> | con i soli controlli servono circa 15-30 s |
| Successi di fila per rimetterla | <!-- num:alb_successi_di_fila -->2<!-- /num --> | |

Sono i **valori predefiniti** dell'AWS Load Balancer Controller, scritti in modo esplicito. Si tengono quelli perché la domanda è come si comporta l'ALB come lo si trova; sceglierli dopo aver visto i risultati falserebbe la previsione.

- **Destinazione: gli indirizzi dei pod** (`target-type: ip`), necessaria per il *pod readiness gate* (un pod riceve traffico solo quando anche l'ALB lo considera pronto).
- **Una copia può uscire in due modi:** per i controlli dell'ALB, oppure perché Kubernetes la segna non pronta e il controller la toglie. Per ogni run con F1 si registra quando cambia lo stato di ogni copia nell'ALB, per sapere quale dei due è arrivato prima.
- **L'ALB resta acceso per tutta la sessione** e cambiano solo le versioni dietro: nella prova ha impiegato alcuni minuti a diventare attivo.
- **Interno:** non è raggiungibile da Internet.

## Quando si parte e quando ci si ferma

**La prova generale** (un giro completo, #204) deve passare prima della prima sessione:

1. un run valido per ogni configurazione, con gli stessi file di un run locale;
2. ritmo inviato entro il <!-- num:ritmo_tolleranza_percentuale -->5<!-- /num --> % di quello chiesto;
3. nessun ordine fallito nei run senza guasti: V2 e V3 reggono il carico;
4. CPU media di ogni nodo sotto il <!-- num:soglia_cpu_computer_percentuale -->70<!-- /num --> % durante il carico, la soglia già usata in locale per le capacità.

Se un punto non passa ci si ferma e si decide insieme, prima di misurare. I dati della prova generale non entrano nei risultati.

**Durante una sessione:** un giro nuovo comincia solo se resta il tempo per finirlo, copiare i dati e distruggere tutto lo stesso giorno.

**Se qualcosa va storto:**

- **sessione interrotta:** i run validi restano e i giri mancanti passano all'altra sessione;
- **una sola sessione possibile:** 5 ripetizioni per configurazione, dichiarate. È il taglio già previsto da D0028;
- **crediti sotto i 20 USD** prima di una sessione: non si parte.

## Tempi e costi

Prezzi di listino di Stoccolma, letti il 28/12/2026. **Confermati dai consumi del 28/12** (#112): i prezzi unitari fatturati sono questi, e le due accensioni di quel giorno sono costate 0,75 USD.

| Voce | USD l'ora |
|---|---|
| Control plane di EKS | 0,100 |
| 4 × `m7i-flex.large` | 0,407 |
| ALB, con il traffico (ipotesi) | 0,034 |
| 4 indirizzi pubblici | 0,020 |
| Dischi, 90 GiB | 0,010 |
| **Totale** | **0,571** |

| Parte di una sessione | Minuti | Da dove viene |
|---|---|---|
| Creare il cluster | 20 | misurato il 28/12 |
| Installare i componenti e aspettare l'ALB | 15 | ipotesi |
| Run di controllo | 5 | locale |
| 5 giri | 197 | locale |
| Registrare le copie nell'ALB, 1 min a run | 35 | ipotesi |
| Copiare i dati e togliere ALB e dischi | 12 | ipotesi |
| Distruggere il cluster | 14 | misurato il 28/12 |
| **Totale** | **298 (circa 5 ore)** | |

Una sessione costa 5 ore × 0,571 = circa 2,8 USD; la prova generale (circa 2 ore e mezza) circa 1,5 USD. In tutto circa 7 USD, sotto i 20 USD oltre i quali D0028 si riapre. I run da rifare non sono contati. Con i tempi della prima sessione (circa 4 ore e mezza) il conto scende a circa 2,6 USD a sessione e circa 6 USD in tutto (#112). **Costo reale:** 4,35 USD per le due sessioni, 5,2 USD per tutta la fase ([diario](diario/2026-12-29-sessioni-aws.md), #205).
