# 2026-12-15 — La campagna è creata: seme, commit e blocco 1

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1 h · **Issue:** #173 · **PR:** #188

## Cosa e perché

La campagna di 220 run è stata creata il 15/12/2026, alle 13:15 (ora italiana), da `main` al commit `bb2017d`, che contiene #168 (D0026 e regola del taglio), #171 (versioni e run di prova) e #186 (un solo collegamento al broker per copia). Il seme è **820000650**: lo ha estratto a caso `campagna.py` alla creazione e sta in `data/campagna/campagna.json` con il commit. `data/` non è nel repository, quindi seme e commit si scrivono anche qui.

Ogni blocco parte da quel commit (`git switch --detach bb2017d`, se nel frattempo `main` è andato avanti) con la copia di lavoro senza modifiche.

## Risultato

Blocco 1, dalle 13:15 alle 15:26 (ora italiana): fermo per le 2 ore, con il run in corso finito e 200 run in coda.

- Il run di controllo (W1 su V2, ripetizione 0), `20261215-121638-V2-nessuno-W1-r0`, è valido.
- 20 run della campagna validi su 20 eseguiti: 0 scartati e nessuna anomalia. Per tipo, F1 3, F3 1, F4 7, F5 1, F7 2, W1 1, W2 4, W3 1.
- Il numero `n` di un run è la sua posizione nella matrice, non l'ordine di esecuzione: l'ordine è mescolato dal seme (D0025), quindi il primo run fatto non è il n. 1.

Prima del lancio il cluster è stato cancellato e ricreato da `main` (`make giu`, `make immagine`) e i controlli erano a posto: Mac a corrente con il coperchio aperto, risparmio energetico spento, Grafana spenta, nessuna altra applicazione, CPU a riposo libera al 94 %.

## Problemi e limiti

- Alle 12:45, prima di ricreare il cluster, la CPU a riposo era usata per il 26 % (soglia 20 %): `mediaanalysisd`, l'analisi delle foto di macOS, usava più di 2 core. È finita da sola; mezz'ora dopo, a cluster ricreato, la CPU era usata per il 6 %.
