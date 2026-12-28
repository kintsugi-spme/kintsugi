# AWS: il cluster delle sessioni

Le stesse V2 e V3 del cluster locale, su EKS (Kubernetes gestito da AWS), e i run che le misurano. Le scelte e i motivi sono in D0009 (strumenti e regione per AWS); quali run si fanno è nel [piano delle sessioni](../../report/piano-sessioni-aws.md).

**Acceso costa circa 0,57 USD l'ora** (prezzi di listino, traffico escluso) e consuma i crediti dell'account: si distrugge appena finita la sessione.

| Cosa | Valore |
|---|---|
| Regione e zone | Stoccolma, `eu-north-1` (`a`, `b` e `c`) |
| Kubernetes | 1.37, come in locale |
| Nodi | 4 `m7i-flex.large` (2 vCPU, 8 GiB, x86): `dati` in zona `a`, `calcolo` in `b` e in `c`, `jmeter` in `a` |
| NAT gateway | nessuno: i nodi hanno un indirizzo pubblico |
| Componenti aggiuntivi | driver EBS (nel file), AWS Load Balancer Controller (con Helm) |
| Etichetta comune | `progetto=kintsugi` |

Il nodo `jmeter` è riservato al generatore di carico (*taint*): non ci va nessun pod dell'applicazione, quindi JMeter non toglie CPU a quello che misura.

## Prima di cominciare

Servono AWS CLI (2.32 o successiva), `eksctl`, `kubectl`, `helm` e Docker. Dalla radice del repository:

```bash
aws login                                                       # credenziali temporanee, fuori dal repository
aws configure get region                                        # deve dire eu-north-1
eksctl create cluster -f deploy/aws/cluster.yaml --dry-run      # controlla il file, non crea nulla
```

La prova a vuoto controlla il file, non i limiti dell'account.

## Una sessione

Da questa cartella, con il commit già su GitHub e nessuna modifica in sospeso:

| Passo | Comando | Che cosa fa |
|---|---|---|
| 1 | `make immagini` | costruisce le due immagini per x86 e le pubblica nel registro dell'account (ECR), con l'impronta fissata |
| 2 | `make accendi CONFERMO=si` | controlla che l'account sia pulito, crea il cluster (circa 20 minuti) e ci mette tutto. **Da qui si paga** |
| 3 | `make prova-generale`, poi `make segui` | un run per configurazione in `data/aws-prova`: non sono misure |
| 4 | `make copia AMBIENTE=aws-prova`, poi `python3 harness/campagna/prova_generale.py data/aws-prova` dalla radice | dice se la prova è passata: se no, la sessione non parte |
| 5 | `make sessione ORE=4.5`, poi `make segui` | il run di controllo e i giri della sessione in `data/aws` |
| 6 | `make copia AMBIENTE=aws` | copia i dati sul computer e confronta la somma |
| 7 | `make spegni` | toglie tutto, distrugge il cluster (circa 15 minuti) e lancia `pulizia.sh` |

I run partono sulla macchina di JMeter e vanno avanti anche se il computer si scollega. Se `accendi` si ferma dopo che il cluster è nato, si riparte da `make prepara`. Nella seconda sessione, prima del passo 5, `make riporta AMBIENTE=aws` rimette la coda della prima.

A fine fase `make registro-togli` cancella le immagini: tra una sessione e l'altra restano, e occupano spazio a pagamento (pochi centesimi al mese).

Indirizzo del registro e permessi del cluster contengono l'identificativo dell'account: stanno in `.locale/`, che git ignora.

## Che cosa cambia rispetto al locale

Copie, risorse, sonde, tempi e configurazione dell'applicazione sono gli stessi: `k8s/v2` e `k8s/v3` partono dai manifest di `deploy/k8s`, e `test_manifest.py` fallisce se compare una differenza che non è in questo elenco.

| Che cosa | In locale | Su AWS |
|---|---|---|
| Immagine | caricata nei nodi | scaricata dal registro, con l'impronta; x86 invece di ARM |
| Copie dell'API | tutte sul nodo `calcolo` | una per zona, quindi una anche sul nodo `dati` |
| Ingresso | porta 8080 del computer, verso il Service | ALB interno alla rete, direttamente verso i pod |
| Copia pronta | quando risponde `/readyz` | quando risponde `/readyz` **e** anche l'ALB la considera pronta (*pod readiness gate*) |
| Dischi | del nodo | EBS `gp3`, nella zona di `dati` |
| JMeter e `run.py` | sul Mac | in un pod sul nodo `jmeter` |
| Guasti | segnale da `docker exec` nel nodo | stesso segnale dal pod `nodo`, che vede i processi della macchina |

**Il pod `nodo`** (`k8s/strumenti`) gira come root e vede i processi di tutta la macchina (`hostPID`): serve per il guasto e per leggere CPU e orologio. Non è privilegiato e non ha credenziali di Kubernetes.

**La macchina di JMeter** nel cluster può accendere, riavviare e togliere V2 e V3 e leggere le misure (`permessi.yaml`); in AWS può solo leggere lo stato delle copie nell'ALB.

## Distruggere

`make spegni` segue l'ordine giusto. **L'ordine conta:** ALB e dischi li crea Kubernetes, non `eksctl`; se si cancella prima il cluster possono restare accesi, e a pagamento.

- Se dice che ci sono run non copiati, prima `make copia`. `make spegni SENZA_DATI=si` distrugge lo stesso.
- Se si interrompe, si rilancia. Se il cluster non risponde più: `eksctl delete cluster -f cluster.yaml --wait`, poi `./pulizia.sh`; un bilanciatore o un disco che compare lì va tolto a mano.
- **La sessione è finita solo quando `pulizia.sh` esce con 0.**

## Controllare che non resti nulla a pagamento

`pulizia.sh` elenca le risorse rimaste nell'account. Legge soltanto, non cancella nulla. Serve l'accesso con `aws login`.

```bash
deploy/aws/pulizia.sh
```

**Quando lanciarlo:**

- **prima** di creare il cluster (`make accendi` lo fa da solo): deve uscire con 0, così quello che si trova dopo è della sessione;
- **dopo ogni distruzione** (`make spegni` lo fa da solo): finché non esce con 0 la sessione non è finita;
- ogni volta che un comando di `eksctl` si interrompe a metà.

| Codice | Vuol dire |
|---|---|
| 0 | non è rimasto nulla |
| 1 | è rimasto qualcosa, elencato riga per riga |
| 2 | almeno un controllo non è riuscito: **non** vuol dire che l'account è pulito |

Subito dopo la distruzione alcune risorse possono comparire ancora per qualche minuto: si aspetta e si rilancia. Se resta un bilanciatore, l'ha creato Kubernetes e `eksctl` non lo cancella: va tolto a mano.

Con `TIENI_IMMAGINI=si` le immagini nel registro si elencano ma non contano: serve tra una sessione e l'altra.

Guarda cluster EKS, pile CloudFormation, macchine, NAT gateway, bilanciatori, gruppi di sicurezza, dischi, snapshot, IP elastici, interfacce di rete e immagini nel registro nella regione di D0009 (strumenti e regione per AWS); macchine e NAT gateway anche nelle altre regioni, se l'account le può leggere.

## Provare senza AWS

Manifest, permessi, guasti e reset si provano su un cluster kind con le stesse etichette sui nodi: `make componenti` e `make v2` con `CONTESTO=kind-<nome>`, `IMMAGINE_APP=kintsugi:dev` e `IMMAGINE_JMETER=kintsugi-jmeter:dev`. Restano fuori ALB, dischi EBS, registro e permessi di AWS.
