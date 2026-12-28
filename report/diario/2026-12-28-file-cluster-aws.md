# 2026-12-28 — File del cluster AWS: cosa permette l'account e quali scelte cambiano

**Chi:** Gianmarco · **Fase:** F6 · **Durata:** 1 h · **Issue:** #109 · **PR:** da aprire

## Cosa e perché

La #109 chiede il file con cui `eksctl` crea il cluster della prova, secondo D0009 (strumenti e regione per AWS). Prima di scriverlo ho controllato cosa permette l'account aperto oggi (#108): due scelte di D0009, la regione e la famiglia `m5`, non si possono rispettare.

## Risultato

Controlli fatti con letture e con una sola accensione tentata, rifiutata: nessuna risorsa creata, nessuna spesa.

| Controllo | Comando | Esito |
|---|---|---|
| Kubernetes su EKS | `aws eks describe-cluster-versions` | 1.37 disponibile e predefinita, supporto standard fino al 01/12/2027 |
| Zone | `aws ec2 describe-availability-zones` | tre a Stoccolma (`eu-north-1`), tutte disponibili |
| vCPU concesse | `aws service-quotas get-service-quota --service-code ec2 --quota-code L-1216C47A` | 16: bastano per 4 macchine da 2 vCPU; 4 `m5.xlarge` le userebbero tutte |
| Piano e crediti | `aws freetier get-account-plan-state --region us-east-1` | piano gratuito, 120 USD di crediti |
| `m5.large`, richiesta a vuoto | `aws ec2 run-instances --dry-run …` | accettata |
| `m5.large`, accensione vera | `aws ec2 run-instances …` | **rifiutata**: «not eligible for Free Tier» |
| Tipi ammessi | `aws ec2 describe-instance-types --filters Name=free-tier-eligible,Values=true` | `m7i-flex.large`, `c7i-flex.large`, `t3` e `t4g` micro e small |
| File del cluster | `eksctl create cluster -f deploy/aws/cluster.yaml --dry-run` | nessun errore (eksctl 0.234.0) |

Scelte, proposte come aggiornamento di D0009:

- **Regione: Stoccolma.** L'account è del nuovo tipo «a progetti» di AWS: la regione è assegnata all'apertura e non si cambia. L'alternativa era un secondo account con l'iscrizione avanzata; abbiamo tenuto questo perché era già attivo e su AWS non ci sono misure da rifare.
- **Istanze: due `m7i-flex.large` in due zone, solo per la prova.** Hanno le 2 vCPU e gli 8 GiB della `m5.large`. AWS garantisce il 40 % della CPU e promette la CPU piena per il 95 % del tempo: per una misura sotto carico è una possibile causa nascosta delle differenze. Il tipo per le sessioni si sceglie dopo la prova.
- **Niente NAT gateway.** Costa 0,046 USD l'ora più il suo indirizzo; senza, si pagano gli indirizzi dei due nodi (0,005 USD l'ora l'uno). I nodi sono in sottoreti pubbliche, senza porte aperte da fuori.
- **Driver EBS nel file, AWS Load Balancer Controller con Helm.** Il secondo non è tra i componenti aggiuntivi di EKS; i permessi di tutti e due sono nel file.
- **Etichetta `progetto=kintsugi`.** Dischi e bilanciatori creati da Kubernetes non la ereditano dal cluster: va data al driver EBS e al controller.

**Prezzi letti dal listino di AWS** (USD l'ora), al posto di quelli di terzi e della Virginia usati il 22/12:

| Voce | Stoccolma | Irlanda |
|---|---|---|
| `m5.large` | 0,102 | 0,107 |
| `m5.xlarge` | 0,204 | 0,214 |
| `m7i-flex.large` | 0,10175 | non letto |
| Controllo di EKS | 0,10 | 0,10 |
| NAT gateway | 0,046 | 0,048 |
| ALB, quota fissa | 0,02394 | 0,0252 |

Il cluster della prova costa quindi circa 0,32 USD l'ora: 0,10 + 2 × 0,10175 + 2 × 0,005 per gli indirizzi, più meno di un centesimo di dischi. Con un ALB acceso, e i suoi due indirizzi, circa 0,35. È un conto sui prezzi, non una misura: il costo reale lo dà la prova (#111).

## Problemi e limiti

- **La richiesta a vuoto di EC2 non vede i limiti del piano:** ha accettato la `m5.large` che l'accensione vera ha rifiutato. Lo stesso vale per il `--dry-run` di `eksctl`, che controlla il file e non l'account. Per questo il cluster è stato creato davvero lo stesso giorno (#111): il piano gratuito lo permette.
- **Permessi nel file:** `eksctl` non accetta per il driver EBS né i permessi predefiniti (`wellKnownPolicies`) né le etichette sul ruolo; si indica la policy di AWS per nome.
- **L'etichetta non arriva dappertutto.** Con il cluster acceso l'avevano macchine, dischi (anche quello creato da Kubernetes), bilanciatore e rete; non il gruppo di sicurezza creato da EKS e quattro interfacce di rete. Lo script di pulizia elenca quindi tutto, con o senza etichetta (#110).
- **Letture in altre regioni:** secondo la documentazione di AWS, su questo tipo di account sono vietate. Da tenere presente per lo script di pulizia (#110), che dovrebbe guardare anche lì.
- **Architettura:** le istanze sono x86, il Mac delle misure è ARM (D0011). Da dichiarare nel confronto di RQ6.
