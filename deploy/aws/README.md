# AWS: il cluster della prova

`cluster.yaml` descrive il cluster EKS (Kubernetes gestito da AWS) della prova di M3b; `eksctl` lo crea e lo distrugge. Le scelte e i motivi sono in D0009 (strumenti e regione per AWS).

**Acceso costa circa 0,32 USD l'ora** (0,35 con un ALB; prezzi di listino, traffico escluso) e consuma i crediti dell'account: si distrugge appena finita la prova.

| Cosa | Valore |
|---|---|
| Regione e zone | Stoccolma, `eu-north-1` (`a` e `b`) |
| Kubernetes | 1.37, come in locale |
| Nodi | 2 `m7i-flex.large` (2 vCPU, 8 GiB, x86), solo per la prova |
| NAT gateway | nessuno: i nodi hanno un indirizzo pubblico |
| Componenti aggiuntivi | driver EBS (nel file), AWS Load Balancer Controller (con Helm) |
| Etichetta comune | `progetto=kintsugi` |

## Prima di cominciare

Servono AWS CLI (2.32 o successiva), `eksctl`, `kubectl` e `helm`. Dalla radice del repository:

```bash
aws login                                                       # credenziali temporanee, fuori dal repository
aws configure get region                                        # deve dire eu-north-1
eksctl create cluster -f deploy/aws/cluster.yaml --dry-run      # controlla il file, non crea nulla
```

La prova a vuoto controlla il file, non i limiti dell'account. Il file ha creato il cluster il 28/12/2026 sul piano gratuito, in circa 20 minuti.

## Creare

```bash
eksctl create cluster -f deploy/aws/cluster.yaml
kubectl get nodes -L topology.kubernetes.io/zone                # due nodi, uno per zona
```

Poi il controller che crea l'ALB, **solo quando `eksctl create cluster` è finito**: i suoi permessi sono in `cluster.yaml` e sono l'ultima cosa che `eksctl` crea. Se il controller parte prima usa i permessi del nodo e AWS lo rifiuta (`AccessDenied`); si rimedia con `kubectl -n kube-system rollout restart deploy/aws-load-balancer-controller`. `defaultTags` mette l'etichetta comune sui bilanciatori:

```bash
VPC=$(aws eks describe-cluster --name kintsugi-prova --query cluster.resourcesVpcConfig.vpcId --output text)
helm install aws-load-balancer-controller aws-load-balancer-controller \
  --repo https://aws.github.io/eks-charts --version 3.8.0 --namespace kube-system \
  --set clusterName=kintsugi-prova --set region=eu-north-1 --set vpcId="$VPC" \
  --set serviceAccount.name=aws-load-balancer-controller --set defaultTags.progetto=kintsugi
```

## Distruggere

**L'ordine conta.** ALB e dischi li crea Kubernetes, non `eksctl`: se si cancella prima il cluster possono restare accesi, e a pagamento.

1. Togliere gli Ingress e i volumi (`kubectl delete ingress,pvc --all --all-namespaces`), dopo i pod che usano i volumi.
2. Aspettare che ALB e dischi spariscano da AWS.
3. Distruggere il cluster e aspettare la fine:

```bash
eksctl delete cluster -f deploy/aws/cluster.yaml --wait
```

4. Controllare che non resti nulla a pagamento, con lo script qui sotto.

## Controllare che non resti nulla a pagamento

`pulizia.sh` elenca le risorse rimaste nell'account. Legge soltanto, non cancella nulla. Serve l'accesso con `aws login`.

```bash
deploy/aws/pulizia.sh
```

**Quando lanciarlo:**

- **prima** di creare il cluster: deve uscire con 0, così quello che si trova dopo è della sessione;
- **dopo ogni distruzione**, della prova e di ogni sessione di M6: finché non esce con 0 la sessione non è finita;
- ogni volta che un comando di `eksctl` si interrompe a metà.

| Codice | Vuol dire |
|---|---|
| 0 | non è rimasto nulla |
| 1 | è rimasto qualcosa, elencato riga per riga |
| 2 | almeno un controllo non è riuscito: **non** vuol dire che l'account è pulito |

Subito dopo la distruzione alcune risorse possono comparire ancora per qualche minuto: si aspetta e si rilancia. Se resta un bilanciatore, l'ha creato Kubernetes e `eksctl` non lo cancella: va tolto a mano.

Guarda cluster EKS, pile CloudFormation, macchine, NAT gateway, bilanciatori, gruppi di sicurezza, dischi, snapshot, IP elastici e interfacce di rete nella regione di D0009 (strumenti e regione per AWS); macchine e NAT gateway anche nelle altre regioni, se l'account le può leggere.
