# 2026-12-21 — Analisi preliminare RQ1: una o più copie dell'API (V1 contro V2)

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1,5 h · **Issue:** #177 · **PR:** #PR_DA_METTERE

## Cosa e perché

RQ1 (la prima domanda di ricerca) chiede se tre copie dell'API invece di una riducono il fermo e gli ordini falliti: V1 ha una copia, V2 tre. Qui si mette accanto a ciò che la campagna ha misurato ciò che il capitolo «Previsioni» (`docs/chapters/08-previsioni.tex`, tag `m1`, non si tocca) diceva. È l'analisi preliminare della issue #177 («Analisi preliminare di RQ1-RQ5: previsioni contro misurato»): niente intervalli bootstrap e niente risposta finale, che sono della fase F7.

I numeri vengono da `data/campagna/configurazioni.csv`, che si ottiene con `python analysis/configurazioni.py data/campagna` (220 run validi: 10 per ogni guasto, 5 senza guasti). Ogni cella è mediana [primo–terzo quartile] su 10 run. Il «fermo» è il tempo dal guasto al ripristino, confermato da 5 s di servizio stabile; qui è quello dell'accettazione (gli ordini ricevuti), che per V1 e V2, sincrone, coincide con quello del completamento.

Il ritmo di W1 è 27 ordini al secondo, mentre gli esempi del capitolo usano 100. Gli ordini falliti previsti si rifanno con le formule del capitolo (λ·D e λ/3·T_escl) a 27 al secondo: la previsione non cambia, cambia il ritmo a cui si applica.

## Risultato

| Configurazione | Fermo previsto | Fermo misurato | Falliti previsti (a 27/s) | Falliti misurati |
|---|---|---|---|---|
| F1 V1 (si ferma l'unica copia) | 3–5 s | 1,18 s [1,16–1,22] | 81–135 | 11,5 [10–12] (0,20 %) |
| F1 V2 (si ferma una copia su tre) | 1–2 s | 0,11 s [0,01–0,15] | 9–18 | 2 [0,25–2] (0,04 %) |
| F4 V1 (si ferma il database) | 5–10 s | 1,54 s [1,52–1,56] | 135–270 | 42,5 [42–43] (0,74 %) |
| F4 V2 | 5–10 s | 0,62 s [0,11–0,73] | 135–270 | 17,5 [3,75–20,75] (0,31 %) |

Ordini persi e ordini doppi: 0 in tutti i run di queste quattro configurazioni, come previsto.

**Le due relazioni del capitolo:**

- **Con F1, V2 ha un fermo più breve e circa un ordine di grandezza in meno di falliti: sì nel verso, un po' meno nel rapporto.** Il fermo è 11 volte più corto (0,11 contro 1,18 s) e i falliti 6 volte meno (2 contro 11,5; 0,04 contro 0,20 % degli inviati). Con le formule del capitolo il rapporto sarebbe 7–9 volte.
- **Con F4, V1 e V2 si comportano allo stesso modo: no.** V2 ha un fermo 2,5 volte più corto (0,62 contro 1,54 s) e meno della metà dei falliti (17,5 contro 42,5). I 10 run di V1 stanno quasi tutti tra 1,35 e 1,66 s; quelli di V2 si dividono in 4 sotto 0,19 s e 6 tra 0,56 e 0,75 s.

**Non previsto dal capitolo (W3, cioè il 150 % della capacità di ogni versione, senza guasti):** V1 fallisce il 99,01 % [98,96–99,03] degli ordini e V2 l'86,64 % [86,62–86,86]. Se scartassero solo l'eccesso sarebbe il 33 %: sotto sovraccarico non rallentano, crollano. Qui non lo spiego; il confronto con la coda di V3 è nella voce di RQ2.

## Scarti dalla previsione

1. **F1 V1: 1,18 s contro 3–5 s. Spiegato in parte.** Il capitolo somma rilevamento del crash (circa 1 s), riavvio del container (1–3 s) e prima sonda di prontezza positiva (circa 1 s). Il container dell'API è di nuovo in esecuzione 0,65 s [0,63–0,65] dopo il guasto (`riavvio_visto_dopo_s` di `guasto.json`) e il servizio risponde di nuovo a 1,18 s: rilevamento e riavvio insieme sono già sotto il solo riavvio previsto. Anche la misura a vuoto del 18/11 (2,7 s dal guasto al pod pronto, diario `2026-11-18-tempi-di-avvio.md`) era sotto i 3 s. **Non spiegata** una cosa: i falliti sono 11,5 (mediana), mentre un fermo di 1,18 s a 27 ordini al secondo ne darebbe 32. In F4 V1 invece i conti tornano: 27 × 1,54 = 42, misurati 42,5.
2. **F1 V2: 0,11 s contro 1–2 s. Ipotesi non verificata.** Il capitolo conta T_escl (1–2 s) come il tempo per togliere la copia dal Service; il misurato è un decimo. L'ipotesi del 09/12 (`2026-12-09-criterio-4-m4.md`): con `SIGKILL` il container muore subito, le connessioni verso quella copia vengono rifiutate e Kubernetes la toglie dal Service senza aspettare che la sonda di prontezza fallisca. I numeri le stanno bene: 2 falliti sono un terzo di 27 ordini al secondo (9 al secondo) per circa 0,2 s. Per verificarla bisognerebbe leggere gli indirizzi del Service come si fa in F7 (`fuori_dal_service_dopo_s`), e F1 non lo fa. Il 19/12, con 9 run rifatti, il fermo è risultato più alto (mediana 0,31 s) e la causa non è stata trovata (diario `2026-12-18-campagna-finita.md`).
3. **F4 V1 e V2: 1,54 e 0,62 s contro 5–10 s. Spiegato in parte.** Il capitolo assumeva da 3 a 8 s per riavviare PostgreSQL. Con `SIGKILL` il container riparte nello stesso pod e il kubelet lo vede in esecuzione dopo 0,6–1,2 s, due valori che si alternano da un run all'altro (V1: 1,19 s [0,79–1,21]; V2: 0,66 s [0,63–1,18]). Il tempo fino al pod «pronto» a vuoto, 12,2 s (diario `2026-11-18-tempi-di-avvio.md`), è un'altra quantità (pod dichiarato pronto contro API che risponde), ma la differenza è di otto volte e non l'ho spiegata: nella campagna il servizio torna a rispondere molto prima. Non so dire quanto del fermo di 1,5 s sia riavvio, recupero di PostgreSQL dopo il kill e riconnessione dell'API: il fermo di V1 non cambia con il riavvio visto a 0,6 s (run 4 e 7: 1,53 e 1,35 s) o a 1,2 s (gli altri: 1,45–1,66 s).
4. **F4: V2 più breve di V1 (0,62 contro 1,54 s). Non spiegata.** I 10 run di V2 si dividono in due gruppi: quattro con fermo da 0 a 0,19 s (da 1 a 6 falliti) e sei con 0,56–0,75 s (da 16 a 21 falliti); il riavvio visto non basta a separarli (i quattro run brevi lo hanno a 0,63–0,67 s, ma uno dei lunghi, il run 5, a 0,64 s con fermo di 0,68 s). Un'ipotesi, non verificata: con tre copie le connessioni al database si riaprono in tempi diversi e basta una copia già pronta perché il servizio risulti ripristinato. Un'altra: la ripresa dipende dai tentativi di riconnessione del pool, che raddoppiano l'attesa (1, 2, 4 s, diario `2026-11-08-worker-riprova.md`), e con una sola copia basta un tentativo andato a vuoto per allungare il fermo. I dati non separano le due.

## Problemi e limiti

- **Un run di F4 V1 è molto fuori dagli altri e mediana e quartili non lo mostrano.** `20261218-134337-V1-F4-W1-r2`: fermo 65,7 s e 1774 ordini falliti, contro 1,35–1,66 s e 37–46 degli altri nove. Il run è valido secondo tutti i criteri (nessun riavvio dell'API). Il database era di nuovo pronto dopo circa 1 s (evento `Ready` alle 13:45:28, guasto alle 13:45:27,6) e il container visto in esecuzione dopo 0,62 s, ma l'API ha risposto `503` fino a +65,7 s. Il tempo è compatibile con l'attesa del pool di connessioni dell'API, che raddoppia a ogni tentativo fallito (1, 2, 4, 8, 16, 32 s: in tutto 63 s; limite del 08/11 in questo diario). Non l'ho verificato: nella cartella del run non c'è il log dell'API. Va dichiarato nel report: nove run su dieci stanno intorno a 1,5 s e uno a 65,7 s, e con una sola copia dell'API l'esito di F4 dipende anche da questo.
- **Dieci run per cella non separano differenze piccole.** I 5 run di W1 e W3 senza guasti ancora meno (il numero di ripetizioni è fissato nel capitolo «Protocollo di misura»).
- **È un'analisi preliminare**, senza intervalli di confidenza: le conclusioni su RQ1 si scrivono in F7.
