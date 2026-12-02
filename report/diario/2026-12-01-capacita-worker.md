# 2026-12-01 — Capacità di un worker (μ1) con 1, 3 e 10 worker, ritmi di W2 e soglia di KEDA

**Chi:** Gianmarco · **Fase:** F4 · **Durata:** 2 h · **Issue:** #128 (capacità di un worker e con 1, 3 e 10 worker; soglia di KEDA e ritmi di W2) · **PR:** #152 (impilata sulla #151, la PR della #127)

## Cosa e perché

μ1 è la capacità di **un solo worker**: quanti ordini al secondo prende dalla coda e salva. Da μ1 dipendono il carico W2 (base al 50 % di μ1, picco al 500 %) e la soglia di KEDA, l'autoscaler dei worker di V5 (ordini in coda per worker = μ1 × 2 s). Fino a qui valeva la stima di D0018, 1/S = 20 ordini al secondo, e la soglia (40) era provvisoria dalla fase F3. La #128 chiede anche se i worker **scalano**: con 10 worker la capacità deve essere circa 10 × μ1, altrimenti il picco di W2 potrebbe superarla e il confronto di RQ5 (V5 contro V3 con 1, 3 e 10 worker) cambierebbe.

La decisione D0023 (la definizione) fissa: la capacità di k worker è **la media degli ordini salvati al secondo da k worker con la coda piena**, in una finestra di 60 s che comincia 15 s dopo che tutti sono pronti. Così il limite dell'API non conta (in V3 l'API accetta sempre) e i worker lavorano senza aspettare.

Strumenti nuovi:

- `harness/capacita/svuotamento.py --lavoratori k`: controlla che V3 sia appena creata (come la scalata), spegne i worker, mette in coda 20 000 ordini con JMeter a 300 ordini/s, accende k worker, aspetta che siano pronti, campiona la CPU del Mac (`host.csv`), aspetta la finestra e legge dal database gli ordini salvati per secondo di `ts_scrittura` (`salvati.csv`: l'orologio è quello del cluster), poi esporta Prometheus e lancia l'analisi. `scalata.py` ha ora `controlli_computer()`, che i due strumenti usano per rifiutare il risparmio energetico acceso e la batteria sotto il 25 %.
- `analysis/capacita_worker.py`: per ogni cartella calcola il ritmo della finestra e dice se la misura vale (coda non vuota a fine finestra, nessun secondo a zero, blocchi di 10 s entro il 5 % dalla media, CPU del Mac sotto la soglia di D0022, nessun riavvio). Con più cartelle dà il riepilogo: il valore che vale per ogni numero di worker (il più basso), μ1, il confronto con k × μ1 e, se è sotto, chi cede.

**Metodo.** Per ogni numero di worker (1, 3, 10) due misure, ognuna da una V3 ricreata (`make togli` e `make v3`), con il Mac alimentato dalla rete e il risparmio energetico spento. Prima una prova a mano con 1 worker (6000 ordini in coda): 17,6 ordini/s, per capire i tempi.

## Risultato

MacBook Air M5 da 16 GB, 01/12/2026 (misure ufficiali, D0013). Tutte le misure valgono.

| Worker | Misure (ordini/s) | Vale | Per worker | k × μ1 | Scarto da k × μ1 | CPU del Mac, media / picco su 10 s |
|---|---|---|---|---|---|---|
| 1 | 17,72 e 17,72 | **17,72** | 17,72 | 17,7 | 0,0 % | 24–25 % / 25–26 % |
| 3 | 53,00 e 53,10 | **53,00** | 17,67 | 53,1 | −0,3 % | 28 % / 30–38 % |
| 10 | 178,30 e 176,78 | **176,78** | 17,68 | 177,2 | −0,2 % | 29–35 % / 30–58 % |

- **μ1 = 17,7 ordini/s** (17,72 con due decimali, uguale nelle due misure). Un ordine costa circa 56,4 ms, non i 50 di S: sono i 6 ms in più che D0022 aveva già visto (56 ms) per l'inserimento e la consegna dalla coda.
- **I worker scalano.** Con 3 worker la capacità è lo 0,3 % sotto 3 × μ1, con 10 lo 0,2 % sotto 10 × μ1: **nessun componente si satura fino a 10 worker** (criterio 5 della fase F4). Sotto la finestra di 10 worker i worker usano 0,35 core in tutto, il database e Toxiproxy 0,08 ciascuno, la coda 0,04 e le 3 copie dell'API ferme 0,01; nessun pod ha throttling (0 %). Quindi non c'è un componente da nominare.
- **Connessioni al database** (D0010, punto 7 dell'issue): con 10 worker il database ha 51 connessioni su 100 (50 dei pool più 1 attiva), quindi non si esauriscono e `max_connections` non si tocca.
- **Ritmi di W2** (`config/parametri.yaml`): base **8,85** ordini/s (50 % di 17,7) e picco **88,5** (500 %). **Controllo del punto 6:** il picco sta sopra la capacità di 3 worker (53,0) e sotto quella di 10 (176,7), cioè a 1,7 volte la prima e alla metà della seconda: il picco non può superare V3 con 10 worker, e il confronto di RQ5 vale come scritto nel Protocollo.
- **Soglia di KEDA: 35** ordini in coda per worker (17,7 × 2 s = 35,4, per difetto), al posto dei 40 provvisori. Su una V5 accesa (`make v5`) `kubectl get scaledobject -o yaml` mostra `value: "35"`. D0015 ha un aggiornamento datato; le sue previsioni non cambiano, sono scritte in funzione di μ1.
- `docs/scripts/parametri.py` ora controlla anche W2 e la soglia di KEDA contro μ1 (si ferma se cambia uno e non l'altro).

## Problemi e limiti

- **Sotto carico dell'API, 3 worker salvano il 4 % in più, e non so perché.** Nella scalata della #127 i 3 worker di V3 salvavano 55,3 ordini/s (la coda cresceva di 2,7 a 58 ordini/s e di 5,6 a 61), cioè 18,4 ciascuno. Con la coda piena e l'API ferma, 53,0 (17,67 ciascuno), in tutte e due le ripetizioni. Controllo fatto il 01/12 con V3 ricreata, contando gli ordini salvati dal database: 3 worker con 62 ordini/s inviati salvano **55,3 ordini/s** (18,43 ciascuno, 6 blocchi di 10 s tra 55,2 e 55,5); **1 worker non ha la differenza**: 17,84 con 20 ordini/s inviati, 17,5 con una coda di 450 ordini, 17,72 con la coda piena. Quindi con 1 worker la profondità della coda e il metodo non contano; con 3 worker non ho separato la profondità della coda dall'API in funzione (e con 10 non ho provato il carico). Ipotesi, non verificata: con il computer più occupato le attese di 50 ms dei worker durano un po' meno (la coalescenza dei timer di macOS). μ1 prende il valore più basso (coda piena, API ferma), che è anche il caso del picco di W2 quando la coda si è riempita. Se invece valesse 18,4, il picco di W2 e la soglia di KEDA sarebbero il 4 % più alti (92 e 36). Non lo risolvo qui.
- **L'«indizio» della #127** (i 55,2 ordini/s dei 3 worker, 18,4 ciascuno) non era μ1: era il valore con l'API in funzione. Il diario del 30/11 lo diceva già («non è una misura di μ1»).
- **La CPU del Mac nella prima misura con 10 worker ha un picco del 58 % su 10 s** (30 % nella seconda; media 35 % e 29 %), sotto la soglia del 70 %. Non so a cosa sia dovuto: in quel periodo stavo facendo girare prove e scrivendo sul computer. Il picco più alto delle altre misure è il 38 %. **Questa misura vale solo perché la soglia è al 70 %**: dopo la review della #151 (02/12) la soglia resta al 70 % (D0022 ora dice che è una scelta, perché il ritmo si controlla in ogni run), quindi non cambia niente. Se la soglia scendesse sotto il 58 %, la misura con 10 worker andrebbe rifatta: l'altra, al 30 %, basterebbe da sola, ma D0023 ne vuole due.
- **Una sola configurazione del cluster e del codice**: μ1 vale per questo computer (D0013), per S = 50 ms e per questo codice dei worker (prefetch 1). Se cambia una di queste cose si rimisura.
- **V5 non è stata misurata**: la #130 misura la sua scalata sotto W2. La soglia di KEDA sta nello ScaledObject di una V5 accesa, ma non l'ho vista agire sotto un carico (è il lavoro della #130).
- **`make v3` ha fallito una volta** perché il Python di `make` non aveva PyYAML (`Manca PyYAML`): è l'ambiente, non il codice; il driver delle misure riprova fino a tre volte.
