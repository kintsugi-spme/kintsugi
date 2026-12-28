# 2026-12-28 — Prova del cluster AWS: creato, usato e distrutto

**Chi:** Gianmarco · **Fase:** F6 · **Durata:** 2 h · **Issue:** #111 · **PR:** da aprire

## Cosa e perché

La #111 chiede di creare il cluster con il file della #109, guardarlo funzionare e distruggerlo, per scoprire limiti, permessi e costi prima delle sessioni di M6. Il cluster è stato acceso il 28/12 dalle 13:16 alle 13:55, a Stoccolma, sul piano gratuito: due nodi `m7i-flex.large`, Kubernetes 1.37.

## Risultato

| Passo | Tempo | Esito |
|---|---|---|
| Prima di creare | | allarme di budget attivo; 16 vCPU concesse alla famiglia M, ne servivano 4 |
| `eksctl create cluster` | **1171 s** (19 min 31 s) | codice 0; il solo control plane circa 10 minuti |
| Nodi | | 2 pronti, uno in `eu-north-1a` e uno in `eu-north-1b` |
| Disco EBS di prova (1 GiB) | | creato da Kubernetes, montato e scritto da un pod |
| ALB di prova, interno | | attivo circa 3 minuti dopo aver avuto l'indirizzo (13:37:25, poi 13:40); risponde e manda le richieste a una copia per zona |
| *Pod readiness gate* | | funziona: il pod è pronto solo quando l'ALB lo considera sano |
| Togliere ALB e disco | 64 s | spariti da AWS prima di toccare il cluster |
| `eksctl delete cluster --wait` | **834 s** (13 min 54 s) | codice 0; circa 9 minuti per togliere i due nodi |
| Script di pulizia (#110) | | codice 1 a cluster acceso (18 risorse, 24 con l'ALB), **codice 0** alla fine |

**Costo.** Il costo reale non è ancora disponibile: il 28/12 alle 14:07 Cost Explorer non mostrava nessuna voce. Con i prezzi di listino la stima è sotto 0,25 USD. I crediti sono passati da 120 a 140 USD, perché accendere la prima macchina è una delle attività che AWS premia con 20 USD.

**Criteri della issue:**

| Criterio | Esito |
|---|---|
| 1. Nodi pronti, in più zone | **soddisfatto** |
| 2. Disco EBS e ALB creati e tolti prima del cluster | **soddisfatto** |
| 3. Distruzione finita e pulizia con codice 0 | **soddisfatto** |
| 4. Pulizia con codice 1 a cluster acceso | **soddisfatto** |
| 5. Tempi, costo reale, permessi o quote mancanti | **manca il costo reale** |
| 6. Limiti nella tabella degli strumenti | **soddisfatto** |

## Problemi e limiti

- **Il controller dell'ALB va installato solo a cluster finito.** L'ho installato alle 13:34:33, un minuto prima che `eksctl` gli desse i permessi (13:35:32): ha usato quelli del nodo e AWS lo ha rifiutato (403 su `DescribeLoadBalancers`). È bastato riavviarlo. L'ordine giusto è nel README di `deploy/aws`.
- **`m5` rifiutate dal piano gratuito:** già scritto nella voce sul file del cluster (#109).
- **Permessi:** con il ruolo dell'account non ne è mancato nessuno. Quali servano al minimo non è stato misurato.
- **`eksctl` avvisa** che il componente di rete (`vpc-cni`) usa i permessi del nodo invece di averne di propri. I pod hanno funzionato; non è stato cambiato.
- **Per le sessioni:** tra creazione e distruzione se ne va circa mezz'ora, e l'ALB non è pronto subito. Conviene un solo cluster e un solo ALB per tutta la sessione.
