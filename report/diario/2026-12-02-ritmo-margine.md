# 2026-12-02 — ritmo.py: margine minimo dopo la fine del profilo

**Chi:** Francesco · **Fase:** F4 · **Durata:** 0,5 h · **Issue:** #149 · **PR:** #150

## Cosa e perché

Con la #150 `analysis/ritmo.py` conta a parte le richieste partite dopo la fine del profilo ed esce con codice 1 («il run va esaminato»). Una richiesta conta ancora nel profilo se parte entro un intervallo tra due arrivi dopo la fine (1 / ritmo dell'ultimo tratto).

Nella revisione Gianmarco ha lanciato `ritmo.py` di `main` e quello della PR su 37 run veri con `carico.json` (scalate di capacità, svuotamento dei worker, prove di guasto). In 36 l'uscita è identica; in uno no: la scalata `capacita-V2-20261130-172629`, ultimo gradino a 2000 richieste/s. JMeter ha inviato esattamente le 462 000 richieste del profilo, ma con la PR 8 risultavano «dopo la fine» e lo script usciva con codice 1, mentre su `main` il run era «entro la tolleranza».

## Risultato

- **La causa è JMeter, non il run.** A 2000 richieste/s un intervallo dura 0,5 ms, ma JMeter scrive gli istanti di invio a gruppi: le ultime 8 richieste hanno lo stesso istante, 4 ms dopo la fine del profilo.
- **Correzione:** il margine non scende sotto 0,1 s (`MARGINE_MINIMO_S` in `ritmo.py`, proposta di Gianmarco): molto sopra i 4 ms visti e molto sotto un client che continua a inviare (nel test della #149 la prima richiesta oltre è a 0,5 s). Con i ritmi bassi non cambia niente: a 10 richieste/s l'intervallo è già 0,1 s.
- Gianmarco l'ha provato su una copia: i test di `analysis` passano senza cambiarli e i 37 run danno la stessa uscita di `main`.
- Test nuovo: profilo a 1000 e 2000 richieste/s con le ultime 8 richieste 4 ms dopo la fine (dentro il profilo) e una 0,2 s dopo (fuori). Con il margine di prima il test fallisce.

## Problemi e limiti

- **JMeter raggruppa gli istanti di invio** in blocchi di qualche millisecondo: a ritmi alti l'ordine degli invii nel log non ha la risoluzione dell'intervallo tra due arrivi. Nella campagna il ritmo più alto è W3 su V2 (420 richieste/s, intervallo 2,4 ms): senza il margine minimo un run buono poteva uscire con codice 1 e risultare «completato con problemi».
- Il margine di 0,1 s è una scelta, non una misura: copre i 4 ms visti con un fattore 25. Se un run mostrasse gruppi più larghi, `ritmo.py` lo segnalerebbe con il codice 1 e la riga `oltre`.
