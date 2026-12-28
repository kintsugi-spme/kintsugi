#!/bin/bash
# Prepara la macchina di JMeter e poi resta in attesa: i run si lanciano con `kubectl exec` (deploy/aws/Makefile).
#
#   1. kubectl con i permessi del pod (deploy/aws/k8s/strumenti/permessi.yaml), nel contesto `kintsugi-aws`;
#   2. il repository in /lavoro/kintsugi, al commit scritto nell'indirizzo dell'immagine dell'app.
# /lavoro sta sul disco del nodo: se il pod riparte, repository e dati dei run ci sono già.
set -euo pipefail
rm -f /tmp/pronto
PERMESSI=/var/run/secrets/kubernetes.io/serviceaccount
REPOSITORY=${REPOSITORY:-https://github.com/kintsugi-spme/kintsugi.git}

kubectl config set-cluster kintsugi-aws --server="https://$KUBERNETES_SERVICE_HOST:$KUBERNETES_SERVICE_PORT" \
  --certificate-authority="$PERMESSI/ca.crt" >/dev/null
# Il file e non il suo contenuto: Kubernetes rinnova il permesso ogni ora e kubectl rilegge il file.
kubectl config set users.jmeter.tokenFile "$PERMESSI/token" >/dev/null
kubectl config set-context kintsugi-aws --cluster=kintsugi-aws --user=jmeter --namespace=default >/dev/null
kubectl config use-context kintsugi-aws >/dev/null

COMMIT=$(sed -nE 's/.*:([0-9a-f]{40})(@.*)?$/\1/p' <<<"${IMMAGINE_APP:-}")
if [ -n "$COMMIT" ]; then
  [ -d kintsugi/.git ] || git clone --quiet "$REPOSITORY" kintsugi
  git -C kintsugi fetch --quiet origin
  git -C kintsugi checkout --quiet --detach "$COMMIT"
  echo "repository al commit $COMMIT"
else
  # Solo nelle prove su kind, con l'immagine `kintsugi:dev`: il codice ce lo mette chi prova.
  echo "nessun commit in IMMAGINE_APP: il repository non è stato scaricato"
fi
touch /tmp/pronto
exec sleep infinity
