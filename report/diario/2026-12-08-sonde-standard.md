# 2026-12-08 — I run di F7 con le sonde standard

**Chi:** Gianmarco · **Fase:** F4 · **Durata:** 2 h · **Issue:** #161 · **PR:** #164

## Cosa e perché

La matrice ha 10 run «F7 V2 sonde veloci» e 10 «F7 V2 sonde standard», e i secondi non si potevano lanciare. Ora `run.py --sonde standard` li fa. In più, prima di ogni run (di qualunque versione) legge sul cluster i periodi delle sonde dell'API: se non sono quelli dichiarati, il run non parte.

## Risultato

Tre prove sul MacBook M5 a corrente, V2 sotto W1 (27 ordini/s), con i tempi del run di `main` (guasto al minuto 2):

| Prova | Esito |
|---|---|
| Run «sonde standard» con le veloci accese | non parte: `sonde non verificate`, codice 5, dopo il reset e prima del carico |
| F7 con le sonde veloci (`V2-veloci-F7-W1-r1`) | valido, fermo 3,9 s, 33 richieste fallite |
| F7 con le sonde standard (`V2-standard-F7-W1-r1`) | valido, fermo 26,9 s, 265 richieste fallite |

- In nessuno dei due run ci sono ordini duplicati o non completati per il guasto.
- La previsione (capitolo «Previsioni», che non si tocca) è circa 4 s e circa 31 s. Il primo coincide; il secondo è più corto, come nella prova del 26/11 (27,9 s): il primo controllo fallito arriva dopo una parte del periodo di 10 s, non dopo il periodo intero.
- `analysis/ripetibilita.py` sui due run risponde «non confrontabili, varianti diverse». Prima non guardava la variante e li avrebbe confrontati come la stessa configurazione; lo stesso valeva per V3 con 1 e con 10 worker.

## Problemi e limiti

- Un run per configurazione: è una verifica, non la campagna.
- I run sono stati fatti con il codice non ancora committato (`meta.json` dice che la copia di lavoro era modificata). Sono in `data/prova-sonde-161/`.
- Il controllo guarda i periodi di readiness e liveness, l'unica differenza tra le due configurazioni (D0007): un timeout o una soglia diversi non li vedrebbe.
