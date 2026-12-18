# 2026-12-18 — Campagna: fatti i blocchi 5-8, punto di controllo e decisione di non tagliare

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1 h · **Issue:** #174 · **PR:** PR_DA_METTERE

## Cosa e perché

La #174 chiede i blocchi 5-8 della campagna, il motivo di ogni run non valido e, dopo il blocco 6, il punto di controllo con la decisione presa (continuare o tagliare). Tutti i blocchi sono partiti dal commit `bb2017d`; seme e commit sono nella [voce del blocco 1](2026-12-15-campagna-creata-blocco-1.md).

Come nella [voce dei blocchi 1-4](2026-12-16-campagna-blocchi-1-4.md) contiamo i blocchi che hanno eseguito run della campagna. Per lo script sono il 6, il 7, l'8 e il 9: il suo blocco 5 è il blocco 4 della voce precedente, e il suo blocco 4 è il tentativo senza run descritto lì.

## Risultato

Orari italiani. Il controllo è il run fisso all'inizio di ogni blocco (W1 su V2, ripetizione 0), confrontato con quello del blocco 1: differenza delle mediane del tempo end-to-end e della latenza del client, tolleranza 10 %.

| Blocco | Quando | Run della campagna validi | Controllo: end-to-end, client |
|---|---|---|---|
| 5 (il 6 per lo script) | 16/12, 14:47-16:50 | 18 su 18 | 0,0 %, 1,7 % |
| 6 (il 7) | 16/12, 20:09-22:10 | 18 su 18 | 0,2 %, 1,7 % |
| 7 (l'8) | 17/12, 08:23-08:35 | 1 su 2 | 0,6 %, 1,7 % |
| 8 (il 9) | 17/12, 09:32-11:36 | 24 su 24 | 0,2 %, 1,7 % |

I quattro blocchi hanno dato 61 run validi. Con i 75 dei blocchi 1-4 sono 136 run validi su 220, e 84 in coda. Nessun ordine perso nei run validi. I doppioni compaiono solo su V3: in 4 run di F3 (2 per run) e in 1 run di F4 (1), registrati a parte come prevede D0004.

## Punto di controllo dopo il blocco 6

Dopo il blocco 6 (16/12, sera) i run validi erano 111 su 220, con 109 in coda. I sei blocchi fatti ne avevano dati 20, 19, 17, 19, 18 e 18, circa 18-19 ciascuno: per finire servivano altri 6 blocchi, circa 12 ore di Mac. Il 16/12, giorno previsto per la fine di M5, non lasciava più ore.

**Decisione: si continua, senza tagliare.** Il ritardo è di pochi giorni, e tutti i 220 run restano nella matrice: il piano di taglio di #168 (D0026 e regola del taglio) non si applica e `tagliati` resta vuoto. Se in futuro servisse tagliare, il limite non cambia: mai sotto 10 ripetizioni per i guasti F1-F4 e F7. La nuova data per la fine di M5 è il 20/12: a due blocchi al giorno basta. L'ho decisa io; la approva Francesco con la revisione di questa PR. Il cambio di data nella milestone e nei documenti non è in questa PR.

## Problemi e limiti

- **Un run scartato e rifatto.** Il 17/12 alle 08:35 il run `20261217-073540-V2-F4-W1-r7` (F4 su V2, ripetizione 7) non vale: CPU del Mac a riposo al 27,3 % (soglia 20 %). Tra i processi più attivi c'erano servizi di macOS (`spotlightknowledged` e `XProtectRemediatorPirrit`, circa il 93 % di un core ciascuno). Lo script ha fermato la campagna dopo 13 minuti, quando erano fatti il controllo e un run della campagna, validi. Il run è rimasto primo in coda, e alle 09:32 è stato rifatto: `20261217-083746-V2-F4-W1-r7` è valido.
- **Come parte ora un blocco.** Dal 16/12 mattina un blocco parte solo dopo circa 4 minuti di CPU calma (libera almeno all'85 % per 10 controlli di fila) e dopo aver controllato corrente, commit, coperchio e tre nodi pronti. Lo fa uno script locale che poi lancia la campagna senza modificarla.
- **Il blocco successivo** (il 9 di questa numerazione, il 10 dello script) è della #175 e avrà la sua voce.
