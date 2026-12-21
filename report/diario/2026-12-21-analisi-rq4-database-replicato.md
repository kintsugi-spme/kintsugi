# 2026-12-21 — Analisi preliminare RQ4: il database replicato (V2 contro V4a e V4s)

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1 h · **Issue:** #177 · **PR:** #PR_DA_METTERE

## Cosa e perché

RQ4 (la quarta domanda di ricerca) chiede se un database con una copia di riserva (V4, gestito dall'operatore CloudNativePG) regge meglio la caduta del database della versione con un solo database (V2, tre copie dell'API ma un solo PostgreSQL). V4 ha due varianti: V4a (la copia di riserva si aggiorna in modo asincrono: l'ordine è confermato prima di arrivarci) e V4s (sincrono: il primario aspetta la riserva prima di confermare). Il capitolo «Previsioni» (`docs/chapters/08-previsioni.tex`, tag `m1`, non si tocca) dice:

- su kind il failover (il passaggio alla copia di riserva) non è necessariamente più rapido del semplice riavvio del database di V2, perché il riavvio locale dura pochi secondi; il vantaggio di V4 starebbe nella perdita di un nodo, che qui non si prova;
- V4a può perdere pochi ordini, V4s nessuno, al prezzo di scritture più lente.

Numeri da `data/campagna/configurazioni.csv` (10 run per cella con guasto, 5 senza), mediana [primo–terzo quartile], ritmo di W1 27 ordini al secondo. Il guasto è F4: si uccide il database primario. In V4 il guasto è `SIGKILL` al gestore dell'istanza e subito dopo la cancellazione forzata del pod, perché con la sola uccisione il container riparte nello stesso pod e il failover non parte (eccezione alla scheda D0016, che manda i guasti dal nodo, diario `2026-12-04-v4-failover.md`).

## Risultato

| Configurazione | Fermo previsto | Fermo misurato | Falliti previsti (a 27/s) | Falliti misurati | Persi | Doppi |
|---|---|---|---|---|---|---|
| F4 V2 (riferimento) | 5–10 s | 0,62 s [0,11–0,73] | 135–270 | 17,5 [3,75–20,75] (0,31 %) | 0 → 0 | 0 → 0 |
| F4 V4a | 5–12 s | 16,12 s [16,12–16,14] (accettazione e completamento) | 135–324 | 436 [436–437] (7,12 %) | al più 2,7 (0,1 λ) → 0 | 0 → 0 |
| F4 V4s | 5–12 s | accettazione 17,78 s [17,71–17,96]; completamento 16,15 s [16,09–16,28] | 135–324 | 437 [435–440,5] (7,09 %) | 0 → 0 | 0 → 0 |

La promozione della copia di riserva si vede (da `guasto.json`) dopo 17,1 s [17,0–17,1] in V4a e 17,1 s [17,1–17,1] in V4s. Senza guasti (W1, 5 run) il client aspetta 0,058 s [0,058–0,059] in V4a, 0,0595 s [0,059–0,060] in V4s e 0,058 s in V2; il tempo fino al salvataggio è 0,0535–0,0537 s per tutti.

**Le due relazioni del capitolo:**

1. **Il failover di V4 non è più rapido del riavvio di V2: confermato, e con un margine molto più grande del previsto.** V4a ferma il servizio 16,1 s contro 0,62 s di V2 (26 volte) e fa 436 ordini falliti contro 17,5 (25 volte). Il capitolo diceva «non necessariamente più rapido»; qui è molto più lento. Il vantaggio di V4 (sopravvivere alla perdita di un nodo) non si prova su kind e non si prova qui.
2. **V4a può perdere pochi ordini, V4s nessuno, al prezzo di scritture più lente: nessuno dei tre pezzi è visibile.** V4a ne ha persi 0 in 10 run (il limite previsto era 2,7 per run); V4s 0, come previsto. Le scritture di V4s sono più lente di 1,5 ms su 58 (il 2,6 %) senza guasti, nel verso previsto, ma con 5 run per cella e quartili che si toccano non lo do per misurato. Il prezzo si vede invece durante il failover: V4s riprende ad accettare 1,66 s dopo V4a (17,78 contro 16,12 s) e in 46,5 ordini [40,8–51,0] per run il client ha ricevuto un errore (scaduto il tempo) ma l'ordine è stato salvato lo stesso, perché il nuovo primario aspettava la copia di riserva (`ordini_dopo_timeout`, 0 in V4a e in V2). Se questo sia il «prezzo di scritture più lente» o un costo a parte lo decide la risposta di F7.

## Scarti dalla previsione

1. **Fermo di V4: 16–18 s contro 5–12 s. Spiegato.** Circa 15 s sono la scadenza del contratto («Lease», un posto occupato con una scadenza) che il primario di CloudNativePG tiene su Kubernetes: un primario ucciso non lo rilascia e la copia di riserva aspetta che scada (`primaryLease.leaseDurationSeconds`, valore predefinito, non cambiato; nel log del 04/12 «Acquired primary lease» è a +16,20 s). Il capitolo assumeva da 3 a 10 s per la promozione. I falliti seguono il fermo: 27 × 16,1 = 435, misurati 436.
2. **V4a: 0 ordini persi contro al più 0,1 λ (2,7 per run). Non è uno scarto, ma non conferma nemmeno che V4a perda ordini.** Se la replica asincrona avesse davvero 0,1 s di ritardo, in 10 run se ne sarebbero persi in media 27; non se ne è perso nessuno, quindi il ritardo è molto più basso (inferenza, il ritardo non è misurato). Con tutto sullo stesso computer, la copia di riserva riceve i dati in un tempo trascurabile; su AWS (RQ6) la rete tra due nodi potrebbe cambiare questo.
3. **V4s: un run su dieci è molto fuori dagli altri. Non spiegato.** `20261217-205137-V4s-F4-W1-r8` ha fermo di accettazione 5,12 s, promozione vista a 4,67 s e 88 falliti, contro 17,70–20,12 s, 17,0–19,4 s e 435–487 degli altri nove. In quel run l'evento `FailingOver` dell'operatore arriva nel secondo :10, almeno 2,9 s dopo il guasto (:07,09), mentre nel run di confronto che ho guardato (r7) arriva nello stesso secondo del guasto; e la promozione avviene 1,7 s dopo, senza i 15 s della scadenza. Non so perché in quel run la scadenza non c'è stata. Il log dell'operatore non è nella cartella del run: per saperlo bisogna ripetere. Il run è valido secondo tutti i criteri e resta nelle statistiche; è l'unico dei 20 run di V4 in cui il failover non ha aspettato la scadenza.
4. **V4s: l'accettazione riprende 1,6 s dopo il completamento (17,78 contro 16,15 s). Spiegato** (04/12): subito dopo la promozione il nuovo primario aspetta la conferma della copia di riserva, cioè del vecchio primario che rientra; l'API risponde `503` alla sua scadenza anche se l'ordine è poi salvato. Sono i 46,5 ordini di sopra.

## Problemi e limiti

- **Il guasto non è lo stesso in V2 e V4.** In V2 il container di PostgreSQL riparte nello stesso pod, in V4 il pod viene cancellato apposta per far partire il failover. Il confronto dice quanto costa il failover, non quanto costa «lo stesso guasto».
- **Un solo tipo di guasto sul database.** La perdita di un nodo (dove V4 avrebbe un vantaggio) non è nella campagna.
- **Dieci run per cella e nessun intervallo di confidenza**: sono analisi preliminari, le conclusioni su RQ4 si scrivono in F7.
