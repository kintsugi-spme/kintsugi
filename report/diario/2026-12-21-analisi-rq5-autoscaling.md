# 2026-12-21 — Analisi preliminare RQ5: l'autoscaling dei worker (V3 contro V5)

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1,5 h · **Issue:** #177 · **PR:** #PR_DA_METTERE

## Cosa e perché

RQ5 (la quinta domanda di ricerca) chiede se un autoscaler (KEDA, che aggiunge e toglie worker in base agli ordini in coda) conviene rispetto a un numero fisso di worker. V5 è V3 con KEDA: parte da 1 worker e arriva a 10. Il carico è W2: 8,85 ordini al secondo (la metà della capacità di un worker, μ1 = 17,7), con un picco di 60 s a 88,5 ordini al secondo (cinque volte μ1).

Il capitolo «Previsioni» (`docs/chapters/08-previsioni.tex`, tag `m1`, non si tocca) dice: sotto W2 V5 sta tra V3 con 1 worker e V3 con 10 worker, sia per la coda massima sia per il costo in worker-secondi (i worker pronti sommati nel tempo); il ritardo di V5 rispetto a V3 con 10 worker è il tempo di reazione di KEDA più l'avvio dei worker, circa 18–35 s per arrivare a 10. Previsioni numeriche: coda massima di V5 circa 80 μ1 (1416 ordini), di V3 con 3 worker circa 120 μ1 (2124), di V3 con 1 worker circa 240 μ1 (4248).

Numeri da `data/campagna/configurazioni.csv` (10 run per configurazione, mediana [primo–terzo quartile]).

## Risultato

| Configurazione sotto W2 | Coda massima prevista | Coda massima misurata | Worker-secondi misurati (finestra di 10 minuti) |
|---|---|---|---|
| V3 con 1 worker | circa 4248 | 4201,5 [4191–4203] | 600 [600–600] |
| V5 (KEDA, da 1 a 10) | circa 1416 | 989,5 [987,25–996,25] | 1200 [1166,25–1200] |
| V3 con 3 worker | circa 2124 | 1972 [1965–1974] | 1800 [1800–1800] |
| V3 con 10 worker | nessuna coda | 0 [0–0] | 6000 [6000–6000] |

Ordini falliti e persi: 0 in tutti i 40 run.

**Le relazioni del capitolo:**

1. **V5 sta tra V3 con 1 worker e V3 con 10 worker per coda e per costo: sì.** La coda di V5 (990) sta tra quella di 1 worker (4202) e di 10 (0); il costo (1200) tra 600 e 6000. V5 ha circa un quarto della coda di 1 worker a due volte il suo costo, e un quinto del costo di 10 worker.
2. **V5 sta anche sotto V3 con 3 worker, per tutte e due le grandezze.** Metà della coda (990 contro 1972) e due terzi del costo (1200 contro 1800). Il capitolo lo diceva solo per la coda (V5 sotto 120 μ1); sul costo non diceva niente.
3. **Il ritardo di V5 rispetto a 10 worker è il tempo di reazione di KEDA, 18–35 s per arrivare a 10 worker: coerente.** In questi 10 run i worker pronti sono letti da Prometheus ogni 5 s: 5 worker pronti entro +15–20 s dall'inizio del picco (primi worker, previsti 3–20 s) e 10 worker entro +30–35 s (previsti 18–35 s); di nuovo 1 worker a +90–95 s. Sono misure grossolane, per eccesso fino a 5 s. Nei due run provati il 04/12 con l'orologio al decimo di secondo (`2026-12-04-v5-scalatura.md`, non nella campagna) i passi erano a +13,5 s (5 worker), +28,5 s (10) e +88,6 s (di nuovo 1): dentro le previsioni.

## Scarti dalla previsione

1. **Coda massima di V5: 990 contro circa 1416 (il 30 % in meno). Spiegato.** Il capitolo faceva crescere la coda di $4\mu_1$ (70,8 ordini al secondo: i 88,5 in arrivo meno il worker che lavora) per 20 s, il tempo massimo previsto per i primi worker: $80\mu_1$. Ma dopo la prima mossa di KEDA i worker sono 5, e cinque worker saziano quasi tutto il picco ($5 \mu_1 = 88{,}5$): la coda smette di crescere. La prima mossa arriva a circa 13,5 s, non a 20: $4\mu_1 \cdot 14 \text{ s} = 56\mu_1 \approx 990$. Il conto torna con il misurato; il capitolo non considerava che il passo da 1 a 5 worker ferma la crescita.
2. **Coda massima di V3 con 3 worker: 1972 contro circa 2124 (il 7 % in meno). Spiegato.** Con l'API in funzione ogni worker salva 18,4 ordini al secondo e non 17,7 (diario `2026-12-01-capacita-worker.md`): $(88{,}5 - 3 \cdot 18{,}4) \cdot 60 \approx 2000$, il misurato è l'1,4 % sotto.
3. **Coda massima di V3 con 1 worker: 4201,5 contro 4248. Coincide** (1 % in meno); con 18,4 ordini al secondo il conto dà 4200.

## Problemi e limiti

- **Un solo scenario di carico.** Il picco è uno, di 60 s e al 500 % di μ1: non si sa che cosa succederebbe con picchi di durata o altezza diversa. RQ5 vale per questo picco.
- **Il costo dei worker fissi è esatto per costruzione** (numero di worker × 600 s). Per V5 si scompone in 1 worker per 600 s, più 4 worker per 15 s e 9 per circa 60 s: 1200 (04/12). Il primo quartile è 1166: in alcuni run il costo è più basso di qualche decina di worker-secondi; non ho guardato run per run perché i passi di KEDA cadano in secondi diversi.
- **La soglia di KEDA è una** (35 ordini per worker, fissata dalla issue della capacità dei worker) e non si è provato a cambiarla.
- **I tempi di reazione di KEDA nella campagna sono letti ogni 5 s**; per quelli precisi servono i 2 run del 04/12, fuori dalla campagna.
- **Dieci run per cella e nessun intervallo di confidenza**: sono analisi preliminari, le conclusioni su RQ5 si scrivono in F7.
