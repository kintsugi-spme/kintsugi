# 2026-12-01 — Validità di un run: criteri, CPU del Mac e riavvii dell'API

**Chi:** Gianmarco · **Fase:** F4 · **Durata:** 1 h · **Issue:** #125 (criteri di validità di un run) · **PR:** #153 (impilata sulla #152, la PR della #128; dal 02/12, con la #152 fusa, sulla #151)

## Cosa e perché

Il capitolo «Protocollo di misura» dice quando un run è valido (reset verificato, ritmo entro la tolleranza, CPU del Mac sotto la soglia, nessuna memoria esaurita), ma `run.py` scriveva `criteri_di_validita: null`: nessuno controllava. Un run su un Mac in difficoltà misura il Mac, non il sistema, e senza un controllo si può non accorgersene (il 17/11 il client si è fermato 1-2 s con 1,7 GiB di swap e l'ha scoperto solo `ritmo.py`).

- `analysis/validita.py <cartella>` controlla sei criteri (sette dal 02/12, vedi sotto) e scrive per ognuno sì o no, con il perché, in `meta.json` (`criteri_di_validita`); esce con codice 1 se uno è no. `run.py` lo lancia a fine run, dopo l'esportazione (legge eventi e Prometheus), e salva l'uscita in `validita.txt`.
  - `reset`: l'esito del reset di `meta.json`.
  - `ritmo`: le stesse finestre di 10 s e la stessa tolleranza di `ritmo.py`, sul profilo di `carico.json`.
  - `cpu`: la media più alta su 10 s di `host.csv` contro il 70 % di D0022 (alla soglia non vale: «un run che la raggiunge»).
  - `memoria`: nessun `OOMKilled` nelle serie di Prometheus (`last_terminated_reason`), nessun evento di Kubernetes di memoria finita o nodo caduto (`OOMKilling`, `SystemOOM`, `Evicted`, `NodeHasInsufficientMemory`, `NodeNotReady`…), nessun messaggio con «exit code 137».
  - `stop_del_mac`: nessun buco più lungo di 5 s nel campionamento della CPU durante il carico.
  - `riavvii_api`: nessuna copia dell'API riavviata che non sia un bersaglio del guasto (D0024, proposta l'01/12 e accettata da Francesco il 02/12).
- **Non verificabile vale come non valido**: se manca `host.csv`, `prometheus.csv` o `events.csv`, il criterio che ne dipende è no e dice quale file.
- `run.py` ora annota swap e carico del Mac un attimo prima del carico (`computer_all_inizio`) e fa girare il campionatore della CPU della #127 (`host.csv`, un campione ogni 1,3 s) dal prima del carico alla sua fine. Swap e carico sono **annotati, non giudicati**: non ho una soglia misurata e non ne invento una.

## Risultato

- **Prove su run costruiti a mano:** 44 in `analysis/test_validita.py` (un criterio che fallisce per volta: ritmo fuori tolleranza, CPU sopra la soglia, `OOMKilled`, eventi di memoria, 137, salto d'orologio, reset con problemi, riavvio non del bersaglio, file mancanti) e 11 in più in `harness/run/test_run.py` (campionamento, ordine delle chiamate, criteri conservati in `meta.json`).
- **Soglia del buco, 5 s:** nelle 6 misure di capacità del 30/11-01/12 (circa 420 campioni di `host.csv`) il buco mediano è 1,3 s e il più grande 1,5 s. 5 s sono più del triplo e meno di qualunque stop del Mac. È una scelta mia, da far confermare; sta in `run.host_buco_massimo_s`.
- **Quattro run veri su V2** (W1 a 27 ordini al secondo, Mac alimentato dalla rete, risparmio energetico spento):

| Run | CPU del Mac, massimo su 10 s | Swap usato all'inizio | Esito |
|---|---|---|---|
| F4, ripetizione 1 | 99,9 % (circa 60 % già prima del guasto) | 2025 MiB | non valido: cpu |
| F4, ripetizione 2 | 100,0 % (nei primi 45 s) | 3348 MiB | non valido: cpu |
| senza guasto, con il Mac caricato di proposito (10 cicli infiniti per 40 s) | 100,0 % (26-31 % fuori dai 40 s) | 5487 MiB | non valido: cpu |
| senza guasto, ripetizione 2 | 41,8 % | 4899 MiB | **valido**, sei criteri sì, codice di uscita 0 |

  - **Il controllo della CPU scatta** (punto 3 della issue) e fa scartare il run anche quando JMeter tiene il ritmo: nel run caricato di proposito il ritmo è rimasto entro l'1,1 %, come D0022 aveva trovato (nessun livello di CPU a cui JMeter smetta di tenerlo). La soglia è prudente, non una misura dell'errore.
  - **I due run F4 sono stati scartati senza averli caricati io.** Nel primo, con i pod quasi fermi (l'API usava 0,1 core, il database 0,03), il Mac era già al 60 % prima del carico e ha toccato il 100 % circa 15 s dopo il guasto; nel secondo, il 95-100 % nei primi 45 s. I pod non c'entrano. Mentre cercavo la causa, `ps` mostrava, in momenti diversi, `node` al 170 %, Microsoft Teams al 125 %, il controllo antivirus di macOS (XProtect) al 55-60 % e la macchina virtuale di Docker al 50-58 %, con fino a 5,7 GiB di swap; non so dire quale dei processi abbia fatto i picchi dei due run, perché non li stavo guardando in quel momento.
  - Il fermo di F4 su V2 in quei due run è 0,74 s e 0,86 s, ma i run non valgono (CPU) e non vanno in nessuna tabella.
  - Gli altri cinque criteri sono **sì in tutti e quattro i run**, anche con 5,5 GiB di swap: `riavvii_api` non ha trovato nessuna copia riavviata (il database, bersaglio di F4, sì: 0 → 1 in entrambi i run con guasto).
- **Riavvii dell'API (D0024):** nei 4 run veri nessuna copia si è riavviata. Sono pochi per dire quanto capita; il 17/11 succedeva in 4 prove su 6, ma fermando il database nei primi secondi dopo l'avvio.

## Problemi e limiti

- **Con Teams, `node` e gli altri programmi aperti, la CPU del Mac a cluster fermo va dal 20 al 60 %** (letta con `top` in qualche secondo, più volte). Con la soglia al 70 % resta poco margine: due run su tre con lo stesso carico (W1 a 27 ordini al secondo, il più leggero) sono stati scartati per questo. Prima di ogni run della campagna vanno chiuse le altre applicazioni (limite del 19/11) e va guardata la CPU a riposo, ad esempio con `top -l 3 | grep "CPU usage"`; il run scarta da solo quello che non va, ma ogni scarto costa 5 minuti. Per Francesco: la soglia del 70 % (D0022) e questo margine.
- **`riavvii_api` contava anche le copie di prima del reset** nella prima versione (6 copie invece di 3, perché le vecchie compaiono nel margine di 10 s prima del carico). Lo ha mostrato il primo run vero; ora si guardano solo le copie ancora vive quando il carico parte (test aggiunto).
- **Mai visti in un evento vero:** il messaggio con «exit code 137» e i motivi `OOMKilling`, `SystemOOM`, `Evicted`, `NodeNotReady`. Li riconosco da come Kubernetes li scrive di solito, e li ho provati solo con eventi scritti a mano. Se kind si ferma del tutto (limite del 19/11, container usciti con 137), `kubectl` non risponde e l'esportazione fallisce: il run è già «completato con problemi», ma non l'ho riprodotto.
- **Lo stop del Mac non è stato provato con uno stop vero**, solo con un buco nei dati costruito a mano (il campionamento si ferma con il computer: è un'ipotesi, non l'ho verificata mettendo il Mac in stop).
- **Richieste dopo la fine del profilo** (#149). Dalla #150 (in `main` dal 02/12 e unita qui) `ritmo.py` non si ferma più con una divisione per zero: le conta a parte ed esce con codice 1. `validita.py` invece dà ancora il messaggio generico, «il ritmo non si può controllare»: l'esito è lo stesso (il run non vale), il messaggio è meno preciso.
- **Aggiunto il 02/12: il risparmio energetico del Mac è un settimo criterio.** Nella review della #152 (le misure di capacità dei worker) una misura con il risparmio energetico acceso a fine misura risultava valida; `run.py` non lo guardava nemmeno. Ora annota `risparmio_energetico` (da `pmset -g`) in `computer_all_inizio` e in `computer_a_fine`, e `validita.py` scarta il run se è acceso in uno dei due momenti o se non si sa. Due limiti: se si accende e si spegne tra i due controlli non si vede, e i run fatti prima di oggi non hanno il dato, quindi per `validita.py` non valgono più (il run D dell'01/12, l'unico valido, ora è «non verificabile»). Erano run di prova, non della campagna.
- **D0024, accettata il 02/12:** un riavvio di una copia dell'API causato davvero dal guasto F4 (database fermo che rallenta `/healthz`) rende comunque il run non valido. Se capiterà spesso nella campagna la decisione si riapre.
- Il cluster è rimasto in V2 con i dati dell'ultimo run: per le misure ufficiali si ricrea (`make -C deploy/k8s togli`, poi `make v2`, con PyYAML nel PATH).
