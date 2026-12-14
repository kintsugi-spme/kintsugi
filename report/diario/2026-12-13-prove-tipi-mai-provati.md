# 2026-12-13 — Un run vero per i tipi mai provati, prima della campagna

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1,5 h · **Issue:** #171 · **PR:** #185

## Cosa e perché

Il 07/12 i guasti F2 (arresto del worker), F3 (arresto del broker) e F7 e il carico W3 (sovraccarico) non avevano un run con cui misurarne la durata, e F5 (latenza verso il database) ne aveva uno solo, di prima del riscaldamento di 30 s. Prima di creare la campagna si è fatto un run vero con `harness/run/run.py` per W3 su V2 (420 ordini/s) e su V3 (82 ordini/s), F2 e F3 su V3, F5 su V2 e V3, con W1 (27 ordini/s) nei casi con guasto. F7 ha già i suoi run dell'08/12 (#161). Codice: `main`, commit `4ccc5f7` (le PR #180, #181 e #182 non erano fuse, e nessuna cambia il modo in cui gira un run). Dati in `data/locale/`.

**Versioni (D0013):** macOS 26.6.2 e Python 3.14.3; Docker 28.5.2 con 7,75 GiB (8.322.101.248 byte) e 10 CPU, kind v0.33.0, kubectl v1.37.1, Helm v4.3.1 e JMeter 5.6.3, uguali al 25/10.

**Aggiornamenti:** Gianmarco non ne installa fino alla fine della campagna (deciso il 14/12). Il 13/12 l'impostazione automatica di macOS risultava ancora accesa (`AutomaticallyInstallMacOSUpdates` = 1) e quella di Docker Desktop non è stata controllata: le versioni si ricontrollano a fine campagna.

## Risultato

Tutti e sei i casi hanno un run valido.

| Caso | Run | `durata_s` | Cosa si è visto |
|---|---|---|---|
| F5 su V2 | `20261213-132500-V2-F5-W1-r1` | 237,7 | nessuna richiesta rifiutata, nessun ordine in ritardo |
| W3 su V2 | `20261213-133441-V2-nessuno-W3-r1` | 299,5 | 15.043 richieste accettate su 113.400 (circa 56 al secondo, contro una capacità misurata di 280), le altre `503` dopo 1,5 s; 567 ordini rifiutati ma scritti lo stesso dopo il timeout. Il generatore ha tenuto il ritmo |
| F2 su V3 | `20261213-134102-V3-F2-W1-r1` | 243,9 | i 3 worker ripartono in meno di 1 s, nessun fermo |
| F3 su V3 | `20261213-134517-V3-F3-W1-r1` | 246,8 | accettazione ferma 2,7 s, completamento 103 s (sotto) |
| F5 su V3 | `20261213-134934-V3-F5-W1-r1` | 243,6 | accettazione mai ferma, completamento fermo 97 s (2.604 ordini in ritardo): con 75 ms in più verso il database i 3 worker salvano circa 8 ordini al secondo, la coda arriva a circa 1.100 e poi si smaltisce |
| W3 su V3 | `20261213-135349-V3-nessuno-W3-r1` | 429,7 | 22.140 ordini tutti accettati e salvati, mediana end-to-end 29 s; l'esportazione ha aspettato 128 s che la coda si svuotasse |

**Durate.** Stanno nella stima del 07/12 (5–5,5 minuti senza guasto, 4–5 con) tranne W3 su V3, circa 7 minuti. Nella matrice sono 5 run, circa 10 minuti in più sulla campagna: `ore_campagna_circa` non si cambia.

### F3: in un run su sei due worker su tre restano fermi per 80 s

Nel primo run il broker è di nuovo pronto 4 s dopo il guasto. Da quel momento fino a 80 s scrive un solo worker (18 ordini/s, un messaggio non confermato) e gli altri due non usano CPU; a 80 s riprendono insieme (54 ordini/s). Risultato: completamento fermo 103 s e 2.693 ordini in ritardo. Il run è valido: nessun criterio se ne accorge.

F3 è stato ripetuto cinque volte (`r2`–`r6`, da `20261213-140250` a `20261213-142029`):

| Run | Accettazione ferma | Completamento fermo | Richieste rifiutate | Ordini in ritardo |
|---|---|---|---|---|
| `r1` | 2,7 s | **103,1 s** | 72 | 2.693 |
| `r2` | 2,7 s | 2,4 s | 67 | 0 |
| `r3` | 2,4 s | 2,7 s | 65 | 1 |
| `r4` | 2,5 s | 2,5 s | 66 | 1 |
| `r5` | 2,4 s | 2,7 s | 64 | 3 |
| `r6` | 2,4 s | 2,7 s | 64 | 5 |

In `r2`–`r6` i log mostrano tutti e tre i worker che riprovano ogni secondo e si ricollegano, come vuole `app/worker.py`. **La causa**, trovata il 14/12 riproducendo il blocco (#183), è il collegamento del worker al broker senza limite di tempo: un tentativo partito mentre il broker si riavvia può restare senza risposta per più di un minuto. I log di `r1` sono persi, quindi per quel run è la spiegazione più probabile, non una prova. La correzione (limite di 2 s) deve essere in `main` prima di creare la campagna.

## Problemi e limiti

- **CPU a riposo.** Il primo tentativo di W3 su V2 non è partito: 22,2 %, sopra il limite del 20 % (#154). Subito dopo, `signpost_reporter` (un servizio di diagnostica di macOS) occupava un core intero. Il run di F5 prima era passato con 19,7 %. I run successivi sono stati lanciati dopo aver aspettato che la CPU scendesse sotto il 15 %, con uno script fuori dal repository; il controllo di `run.py` è rimasto attivo. All'avvio era aperto anche Teams.
- **In campagna** un rifiuto del genere ferma il blocco (`campagna.py` mette il codice 4 tra i run «da esaminare»): qualcuno deve rilanciarlo.
- **Log dei pod.** Il banco di prova non li salva: dopo un'anomalia come quella di F3 le prove spariscono al reset successivo.
