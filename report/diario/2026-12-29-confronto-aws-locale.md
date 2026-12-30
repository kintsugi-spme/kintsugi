# 2026-12-29 — RQ6: che cosa si ripete su AWS

**Chi:** Gianmarco · **Fase:** F6 · **Durata:** 3 h · **Issue:** #206 · **PR:** da aprire

## Cosa e perché

RQ6 (la sesta domanda di ricerca) chiede quali risultati locali si ripetono su AWS e perché gli altri cambiano. Qui si confrontano i run delle [due sessioni AWS](2026-12-29-sessioni-aws.md) con quelli della campagna locale, sulle stesse 7 configurazioni, e si controlla la previsione scritta prima delle misure (`docs/chapters/08-previsioni.tex`, tag `m1`, non si tocca).

Le tabelle si rigenerano con un comando:

```
python analysis/ambienti.py data/campagna data/aws
```

I guasti: F1 è il crash di una copia dell'API, F2 di tutti e tre i worker, F3 del broker. W1 è il carico costante, W2 il picco.

## Risposta

**Previsione confermata nei fatti, non nel motivo.**

| Previsto | Locale | AWS | Esito |
|---|---|---|---|
| Il fermo di F1 su V2 è più lungo su AWS | 0,11 s | 1,05 s | **confermato**: il più corto su AWS (0,61 s) supera il più lungo in locale (0,20 s) |
| perché l'ALB toglie la copia con i propri controlli di salute | | | **smentito**: in 20 run su 20 (F1 su V2 e V3) la toglie il controller, avvisato da Kubernetes |
| Gli ordini persi in V3 restano zero | 0 in 45 run | 0 in 50 run | **confermato** |

**Si ripetono:**

- zero ordini persi, in tutte le configurazioni;
- V3 continua ad accettare ordini quando cadono i worker;
- con il crash del broker il servizio riparte in un tempo simile: 2,63 s in locale e 2,76 s su AWS (completamento), con circa l'1 % di ordini falliti in entrambi;
- la coda assorbe il picco senza ordini falliti.

**Cambiano:**

- il fermo per il crash di una copia dell'API, circa 1 s su AWS in V2 e in V3;
- la velocità dei worker, e quindi la coda del picco, più lunga del 13 %;
- la ripresa dopo il crash dei worker, più lenta di circa mezzo secondo;
- i tempi di un ordine senza guasti, più lunghi di 1-2 ms.

## Differenze tra gli ambienti

| | Locale | AWS |
|---|---|---|
| Macchina del generatore di carico | Apple M5, 10 CPU, 16 GiB, Darwin | Intel(R) Xeon(R) Platinum 8488C, 2 CPU, 8 GiB, Linux |
| Nodi | container sullo stesso computer (kind) | 4 macchine `m7i-flex.large` in 3 zone |
| CPU media di quella macchina durante un run | 11,0 (massimo 15,0) % | 6,8 (massimo 9,1) % |
| CPU media del nodo più carico | — | 8,8 (massimo 12,2) % |
| Distanza tra l'orologio del nodo e quello del generatore, al guasto | 3,0 (massimo 5,0) ms | 3,0 (massimo 13,0) ms |
| Incertezza dell'istante del guasto | 4,7 (massimo 7,1) ms | 6,3 (massimo 29,1) ms |
| Copie dell'API | di preferenza tutte sul nodo `calcolo` | una per zona, una anche sul nodo `dati` |
| Ingresso | porta del computer, verso il Service di Kubernetes | bilanciatore ALB, direttamente verso i pod |
| Copia pronta | quando risponde `/readyz` | quando risponde `/readyz` e anche l'ALB la considera pronta |
| Dischi | del computer | di rete (EBS `gp3`), nella zona di `dati` |
| Rete tra i nodi | dentro lo stesso computer | tra macchine, anche in zone diverse |
| Generatore di carico | sullo stesso computer del cluster | su una macchina riservata, nella stessa rete |

Il processore è anche di un altro tipo: ARM in locale, x86 su AWS. Una copia dell'API sta sul nodo `dati`, insieme a database e broker: in locale non succede, e serve per averne una in ogni zona.

## Risultati nei due ambienti

Mediana [primo–terzo quartile]; 60 run validi in locale, 70 su AWS. «Separati»: i due intervalli interquartili non si toccano. Dove manca una riga il valore è zero in tutti i run.

| Configurazione | Grandezza | Locale | AWS | Separati |
|---|---|---|---|---|
| W1 V2 | end-to-end nel minuto di riferimento (s) | 0,0535 [0,0535–0,0536] | 0,0544 [0,0544–0,0544] | sì |
| W1 V2 | latenza del client nel minuto di riferimento (s) | 0,0580 [0,0580–0,0580] | 0,0620 [0,0620–0,0630] | sì |
| W1 V3 | end-to-end nel minuto di riferimento (s) | 0,0547 [0,0547–0,0549] | 0,0567 [0,0566–0,0567] | sì |
| W1 V3 | latenza del client nel minuto di riferimento (s) | 0,0050 [0,0050–0,0060] | 0,0070 [0,0063–0,0070] | sì |
| F1 V2 | fermo dell'accettazione (s) | 0,11 [0,01–0,15] | 1,05 [0,77–1,29] | sì |
| F1 V2 | ordini falliti | 2 [0–2] | 10 [9–12] | sì |
| F1 V2 | ordini falliti (% degli inviati) | 0,04 [0,00–0,04] | 0,17 [0,16–0,22] | sì |
| F1 V2 | end-to-end nel minuto di riferimento (s) | 0,0537 [0,0536–0,0538] | 0,0544 [0,0544–0,0544] | sì |
| F1 V2 | latenza del client nel minuto di riferimento (s) | 0,0590 [0,0580–0,0590] | 0,0620 [0,0620–0,0628] | sì |
| F1 V3 | fermo dell'accettazione (s) | 0,57 [0,47–0,62] | 0,95 [0,78–1,23] | sì |
| F1 V3 | ordini falliti | 6 [4–7] | 9 [8–12] | sì |
| F1 V3 | ordini falliti (% degli inviati) | 0,10 [0,07–0,12] | 0,16 [0,14–0,20] | sì |
| F1 V3 | end-to-end nel minuto di riferimento (s) | 0,0548 [0,0547–0,0549] | 0,0567 [0,0567–0,0567] | sì |
| F1 V3 | latenza del client nel minuto di riferimento (s) | 0,0050 [0,0050–0,0060] | 0,0060 [0,0060–0,0070] | no |
| F2 V3 | fermo del completamento (s) | 0,00 [0,00–0,00] | 0,00 [0,00–0,00] | no |
| F2 V3 | end-to-end nel minuto di riferimento (s) | 0,0547 [0,0546–0,0549] | 0,0567 [0,0567–0,0567] | sì |
| F2 V3 | latenza del client nel minuto di riferimento (s) | 0,0050 [0,0050–0,0050] | 0,0065 [0,0060–0,0070] | sì |
| F2 V3 | coda massima | 0 [0–0] | 9 [8–10] | sì |
| F3 V3 | fermo dell'accettazione (s) | 2,41 [2,20–2,58] | 2,38 [2,16–2,62] | no |
| F3 V3 | fermo del completamento (s) | 2,63 [2,59–2,70] | 2,76 [2,68–2,79] | no |
| F3 V3 | ordini falliti | 61 [57–66] | 63 [57–68] | no |
| F3 V3 | ordini falliti (% degli inviati) | 1,06 [0,99–1,14] | 1,09 [0,99–1,18] | no |
| F3 V3 | end-to-end nel minuto di riferimento (s) | 0,0547 [0,0546–0,0548] | 0,0567 [0,0567–0,0567] | sì |
| F3 V3 | latenza del client nel minuto di riferimento (s) | 0,0050 [0,0050–0,0050] | 0,0070 [0,0060–0,0070] | sì |
| F3 V3 | coda massima | 2 [2–2] | 2 [2–2] | no |
| W2 V3 | end-to-end nel minuto di riferimento (s) | 0,0557 [0,0556–0,0560] | 0,0571 [0,0571–0,0572] | sì |
| W2 V3 | latenza del client nel minuto di riferimento (s) | 0,0060 [0,0060–0,0070] | 0,0080 [0,0070–0,0080] | no |
| W2 V3 | worker-secondi | 1800 [1800–1800] | 1800 [1800–1800] | no |
| W2 V3 | coda massima | 1972 [1965–1974] | 2238 [2236–2239] | sì |

## Perché cambiano

**1. Il fermo di F1. Spiegato, con un motivo diverso da quello previsto.**

| Configurazione | Run | Kubernetes la segna non pronta (s) | L'ALB smette di usarla (s) | Ultima richiesta fallita (s) | Tolta dal controller |
|---|---|---|---|---|---|
| F1 V2 | 10 | 0,54 [0,24–0,77] | 0,84 [0,77–1,25] | 1,01 [0,73–1,25] | 10 su 10 |
| F1 V3 | 10 | 0,47 [0,29–0,73] | 1,35 [0,77–1,37] | 0,92 [0,74–1,20] | 10 su 10 |

Con i soli controlli di salute l'ALB impiegherebbe 15-30 s. Invece Kubernetes si accorge del crash, segna la copia non pronta e il controller chiede all'ALB di toglierla. Nel frattempo l'ALB manda alla copia caduta circa un ordine su tre e risponde `502`: a 9 ordini al secondo per circa 1 s fanno 9 falliti, e se ne misurano 10 in V2 e 9 in V3. In locale il passaggio in più, l'ALB, non c'è. L'istante in cui l'ALB smette è letto una volta al secondo, quindi può essere in ritardo fino a circa 1 s: per questo in V3 viene dopo l'ultima richiesta fallita.

**2. La coda del picco. Spiegata dalla velocità dei worker, la cui causa non è isolata.** Durante il picco arrivano 88,5 ordini al secondo per 60 s. I 3 worker ne completano 55,5 al secondo in locale e 50,7 su AWS. La differenza tra arrivi e completati, per 60 s, dà 1.980 e 2.268 ordini in coda: misurati 1.972 e 2.238. Per ogni ordine un worker impiega quindi circa 54 ms in locale e 59 su AWS, di cui 50 sono il lavoro simulato. I 5 ms in più sono compatibili con la rete tra macchine e zone e con i dischi di rete, ma cambiano insieme anche processore e nodi: **quale pesa di più non lo so**.

**3. La ripresa dopo F2. Non spiegata.** Il primo ordine completato dopo il guasto arriva dopo 1,1-1,4 s in locale e 1,4-2,1 s su AWS. Kubernetes vede ripartire i container in tempi simili (circa 1,2 s), quindi il ritardo viene dopo, tra l'avvio del worker e il primo ordine. In due run su dieci qualche ordine ha superato i 2 s e il completamento risulta fermo per 0,40 e 0,59 s; in locale mai.

**4. Un run di F3 fuori dagli altri.** In `20261229-173336-V3-F3-W1-r10` il completamento è rimasto fermo 8,0 s, contro 2,6-3,8 s degli altri nove. L'accettazione era tornata dopo 2,7 s, ma il primo ordine è stato completato dopo 7,1 s. È il tempo visto il [14/12](2026-12-14-worker-scollegato-dopo-f3.md) quando un tentativo di collegamento dei worker resta senza risposta e scade: allora i worker si ricollegavano a circa 7 s dal guasto. Qui è un'**ipotesi**, perché i log dei worker non si salvano. Il run è valido e resta nei dati.

## Verifica di M6

«Sessioni fatte, risorse distrutte, costi annotati» ([fasi e milestone](../fasi-e-milestone.md)).

| Punto | Esito | Dove |
|---|---|---|
| Sessioni fatte | **passa**: 2 su 2, 70 run validi su 70 | [sessioni](2026-12-29-sessioni-aws.md) (#205) |
| Risorse distrutte | **passa**: pulizia con codice 0 dopo ogni sessione | [sessioni](2026-12-29-sessioni-aws.md) (#205) |
| Costi annotati | **passa**: 5,17 USD per tutta la fase, coperti dai crediti: 0,78 il 28/12 (prova e prova generale) e 4,39 il 29/12 (le due sessioni) | [costi della prova](2026-12-29-costi-e-verifica-m3b.md) (#112), [sessioni](2026-12-29-sessioni-aws.md) (#205), capitolo «Deployment» |

**M6 passa.**

## Problemi e limiti

- **Una differenza non ha per forza una causa sola:** tra i due ambienti cambiano insieme macchine, processore, rete, dischi, bilanciatore e posizione delle copie.
- **In locale il fermo di F1 su V2 non è stabile:** il 19/12, in 9 run rifatti, la mediana era 0,31 s e il massimo 0,36 s ([campagna finita](2026-12-18-campagna-finita.md)). Il confronto regge lo stesso: su AWS il minimo è 0,61 s.
- **Tra le due sessioni il fermo di F1 su V2 passa da 0,89 a 1,32 s** (mediane di 5 run). I run di controllo sono uguali e in V3 la differenza non c'è (1,02 e 0,95 s): con 5 run per sessione può essere il caso.
- **In locale i riferimenti senza guasti hanno 5 run**, su AWS 10.
- **«Separati» descrive i dati, non è un test:** gli intervalli di confidenza sono della fase F7.
