# 2026-12-21 — Analisi preliminare RQ3: rilevare un crash e un blocco (sonde veloci contro sonde standard)

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1 h · **Issue:** #177 · **PR:** #PR_DA_METTERE

## Cosa e perché

RQ3 (la terza domanda di ricerca) chiede quanto conta come si rileva un guasto. Un crash si vede subito: il processo muore e Kubernetes lo sa. Un blocco (F7: il processo resta vivo ma non risponde) si vede solo se una sonda di prontezza lo scopre, e dipende da come è configurata: «veloci» (controllo ogni 1 s, 3 fallimenti consecutivi, attesa 1 s) o «standard» (ogni 10 s, 3 fallimenti, attesa 1 s). Il capitolo «Previsioni» (`docs/chapters/08-previsioni.tex`, tag `m1`, non si tocca) dice: con F7 il fermo con le sonde standard è circa 8 volte quello con le sonde veloci; un crash (F1) si rileva in circa 1 s, un blocco solo con le sonde.

Numeri da `data/campagna/configurazioni.csv` (10 run per cella, mediana [primo–terzo quartile]), tutti su V2 (3 copie dell'API, ritmo W1 di 27 ordini al secondo).

## Risultato

| Guasto su V2 | Fermo previsto | Fermo misurato | Copia fuori dal Service dopo | Falliti previsti | Falliti misurati |
|---|---|---|---|---|---|
| F7, sonde veloci | circa 4 s ($p \cdot s + t = 1 \cdot 3 + 1$) | 3,98 s [3,42–4,01] | 4,03 s [3,54–4,24] | circa 36 | 30 [29–37] (0,52 %) |
| F7, sonde standard | circa 31 s ($10 \cdot 3 + 1$) | 26,94 s [26,90–27,03] | 27,14 s [27,06–27,27] | circa 279 | 248,5 [245–254,75] (3,88 %) |
| F1 (crash) | 1–2 s | 0,11 s [0,01–0,15] | non misurato | 9–18 | 2 [0,25–2] |

Ordini persi e doppi: 0 in tutti i 30 run. I falliti previsti sono $\frac{\lambda}{3} D$ con $\lambda = 27$ ordini al secondo e il fermo del capitolo.

**Le due relazioni:**

1. **Sonde standard circa 8 volte quelle veloci: 6,8 volte, un po' meno.** 26,94 / 3,98 = 6,8, il 15 % sotto 8. I falliti rispettano il rapporto (248,5 / 30 = 8,3). Le due misure sono vicine ai valori del capitolo, ma tutte e due sono sotto: la differenza è nello scarto 1.
2. **Un crash si rileva in circa 1 s, un blocco solo con le sonde: sì.** Il container ucciso è di nuovo in esecuzione dopo 0,65 s [0,63–0,65] (F1 su V1 e V2) e la copia esce dal Service con un fermo di 0,11 s. Un blocco resta nel Service per 4 s con le sonde veloci e per 27 s con quelle standard: non esiste nessuna rilevazione senza sonda.

## Scarti dalla previsione

1. **F7 standard: 26,9 s contro circa 31 s. Spiegato in parte.** La formula $p \cdot s + t$ suppone che il blocco arrivi subito dopo una sonda riuscita, così che servano tre periodi interi; ma la prima sonda fallita arriva a un punto qualsiasi del periodo da 10 s, in media dopo 5 s. Detta «fase» la distanza in secondi tra l'ultima sonda riuscita e il blocco, il tempo atteso è $(10 - \text{fase}) + 2 \cdot 10 + 1$, tra 21 e 31 s, e 31 è il caso peggiore. Con sonde veloci il periodo è 1 s e il conto dà tra 3 e 4 s: 4 è di nuovo il caso peggiore, e la misura (3,98) lo raggiunge. Lo stesso scarto era già emerso l'08/12 (`2026-12-08-sonde-standard.md`).
2. **F7 standard: dispersione molto più stretta di quella che il diario del 26/11 prevedeva.** I 10 run stanno tra 25,97 e 28,10 s, con scarto interquartile di 0,13 s; il 26/11 si scriveva che lo scarto «cambia da run a run». Ipotesi, non verificata: il reset ricrea i pod prima di ogni run e il blocco arriva sempre 95–103 s dopo l'avvio del pod, quindi la fase della sonda rispetto al guasto è quasi sempre la stessa. Ho calcolato la fase dall'evento `Started` del pod (che ha i secondi interi, quindi ±1 s): in tutti i run è tra 3,3 e 5,7 s su un periodo di 10, e i run con la fase più bassa hanno il fermo più alto (28,1 s con fase 3,5 s; 26,0 e 26,9 s con fase 5,7 s). L'ordine è quello giusto ma 10 run e un errore di ±1 s non bastano a darlo per dimostrato. La conseguenza è che il valore misurato non è la media su tutte le fasi, e la media (circa 26 s) sta comunque vicino.
3. **F7 veloci: tre run da 3,1–3,2 s e sette da 3,97–4,12 s.** I due gruppi distano 1 s, un periodo di sonda: coerente con il punto 1. Non ho altro da dire.
4. **F1 V2: 0,11 s contro 1–2 s.** È lo scarto di RQ1 (ipotesi non verificata): il crash non aspetta la sonda.
5. **Falliti F7 veloci: 30 contro circa 36.** Il 17 % sotto, dentro la dispersione (29–37). Con il fermo misurato in mano la formula dà 9 × 4,03 = 36 per le sonde veloci e 9 × 27,14 = 244 per le standard (misurati 30 e 248,5): per le standard è esatta, per le veloci avanza qualche ordine non fallito, ma non ho di più.

## Problemi e limiti

- **Una sola versione e un solo guasto di blocco.** F7 è stato misurato solo su V2, con due configurazioni di sonde: RQ3 si può dire solo di quel caso.
- **Il blocco simulato è uno solo**: la copia dell'API fermata con `SIGSTOP` (diario `2026-11-26-guasto-f7.md`).
- **Analisi preliminare**: nessun intervallo di confidenza, la risposta a RQ3 è di F7.
