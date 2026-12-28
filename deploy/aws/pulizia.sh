#!/bin/bash
# Elenca le risorse AWS rimaste nell'account che costano, o che tengono in vita qualcosa che costa (issue #110).
# Legge soltanto: non cancella e non modifica nulla.
#
#   deploy/aws/pulizia.sh                    nella regione di D0009
#   REGIONE=eu-west-1 deploy/aws/pulizia.sh  in un'altra
#   TIENI_IMMAGINI=si deploy/aws/pulizia.sh  le immagini nel registro si elencano ma non contano: tra una sessione e
#                                            l'altra di M6 restano (pochi centesimi al mese), a fine fase si tolgono
#
# Codice di uscita:  0  non è rimasto nulla
#                    1  è rimasto qualcosa: è elencato
#                    2  almeno un controllo non è riuscito: NON vuol dire che l'account è pulito
#
# Elenca tutto quello che trova, anche senza l'etichetta del progetto: una risorsa creata per sbaglio non ce l'ha.
# Le macchine e i NAT gateway si cercano in tutte le regioni attive.
set -u
export AWS_PAGER=""

REGIONE=${REGIONE:-eu-north-1}
INSIEME=8   # letture in parallelo
TMP=$(mktemp -d) || exit 2
trap 'rm -rf "$TMP"' EXIT
N=0

# Gli errori di AWS contengono l'identificativo dell'account: non deve finire nel diario.
nascondi() { sed -E 's/[0-9]{12}/<account>/g'; }

# cerca NOME REGIONE COMANDO...: lancia una lettura; il risultato lo legge `riepilogo`.
cerca() {
  local base
  N=$((N + 1))
  base=$TMP/$(printf '%03d' "$N")
  printf '%s\n%s\n' "$1" "$2" >"$base.voce"
  shift
  ( aws "${@:2}" --region "$1" --output text >"$base.out" 2>"$base.err"; echo $? >"$base.codice" ) &
  [ $((N % INSIEME)) -ne 0 ] || wait
}

macchine_e_nat() {  # macchine_e_nat REGIONE
  cerca "Macchine EC2" "$1" ec2 describe-instances \
    --filters Name=instance-state-name,Values=pending,running,shutting-down,stopping,stopped \
    --query 'Reservations[].Instances[].[InstanceId,InstanceType,State.Name]'
  cerca "NAT gateway" "$1" ec2 describe-nat-gateways --filter Name=state,Values=pending,available,deleting \
    --query 'NatGateways[].[NatGatewayId,State]'
}

if ! aws sts get-caller-identity >/dev/null 2>"$TMP/accesso"; then
  echo "Accesso ad AWS non riuscito (rifare 'aws login'):" >&2
  nascondi <"$TMP/accesso" >&2
  exit 2
fi
if ! REGIONI=$(aws ec2 describe-regions --region "$REGIONE" --query 'Regions[].[RegionName]' --output text 2>"$TMP/regioni") \
    || [ -z "$REGIONI" ]; then
  echo "Elenco delle regioni non riuscito:" >&2
  nascondi <"$TMP/regioni" >&2
  exit 2
fi

cerca "Cluster EKS" "$REGIONE" eks list-clusters --query 'clusters[].[@]'
cerca "Pile CloudFormation" "$REGIONE" cloudformation describe-stacks --query 'Stacks[].[StackName,StackStatus]'
macchine_e_nat "$REGIONE"
cerca "Bilanciatori (ALB, NLB)" "$REGIONE" elbv2 describe-load-balancers \
  --query 'LoadBalancers[].[LoadBalancerName,Type,State.Code]'
cerca "Bilanciatori classici" "$REGIONE" elb describe-load-balancers \
  --query 'LoadBalancerDescriptions[].[LoadBalancerName]'
cerca "Gruppi di sicurezza" "$REGIONE" ec2 describe-security-groups \
  --query "SecurityGroups[?GroupName!='default'].[GroupId,GroupName]"
cerca "Dischi EBS" "$REGIONE" ec2 describe-volumes --query 'Volumes[].[VolumeId,Size,State]'
cerca "Snapshot dei dischi" "$REGIONE" ec2 describe-snapshots --owner-ids self \
  --query 'Snapshots[].[SnapshotId,VolumeSize,State]'
cerca "IP elastici" "$REGIONE" ec2 describe-addresses --query 'Addresses[].[AllocationId,PublicIp]'
cerca "Interfacce di rete" "$REGIONE" ec2 describe-network-interfaces \
  --query 'NetworkInterfaces[].[NetworkInterfaceId,Status,Description]'
cerca "Immagini nel registro (ECR)" "$REGIONE" ecr describe-repositories --query 'repositories[].[repositoryName]'
for r in $REGIONI; do
  [ "$r" = "$REGIONE" ] || macchine_e_nat "$r"
done
wait

trovate=0 falliti=0 altre=0 vietate=""
echo "Regione $REGIONE"
for voce in "$TMP"/*.voce; do
  base=${voce%.voce}
  { read -r nome; read -r regione; } <"$voce"
  codice=$(cat "$base.codice" 2>/dev/null || echo "nessuno")
  dove=""
  [ "$regione" = "$REGIONE" ] || dove=" in $regione"
  if [ "$codice" != 0 ]; then
    # Su un account «a progetti» AWS vieta ogni azione fuori dalla sua regione: lì non si può leggere né creare.
    # Vale solo per le altre regioni: nella nostra un divieto è un controllo mancato.
    if [ -n "$dove" ] && grep -q 'explicit deny in a service control policy' "$base.err"; then
      case " $vietate " in *" $regione "*) ;; *) vietate="$vietate $regione" ;; esac
      continue
    fi
    falliti=$((falliti + 1))
    echo "  ERRORE   $nome$dove: controllo non riuscito"
    nascondi <"$base.err" | sed '/^$/d; s/^/             /'
  elif [ -s "$base.out" ] && [ "$nome" = "Immagini nel registro (ECR)" ] && [ "${TIENI_IMMAGINI:-}" = si ]; then
    echo "  tenuto   $nome: $(wc -l <"$base.out" | tr -d ' '), da togliere a fine fase (make registro-togli)"
  elif [ -s "$base.out" ]; then
    trovate=$((trovate + $(wc -l <"$base.out")))
    echo "  RIMASTO  $nome$dove:"
    nascondi <"$base.out" | sed 's/^/             /'
  elif [ -z "$dove" ]; then
    echo "  ok       $nome: nessuno"
  else
    altre=$((altre + 1))
  fi
done
echo "Altre regioni (macchine e NAT gateway): $altre letture senza risorse, $(echo $vietate | wc -w | tr -d ' ') regioni vietate all'account"

if [ "$trovate" -gt 0 ]; then
  echo "RIMASTE $trovate risorse: da togliere, poi rilanciare."
  [ "$falliti" -eq 0 ] || echo "In più $falliti controlli non sono riusciti."
  exit 1
fi
if [ "$falliti" -gt 0 ]; then
  echo "NON SI SA: $falliti controlli non sono riusciti."
  exit 2
fi
echo "Non è rimasto nulla a pagamento."
