# 2026-12-28 — Prova generale su AWS: 8 run validi su 8

**Chi:** Gianmarco · **Fase:** F6 · **Durata:** 2 h · **Issue:** #203, #204 · **PR:** da aprire

## Cosa e perché

Il [piano delle sessioni](../piano-sessioni-aws.md) chiede un giro completo, un run per ognuna delle 7 configurazioni, prima di misurare. Serve a dire se cluster, guasti e misure funzionano. **Questi run non sono misure:** stanno in `data/aws-prova/` e non entrano nei risultati.

## Risultato

**Passata:** `harness/campagna/prova_generale.py` esce con 0. Codice al commit d407424, seme della campagna 457272089.

| Run | Fermo accettazione (s) | Fermo completamento (s) | Ordini falliti / inviati | Persi |
|---|---|---|---|---|
| W1 V2, controllo | | | 0 / 7290 | 0 |
| W1 V2 | | | 0 / 7290 | 0 |
| W1 V3 | | | 0 / 7290 | 0 |
| W2 V3 | | | 0 / 10885 | 0 |
| F1 V2 | 1,557 | 0 | 15 / 5729 | 0 |
| F1 V3 | 1,305 | 0 | 12 / 5739 | 0 |
| F2 V3 | 0 | 0 | 0 / 5715 | 0 |
| F3 V3 | 2,724 | 5,057 | 72 / 5795 | 0 |

- **Macchine:** CPU media del nodo più carico tra 7,1 e 10,5 %, contro il 70 % oltre il quale ci si ferma; quota tolta da AWS 0,01 %. Le `m7i-flex.large` non hanno rallentato.
- **Orologi:** scarto massimo 0,3 ms. Incertezza dell'istante del guasto tra 5 e 14,3 ms.
- **File:** gli stessi di un run locale, più `nodi.csv`, `orologi.json` e, con un guasto, `alb.csv`.
- **ALB:** in F1 su V2 la copia colpita esce perché Kubernetes la segna non pronta e il controller la toglie dall'ALB, non per i controlli di salute dell'ALB: le due cose distano circa 1 s.

| Tempi | |
|---|---|
| Creazione del cluster | 18 min (17:13-17:31) |
| Componenti, ALB e primo avvio di V3 | circa 4 min |
| Il giro, con il run di controllo e quattro cambi di versione | 48 min (17:35-18:23) |
| Distruzione, con ALB e dischi tolti prima | 14 min (18:24-18:38) |

**Criteri che chiedevano il cluster acceso:**

| Criterio | Esito |
|---|---|
| #203, 1: V2 e V3 partono, un ordine attraverso l'ALB arriva nel database | **soddisfatto** |
| #203, 4: pulizia con codice 0 dopo la distruzione | **soddisfatto**; restano nel registro le due immagini, tenute di proposito fino a fine fase |
| #204, 1: un run valido per configurazione, con gli stessi file | **soddisfatto** |
| #204, 2: istante del guasto con incertezza e scarto degli orologi | **soddisfatto** |
| #204, 3: `analysis/risultati.py` li legge senza modifiche | **soddisfatto** |
| #204, 5: dati copiati e verificati, fuori dalle misure | **soddisfatto** |

## Problemi e limiti

- **PyYAML mancante:** il Python del computer non l'aveva e l'installazione si è fermata a cluster già acceso. Ora `make accendi` lo controlla prima.
- **Certificato del controller dell'ALB:** ripetendo `make prepara`, Helm lo rigenera e i pod del controller tengono il vecchio; il cluster rifiuta ogni Service nuovo. Ora il controller si riavvia sempre. Provato sul cluster prima di distruggerlo.
- **`alb.csv` ha anche le copie del run precedente**, segnate `draining` e senza nome del pod: l'ALB le tiene per 5 minuti dopo che sono sparite. Nel confronto si contano solo le copie del run.
