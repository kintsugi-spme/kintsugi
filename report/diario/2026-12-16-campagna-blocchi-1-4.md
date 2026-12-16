# 2026-12-16 — Campagna: fatti i primi quattro blocchi, 75 run validi su 220

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1 h · **Issue:** #173 · **PR:** #189

## Cosa e perché

La #173 chiede i blocchi 1-4 della campagna e il motivo di ogni run scartato. Tutti i blocchi sono partiti dal commit `bb2017d`; seme e commit sono nella [voce del blocco 1](2026-12-15-campagna-creata-blocco-1.md).

Contiamo i blocchi che hanno eseguito run della campagna. Lo script ne conta cinque, perché numera anche il tentativo del 16/12 che si è fermato al run di controllo (il suo blocco 4).

## Risultato

Orari italiani. Il controllo è il run fisso all'inizio di ogni blocco (W1 su V2, ripetizione 0), confrontato con quello del blocco 1: differenza delle mediane del tempo end-to-end e della latenza del client, tolleranza 10 %.

| Blocco | Quando | Run della campagna validi | Controllo: end-to-end, client |
|---|---|---|---|
| 1 | 15/12, 13:15-15:26 | 20 su 20 | è il riferimento |
| 2 | 15/12, 17:19-19:22 | 19 su 19 | 0,4 %, 0,9 % |
| 3 | 15/12, 20:19-22:20 | 17 su 17 | 0,0 %, 0,0 % |
| 4 (il 5 per lo script) | 16/12, 10:00-12:04 | 19 su 19 | 0,4 %, 1,7 % |

In tutto 75 run validi su 220, nessun run della campagna scartato, 145 in coda. Nessun ordine perso nei run validi. I doppioni compaiono solo nei run F3 su V3 (1 o 2 per run), registrati a parte come prevede D0004.

## Problemi e limiti

- **Un tentativo scartato.** Il 16/12 alle 09:52 il run di controllo `20261216-085259-V2-nessuno-W1-r0` non vale: CPU del Mac a riposo al 23,8 % (soglia 20 %), e lo script ha fermato il blocco prima di ogni run della campagna. Il Mac si era appena risvegliato, e tra i processi più attivi c'erano servizi di macOS (`spotlightknowledged`, `duetexpertd`). Ho rilanciato alle 10:00, dopo alcuni minuti di CPU calma; il controllo di quel blocco è valido.
- **Il Mac è rimasto senza corrente nella notte.** Staccato dalle 00:32, ha scaricato la batteria ed è andato in ibernazione alle 08:12; è stato ricollegato alle 09:29. Nessun run era in corso. Docker era fermo: il cluster è stato ricreato dallo stesso commit (`make giu`, `make immagine`).
