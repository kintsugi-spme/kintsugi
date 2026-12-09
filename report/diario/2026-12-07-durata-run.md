# 2026-12-07 — Quanto devono durare riscaldamento e reset di un run

**Chi:** Gianmarco · **Fase:** F4 · **Durata:** 2 h · **Issue:** #132 · **PR:** #163

## Cosa e perché

Il 02/11 si era deciso di tenere 1 minuto di riscaldamento e 1 di riferimento e di rivederli dopo F4. Con i run delle #131 (ripetibilità), #129 (V4) e #130 (V5), più quattro fatti apposta su V1 e V3, si è misurato quando il sistema si stabilizza, e la scelta è in D0027: **riscaldamento a 30 secondi**, per tutti i run.

**Metodo** (`python analysis/stabilita.py data/<cartella>`). Per ogni run valido il riscaldamento si divide in finestre di 5 secondi dalla prima richiesta e si confronta con il minuto di riferimento dello stesso run, che viene prima di ogni guasto. In ogni finestra si guardano mediana e 95° percentile della latenza del client (solo richieste accettate) e del tempo end-to-end (dalla ricezione alla scrittura). Una finestra è «come il riferimento» se nessuna richiesta è rifiutata, le mediane distano al più del 10 % (la tolleranza di D0026; mai meno di 1 ms, perché JMeter misura in millisecondi interi) e i 95° percentili non superano la peggiore finestra del riferimento, con la stessa tolleranza. Il run è stabile dalla fine dell'ultima finestra diversa.

## Risultato

**Stabilità**, su 22 run validi: 18 delle tre issue e 4 fatti l'08/12 su V1 e V3, che non ne avevano (con la struttura di prima, 1 + 1 minuto, da `main`):

| Run | Carico | Versioni | Run | Stabile dal secondo |
|---|---|---|---|---|
| #131, 04/12 | W1 (27 ordini/s) | V2 | 5 | 0 |
| #129, 04/12 e 07/12 | W1 | V4a, V4s | 8 | 0 |
| #130, 04 e 05/12 | W2 (base 8,85 ordini/s) | V5, V3 con 3, 1 e 10 worker | 5 | 5 |
| #132, 08/12 | W1 | V1, V3 | 4 | 0 |

- Il freddo si vede solo all'inizio e solo nella coda. Sotto W1, nel primo secondo il 95° percentile della latenza è 75 ms contro 62 (in V3, che risponde in pochi millisecondi, 27-28 contro 9; in V1 non si vede); sotto W2 è 30 ms contro 8, e quello dell'end-to-end 121 contro 59. Le mediane quasi non si muovono (al più del 5 %, o di 1 ms dove sono di pochi millisecondi).
- Con finestre di 1 secondo V1, V2 e V4 sotto W1 danno 0 o 1 s. Dove la latenza è di pochi millisecondi (W2, e V3 sotto W1) si arriva a 58 s, ed è rumore: dopo il primo secondo le differenze sono di 1 o 2 ms su una mediana di 5 o 6, spesso in meglio, sparse in tutto il minuto, e capitano anche dentro il minuto di riferimento (in V3 fino a 11 finestre su 60). Per questo le finestre sono di 5 secondi.
- Un altro run valido, fuori dalle tre issue (V2, 01/12), ha tra 25 e 35 s il 95° percentile della latenza a 76-79 ms contro 65, con mediane ed end-to-end normali: un singhiozzo isolato, non il sistema freddo.
- I quattro run di V1 e V3 fatti il 07/12 sono **scartati**: il Mac era a batteria con il risparmio energetico acceso (criterio `risparmio_energetico`). Li sostituiscono quelli dell'08/12.

**Reset** (mediana) e **passaggio da una versione all'altra** (`make`, una misura per versione, il 07/12 a batteria):

| Versione | Reset | Su quante misure | `make` |
|---|---|---|---|
| V1 | 10,2 s | 2 run validi (il 25/11: da 9,7 a 12,7 s) | 14 s |
| V2 | 9,3 s | 6 run validi | 14 s |
| V3 | 15 s | 5 run validi (il 25/11: 28 e 41 s, con coda e database sporcati apposta) | 16 s |
| V4a | 51 s | 4 run validi | 53 s |
| V4s | 50 s | 4 run validi | 53 s |
| V5 | 14 s | 2 run validi | 18 s |

**Ore macchina della campagna** (`ore_campagna_circa`, da 22 a **23**):

| Voce | Conto | Ore |
|---|---|---|
| I 220 run, con reset, esportazione e analisi | per run: senza guasto 5-5,5 minuti, con guasto 4-5, W2 12 | 21,3 |
| Cambi di versione in ordine casuale | circa 164 attesi, 20 s in media | 0,9 |
| Run di controllo | 12 blocchi di 2 ore, 5 minuti ciascuno | 1,0 |
| **Totale** | | **23** |

Le durate per run sono quelle misurate meno i 30 secondi tolti. Con il riscaldamento di un minuto le ore sarebbero state circa 25.

**Prova della struttura nuova** (V2, guasto F1, W1, il 07/12): guasto a 90,0 s dalla prima richiesta, run di 240 s in tutto. È una prova di funzionamento, non una misura: il Mac era a batteria e il run è scartato per il risparmio energetico.

## Problemi e limiti

- **Su AWS la stabilità non è misurata.** Va rifatta con `analysis/stabilita.py` sulle prime prove: se servono più di 30 secondi D0027 si riapre.
- **I quattro run buttati sono un errore di procedura:** l'alimentazione era stata controllata all'inizio e non prima di rilanciare. `run.py` parte anche con il risparmio energetico acceso e lo scopre solo alla fine: è il caso della #159.
- **Con una riunione su Teams in corso i run non partono:** l'08/12 la CPU del Mac a riposo era al 22-27 %, sopra la soglia del 20 % (#154), e tutti i 16 tentativi sono stati rifiutati; senza riunione sono partiti al primo. Durante la campagna il Mac non va usato per altro.
- La stima non conta i run da rifare. F2, F3, F7 e W3 non hanno ancora un run con cui misurarne la durata: si è presa quella dei run simili.
- Il 99° percentile non entra nel metodo: in una finestra di 5 secondi le richieste sono troppo poche.
