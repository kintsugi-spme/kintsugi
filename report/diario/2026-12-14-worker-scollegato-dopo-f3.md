# 2026-12-14 — Worker scollegato dopo l'arresto del broker

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1,5 h · **Issue:** #183 · **PR:** #184

## Cosa e perché

In un run di prova di F3 (arresto del broker) su V3, `20261213-134517-V3-F3-W1-r1`, due worker su tre sono rimasti scollegati per circa 80 s con il broker pronto dopo 4 s: completamento fermo 103 s, 2.693 ordini in ritardo, run valido. Nelle cinque ripetizioni non è successo e i log del primo erano andati persi. Il blocco si è riprodotto sul cluster uccidendo il broker in ciclo, con un carico di 27 ordini/s, e fotografando le attese dei worker (`python -m asyncio pstree` da un container di debug) e le connessioni dei nodi (`conntrack -L`).

## Risultato

**Causa:** `app/worker.py` apriva il collegamento al broker senza limite di tempo, e un tentativo TCP senza risposta teneva fermo il worker.

- Con il kill: il tentativo è rimasto in `SYN_SENT` verso l'indirizzo del Service, senza la traduzione in quello del pod, cioè è partito mentre il Service non aveva pod dietro. Le ripetizioni di Linux riusano la stessa connessione e non arrivano al broker tornato.
- Con la chiusura ordinata del broker (pod cancellato): i tentativi puntavano ancora all'indirizzo del pod vecchio.

**Correzione:** ogni tentativo dura al massimo 2 s (`TEMPO_CONNESSIONE_S`), poi se ne apre uno nuovo.

| Prova sul cluster | Prima | Dopo |
|---|---|---|
| Kill del broker, con broker e worker nuovi a ogni giro | un blocco all'undicesimo giro (un worker, 72 s) | 40 giri: ultimo worker ricollegato 4,0–7,1 s dopo il kill, mediana 4,1 s (riavvio del broker compreso) |
| Chiusura ordinata con i worker accesi | una prova: i tre worker fermi circa 140 s | 5 prove: tre consumatori entro 10 s; nessun tentativo scaduto, quindi il caso appeso non si è ripresentato |

Nei 40 giri con il kill il tentativo senza risposta si è ripresentato due volte (due worker ciascuna): scaduto dopo 2 s, i worker si sono ricollegati a circa 7 s dal guasto.

**Previsione:** `08-previsioni.tex` dà 1–5 s per la riconnessione al broker. Con la correzione tre giri su 40 la superano (5,2–7,1 s, contati dal kill). La previsione non si tocca.

## Problemi e limiti

- **API.** Dopo un giorno di prove e una trentina di riavvii del broker ogni copia aveva circa 190 collegamenti verso il broker invece di uno. Dalla lettura del codice (non provato a parte): la scadenza di 1,5 s interrompe `connect_robust`, che lascia in sottofondo il collegamento a riprovare. Non si corregge qui; nei run il reset ricrea le copie prima di ognuno.
- **Log dei pod.** Il banco di prova non li salva: per questo il blocco del 13/12 non si poteva spiegare a posteriori.
- Dopo la correzione non si è fatto un run con `run.py`: le prove sono in ciclo, con lo stesso script del guasto.
