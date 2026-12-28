#!/bin/bash
# Lancia una campagna sulla macchina di JMeter e torna subito: i run vanno avanti anche se il computer si scollega.
#
#   avvia-campagna.sh --ambiente aws-prova --giri 1        opzioni di harness/campagna/campagna.py
#
# `flock` lascia passare una sola campagna alla volta. L'uscita va in /lavoro/campagna.log (`make segui`).
set -euo pipefail
BLOCCO=/lavoro/campagna.blocco
DIARIO=/lavoro/campagna.log
if ! flock -n "$BLOCCO" true; then
  echo "errore: una campagna è già in corso (make segui)" >&2
  exit 1
fi
cd /lavoro/kintsugi
setsid nohup flock -n "$BLOCCO" python harness/campagna/campagna.py --piattaforma aws "$@" >"$DIARIO" 2>&1 </dev/null &
sleep 3
tail -n 5 "$DIARIO"
