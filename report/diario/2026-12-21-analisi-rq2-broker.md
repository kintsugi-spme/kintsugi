# 2026-12-21 — Analisi preliminare RQ2: il broker nasconde i guasti ma diventa un punto debole (V2 contro V3)

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1,5 h · **Issue:** #177 · **PR:** #PR_DA_METTERE

## Cosa e perché

RQ2 (la seconda domanda di ricerca) chiede che cosa si guadagna e che cosa si paga mettendo un broker di messaggi (RabbitMQ) tra l'API e il database: V2 salva l'ordine subito, V3 lo mette in coda e lo salvano i worker. Il capitolo «Previsioni» (`docs/chapters/08-previsioni.tex`, tag `m1`, non si tocca) dà tre relazioni:

1. con F4 (si ferma il database) V3 non perde l'accettazione degli ordini e ha zero falliti, ma il fermo del completamento è più lungo di quello di V2;
2. in nessuna versione si perdono ordini, tranne V4a;
3. il guasto F3 (si ferma il broker) su V3 costa più del guasto F4 su V2.

Guasti (si fermano o rallentano): F1 una copia dell'API, F2 i worker, F3 il broker, F4 il database, F5 il database risponde con ritardo. Numeri: `data/campagna/configurazioni.csv` (`python analysis/configurazioni.py data/campagna`, 220 run validi, 10 per ogni guasto, 5 senza guasti), ogni cella mediana [primo–terzo quartile]. Il ritmo di W1 è 27 ordini al secondo; gli esempi del capitolo usano 100, quindi i falliti previsti sono rifatti con le sue formule a 27. Per V3 ci sono due fermi: l'accettazione (l'API risponde `202`) e il completamento (l'ordine è salvato entro 2 s). Per V2 sono lo stesso fatto, e vale l'accettazione.

## Risultato

| Configurazione | Fermo previsto | Fermo misurato | Falliti previsti (a 27/s) | Falliti misurati | Doppi (previsti → misurati) |
|---|---|---|---|---|---|
| F4 V2 (riferimento) | 5–10 s | 0,62 s [0,11–0,73] | 135–270 | 17,5 [3,75–20,75] | 0 → 0 |
| F4 V3 | acc. 0; compl. 10–36 s | acc. 0 [0–0]; compl. 2,17 s [2,15–2,21] | 0 | 0 [0–0] | 0 → 1 in un run su 10 |
| F3 V3 | acc. e compl. 7–21 s | acc. 2,41 s [2,20–2,58]; compl. 2,63 s [2,59–2,70] | 189–567 | 61 [57,25–65,75] (1,06 %) | 0–3 → 1 o 2 in tutti i run |
| F2 V3 | acc. 0; compl. 6–18 s | acc. 0 [0–0]; compl. 0 [0–0] | 0 | 0 [0–0] | 0–3 → 0 |
| F1 V3 | acc. 1–2 s; compl. ≈ 0 | acc. 0,57 s [0,47–0,62]; compl. 0 [0–0] | 9–18 | 5,5 [4,25–7] | 0 → 0 |

Ordini persi: 0 in tutte le configurazioni di questa tabella, e in tutti i 220 run della campagna.

**Le tre relazioni del capitolo:**

1. **F4: V3 senza accettazione persa e con zero falliti, ma completamento più lungo di V2: sì.** In 10 run su 10 l'accettazione di V3 non si ferma e non fallisce nessun ordine. Il completamento si ferma 2,17 s contro i 0,62 s dell'accettazione di V2: 3,5 volte. Durante il fermo gli ordini aspettano in coda (coda massima 44,5 [43–45,75], cioè 27 ordini al secondo per circa 1,6 s) e l'ordine che ha aspettato di più è stato salvato 3,13 s dopo il suo arrivo [3,12–3,14].
2. **Nessun ordine perso, tranne forse V4a: nessuna perdita in nessuna versione.** L'eccezione di V4a prevista dal capitolo non si è vista: 0 ordini persi in 10 run (voce di RQ4).
3. **F3 su V3 costa più di F4 su V2: sì.** Il fermo è 3,9 volte più lungo (2,41 contro 0,62 s), i falliti 3,5 volte di più (61 contro 17,5) e in F3 nascono 1 o 2 ordini doppi in ogni run, mai in F4 su V2. Con il broker fermo l'API di V3 non può confermare gli ordini (la scheda D0002: l'API risponde `202` solo dopo la conferma del broker) e li rifiuta con `503`.

**Non previsto dal capitolo, ma utile a RQ2:**

- **Senza guasti (W1)** V3 risponde al client in 0,005 s [0,005–0,006] contro 0,058 s di V2, perché non aspetta il database; ma l'ordine è salvato dopo 0,0547 s contro 0,0535 s: più o meno uguale. Con 5 run per cella l'1 ms di differenza non si distingue.
- **Al 150 % della capacità (W3)** V2 rifiuta l'86,64 % degli ordini [86,62–86,86]; V3 non ne rifiuta nessuno, ma li salva dopo 28,9 s [28,85–28,95] (mediana) e la coda arriva a 7182 ordini [7155–7191]. La coda nasconde il sovraccarico: l'API risponde sempre `202`, e il costo si vede solo nell'attesa.
- **F5 (il database risponde con 75 ms di ritardo per 60 s).** V2: nessun fallimento, nessun fermo (previsti: $(\lambda - \mu_L) \cdot 60$). V3: l'accettazione non si ferma e il completamento torna regolare dopo 97,14 s [97,11–97,48] dall'inizio del guasto (previsti circa 120 s); la coda arriva a 1113,5 [1113–1115].

## Scarti dalla previsione

1. **F4 V3, completamento: 2,17 s contro 10–36 s. Spiegato.** Stessa causa di RQ1: il capitolo contava da 3 a 8 s per riavviare PostgreSQL e il fermo reale è di 1,5 s (diario `2026-12-21-analisi-rq1-copie-api.md`). Il rapporto tra V3 e V1 è 1,4 (2,17 contro 1,54 s), non 2 come prevedeva il conto «fermo più smaltimento dell'arretrato»: i worker (53 ordini al secondo) smaltiscono i 44 ordini accumulati in circa 1,7 s.
2. **F4 V3: un doppio in un run su dieci (previsti 0). Ipotesi non verificata.** Il capitolo li prevede solo per F2 e F3. Nel run `20261217-091525-V3-F4-W1-r9` il database può essersi fermato dopo aver scritto l'ordine e prima di rispondere al worker, che lo ha riprovato. È lo stesso meccanismo di F2 e F3, che la scheda D0004 sugli ordini doppi mette da parte per contarli.
3. **F3 V3: 2,41 s contro 7–21 s. Spiegato in parte.** Il capitolo contava da 5 a 15 s per riavviare RabbitMQ; il container è di nuovo in esecuzione dopo 0,90 s [0,63–1,20] e l'API accetta di nuovo dopo 2,41 s. **Non spiegata** la distanza dalla misura a vuoto del 18/11 (diario `2026-11-18-tempi-di-avvio.md`): lì RabbitMQ era «pronto» per Kubernetes dopo 14,1 s [12,0–38,8]. Sono due grandezze diverse (pod dichiarato pronto contro broker che accetta connessioni), ma una differenza di sei volte non la considero chiarita.
4. **F3 V3: ordini doppi 1 o 2 per run, previsti 0–3. Coincide.** Sono nati in tutti e 10 i run (9 con 2, uno con 1): un ordine salvato dal worker ma non confermato al broker che cade.
5. **F2 V3: 0 s contro 6–18 s. Spiegato in parte.** Il capitolo sommava rilevamento (1 s), riavvio (1–3 s) e riconnessione al broker (1–5 s) e poi raddoppiava per smaltire l'arretrato. Qui i tre worker sono uccisi insieme, il kubelet li vede riavviati dopo 1,26 s [1,23–1,27] e nessun ordine ha aspettato più di 1,18 s [1,15–1,26] (calcolato per questa voce dal `db.csv` di ogni run: il massimo di `ts_scrittura − ts_ricezione`). Con il limite di completamento a 2 s il fermo risulta 0. Con 1 s come soglia (la sensibilità prevista per F7, `limite_completamento_sensibilita_s`) tra 6 e 20 ordini per run sarebbero in ritardo. **Non spiegata** la riconnessione: a vuoto il worker impiegava 5,4 s dal container al broker (18/11) e qui l'attesa totale è 1,2 s. La coda massima di F2 risulta 0 [0–0] perché Prometheus la legge ogni 5 s e il picco dura circa 1 s.
6. **F1 V3: accettazione 0,57 s contro 1–2 s, falliti 5,5 contro 9–18. Spiegato come in RQ1.** È sotto la previsione come F1 su V1 e V2. **Non spiegato**: V3 si ferma 5 volte più a lungo di V2 (0,57 contro 0,11 s) e il container dell'API riparte dopo 1,19 s [1,16–1,21] invece di 0,64 s [0,63–0,65]. La sonda di prontezza è la stessa (`/readyz` risponde sempre «pronto»). Ipotesi, non verificata: l'API di V3 si collega al broker alla prima pubblicazione e non all'avvio (scheda D0007 sulle sonde, `app/main.py`), e la copia riavviata paga quel collegamento sui primi ordini che riceve.
7. **F5 V2 e V3: la latenza è 75 ms, non i 200 ms del capitolo. Spiegato dalla scheda D0021 (la decisione sulla latenza del guasto F5).** Il capitolo contava $k$ = 2–3 scambi con il database per ordine e 200 ms; il codice ne fa 4 (misurato il 27/11) e la latenza è stata abbassata a 75 ms perché V2 reggesse W1 sotto il guasto. Così un ordine costa $S + 4L \approx 0{,}35$ s e V2 regge circa 43 ordini al secondo, più dei 27 di W1, quindi non fallisce nulla. Con i valori del capitolo (0,4–0,6 s per ordine, 25–37 ordini al secondo) la previsione di V2 sarebbe stata tra 0 e 120 falliti: 27 cade nel mezzo dell'intervallo. Per V3 con 3 worker la capacità sotto guasto è 3 / 0,35 ≈ 8,6 ordini al secondo: la coda cresce di 18,4 al secondo per 60 s (1100, misurato 1113,5) e poi cala di circa 26 al secondo (53 dei 3 worker meno 27): il conto dà tra 99 e 102 s, misurato 97,14 s. Il «circa 120 s» del capitolo era la regola «lo smaltimento dura quanto il guasto»: qui dura 37 s.

## Problemi e limiti

- **Il confronto F4 tra V2 e V3 usa due definizioni di fermo.** Per V2 il completamento è sempre 0 (gli ordini accettati sono già salvati) e il fermo vero è quello dell'accettazione. Va detto nel report accanto alla tabella.
- **Il «ritardo massimo» di un ordine non è nello strumento `analysis/`.** L'ho calcolato per questa voce con un conteggio a mano su `db.csv`. Se serve in F7, va aggiunto con i suoi test.
- **Dieci run per cella e nessun intervallo di confidenza**: sono analisi preliminari, le conclusioni su RQ2 si scrivono in F7.
