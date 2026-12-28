#!/bin/bash
# Costruisce le immagini per i nodi di AWS (processori x86) e le pubblica nel registro dell'account (ECR), issue #203.
#
#   deploy/aws/immagini.sh        lo lancia `make immagini`; serve Docker acceso e l'accesso con `aws login`
#
# Scrive .locale/immagini.env, che non si versiona: l'indirizzo contiene l'identificativo dell'account. Ogni immagine è
# indicata con il commit e con l'impronta (sha256): i nodi scaricano proprio quella.
set -euo pipefail
cd "$(dirname "$0")"
export AWS_PAGER=""
REGIONE=${REGIONE:-eu-north-1}
nascondi() { sed -E 's/[0-9]{12}/<account>/g'; }

# Le immagini e gli script dei run vengono dallo stesso commit, che la macchina di JMeter scarica da GitHub.
if [ -n "$(git status --porcelain)" ]; then
  echo "errore: ci sono modifiche non salvate in un commit: le immagini non corrisponderebbero a nessun commit" >&2
  exit 1
fi
COMMIT=$(git rev-parse HEAD)
git fetch --quiet origin
if [ -z "$(git branch --remotes --contains "$COMMIT")" ]; then
  echo "errore: il commit $COMMIT non è su GitHub: la macchina di JMeter non potrebbe scaricarlo" >&2
  exit 1
fi

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGISTRO=$ACCOUNT.dkr.ecr.$REGIONE.amazonaws.com
aws ecr get-login-password --region "$REGIONE" | docker login --username AWS --password-stdin "$REGISTRO" 2>&1 | grep -v WARNING | nascondi
trap 'docker logout "$REGISTRO" >/dev/null' EXIT

mkdir -p .locale
TMP=$(mktemp -d)
pubblica() {  # pubblica NOME CARTELLA VARIABILE
  aws ecr describe-repositories --region "$REGIONE" --repository-names "kintsugi/$1" >/dev/null 2>&1 \
    || aws ecr create-repository --region "$REGIONE" --repository-name "kintsugi/$1" --tags Key=progetto,Value=kintsugi >/dev/null
  docker buildx build --platform linux/amd64 --provenance=false --push --metadata-file "$TMP/$1.json" \
    --tag "$REGISTRO/kintsugi/$1:$COMMIT" "$2" 2>&1 | nascondi
  impronta=$(sed -nE 's/.*"containerimage.digest": *"(sha256:[0-9a-f]{64})".*/\1/p' "$TMP/$1.json" | head -1)
  [ -n "$impronta" ] || { echo "errore: impronta di kintsugi/$1 non trovata" >&2; exit 1; }
  echo "$3=$REGISTRO/kintsugi/$1:$COMMIT@$impronta" >>"$TMP/immagini.env"
  echo "kintsugi/$1: $impronta"
}
pubblica app ../../app IMMAGINE_APP
pubblica jmeter jmeter IMMAGINE_JMETER
mv "$TMP/immagini.env" .locale/immagini.env
echo "immagini del commit $COMMIT pubblicate"
