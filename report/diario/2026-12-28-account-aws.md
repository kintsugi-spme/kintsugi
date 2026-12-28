# 2026-12-28 — Account AWS: cosa include e dove ci scostiamo dalla issue

**Chi:** Gianmarco · **Fase:** F6 · **Durata:** 1 h · **Issue:** #108 · **PR:** da aprire

## Cosa e perché

La #108 chiede un account AWS pronto per la prova di M3b (creare e distruggere il cluster, con costi e limiti): piano a pagamento, due fattori, utente non amministratore, allarme di budget e riga di comando configurata. L'account è aperto e la prova ci ha girato sopra, ma alcuni punti sono diversi da come li chiedeva la issue.

## Risultato

| Cosa | Esito |
|---|---|
| Tipo di account | quello nuovo di AWS, «a progetti»: il proprietario è un profilo AWS Builder ID e l'utente principale (root) non esiste |
| Piano | gratuito, attivo fino al 28/06/2027 |
| Crediti | 120 USD |
| EKS incluso | **sì**: è nell'elenco dei servizi del piano gratuito e il 28/12 il cluster della prova è partito (#111) |
| Regione | Stoccolma (`eu-north-1`), assegnata da AWS e non modificabile (#109) |
| vCPU concesse alle macchine della famiglia M | 16 |
| Allarme di budget | attivo: avvisa per email due indirizzi appena la spesa del mese, tolti i crediti, supera 0,01 USD |
| Riga di comando | AWS CLI 2.44.8 ed eksctl 0.234.0; accesso con `aws login`, credenziali temporanee fuori dal repository |

**Criteri della issue:**

| Criterio | Esito |
|---|---|
| 1. L'accesso come root chiede il secondo fattore | **non applicabile** così com'è scritto: su questo tipo di account root non esiste |
| 2. `aws sts get-caller-identity` risponde con l'utente IAM, non con root | **in parte**: non è root, ma un ruolo con permessi pieni |
| 3. Allarme di budget attivo, con l'email di entrambi | **soddisfatto**: due indirizzi |
| 4. Nel diario piano, EKS, crediti e permessi | **soddisfatto** con questa voce |

**Gli scostamenti, da approvare nella revisione:**

- **Piano gratuito invece di Paid.** La issue chiedeva Paid nel dubbio che EKS non fosse incluso: lo è. Sul piano gratuito AWS non addebita nulla, e a crediti finiti l'account si ferma. Il passaggio a Paid non si può annullare. Il prezzo è che le macchine `m5` di D0009 (strumenti e regione per AWS) sono rifiutate: la scelta per le sessioni di M6 si fa dopo la prova.
- **Permessi pieni invece di un utente limitato.** `aws login` dà il ruolo `AccountFullAccessRole`. L'account serve solo a questo progetto e le credenziali scadono da sole; un utente con i permessi minimi di `eksctl` sarebbe comunque largo, perché deve creare ruoli e pile CloudFormation. Quali permessi siano serviti davvero non è stato misurato.
- **Protezione dell'accesso.** Il criterio parla di root, che qui non c'è. Come si protegge l'accesso del proprietario lo concordano i due autori fuori dal repository, che è pubblico; se si passa a Paid va rivisto, perché da lì in poi un abuso costerebbe soldi e non solo crediti.

## Problemi e limiti

- **L'allarme non vede un cluster dimenticato acceso.** Conta la spesa al netto dei crediti, che resta a zero finché ce ne sono. Per questo c'è lo script di pulizia (#110).
- **Se i crediti finiscono** AWS chiude l'accesso all'account e alle sue risorse: niente di importante va tenuto solo lì.
