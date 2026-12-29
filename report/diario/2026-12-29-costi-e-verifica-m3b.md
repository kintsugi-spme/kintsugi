# 2026-12-29 — Costi reali di AWS e verifica di M3b

**Chi:** Gianmarco · **Fase:** F6 · **Durata:** 2 h · **Issue:** #112 · **PR:** da aprire

## Cosa e perché

La #112 chiude la prova AWS: confronta il costo reale con la stima, calcola quanto costa una sessione e controlla il criterio di M3b (milestone «Prova AWS») punto per punto.

## Risultato

**Costo reale del 28/12**, letto in Cost Explorer il 29/12 (consumi al lordo dei crediti; AWS li segna ancora come provvisori). Quel giorno il cluster è stato acceso due volte: la prova (#111), 39 minuti con due macchine, e la prova generale (#204), 85 minuti con quattro macchine e l'ALB.

| Voce | Quantità fatturata | USD |
|---|---|---|
| Macchine `m7i-flex.large` | 4,85 ore | 0,493 |
| Control plane di EKS | 1,68 ore | 0,168 |
| ALB, con il traffico | 2 ore | 0,053 |
| Indirizzi pubblici | 4,88 ore | 0,024 |
| Dischi | 0,13 GB al mese | 0,011 |
| **Cluster** | | **0,749** |
| Letture di Cost Explorer (3) e registro delle immagini | | 0,030 |
| **Totale** | | **0,78** |

- **Torna con i crediti:** da 140 a 139,22 USD.
- **I prezzi sono quelli di listino:** costo diviso quantità dà 0,10175 USD l'ora per macchina, 0,10 per il control plane e 0,005 per indirizzo. Il costo orario del [piano delle sessioni](../piano-sessioni-aws.md), 0,571 USD, resta valido.
- **Il conto sul tempo di accensione è prudente:** 39 min × 0,35 + 85 min × 0,571 = 1,04 USD, contro 0,75 fatturati. Durante la creazione e la distruzione non si paga tutto: il control plane risulta acceso 1,68 ore su 2,07.

**Costo di una sessione** = costo orario × durata, creazione e distruzione comprese:

> 0,571 USD l'ora × 4,5 ore = **2,6 USD**

La durata viene dalla prima sessione, il 29/12: dalle 9:53 alle 13:53 per creare il cluster e fare i run, più la distruzione, arrotondata per eccesso. Il piano ipotizzava 5 ore. Con due sessioni la fase costa circa 0,8 + 2 × 2,6 = **6 USD**.

| Confronto | |
|---|---|
| Crediti | 139,22 USD: ne serve meno del 5 % |
| Allarme di budget | scatta a 0,01 USD di spesa **al netto dei crediti**: le sessioni non lo fanno scattare, una spesa vera sì |
| Soglia di D0028 (portata della fase AWS) | 20 USD: la decisione non si riapre |

**Verifica di M3b**, «Account con allarme di budget attivo; cluster creato e distrutto, costi e limiti noti»:

| Punto | Esito | Dove |
|---|---|---|
| Account con allarme di budget attivo | **passa** | [account](2026-12-28-account-aws.md) (#108) |
| Cluster creato e distrutto | **passa**: due volte il 28/12, con la pulizia a codice 0 | [prova](2026-12-28-prova-cluster-aws.md) (#111), [prova generale](2026-12-28-prova-generale-aws.md) (#204) |
| Costi noti | **passa** | questa voce |
| Limiti noti | **passa**: regione fissa (Stoccolma), famiglia `m5` rifiutata dal piano gratuito, 16 vCPU per la famiglia M, `m7i-flex.large` senza CPU piena garantita | D0009 (strumenti e regione per AWS) |

**M3b passa.** Non serve ripianificare: restano due sessioni, come deciso in D0028.

## Problemi e limiti

- **I costi arrivano in ritardo.** Quelli del 28/12 non c'erano ancora alle 9:55 del 29/12; c'erano nel pomeriggio. Durante una sessione la spesa si può solo calcolare.
- **Le due accensioni non si separano:** Cost Explorer dà il totale del giorno per voce, non per cluster.
- **Ogni lettura di Cost Explorer dalla riga di comando costa 0,01 USD.** È la voce più cara fuori dal cluster.
