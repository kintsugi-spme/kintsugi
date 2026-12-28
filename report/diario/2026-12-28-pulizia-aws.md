# 2026-12-28 — Script di pulizia AWS: provato sull'account vuoto

**Chi:** Gianmarco · **Fase:** F6 · **Durata:** 1 h · **Issue:** #110 · **PR:** da aprire

## Cosa e perché

La #110 chiede uno script che elenchi, senza cancellare, ciò che resta a pagamento dopo la prova e dopo ogni sessione: un cluster dimenticato acceso costa ogni ora e consuma i crediti dell'account.

## Risultato

`deploy/aws/pulizia.sh` lanciato sull'account vuoto, a Stoccolma: undici controlli, nessuna risorsa, codice 0, in 12 s. Lo stesso giorno, con il cluster della prova acceso (#111), ha elencato le risorse vere ed è uscito con codice 1: 18 risorse con il solo cluster, 24 con un bilanciatore e due copie dell'app di prova. Con un comando `aws` finto ventuno prove coprono anche gli altri casi: ognuna delle undici risorse, da sola, porta al codice 1.

Due scelte:

- **Un controllo non riuscito dà codice 2, non 0.** Con la sessione scaduta o senza rete lo script non vede risorse, ma questo non vuol dire che non ci siano.
- **Elenca tutto, non solo ciò che ha l'etichetta `progetto=kintsugi`.** Una risorsa creata per sbaglio l'etichetta non ce l'ha, e l'account serve solo a questo progetto.

## Problemi e limiti

- **Le altre regioni non si possono leggere.** L'account rifiuta la lettura di macchine e NAT gateway in tutte le altre 16 regioni attive. Secondo la documentazione di AWS il divieto vale per ogni azione, quindi anche per la creazione. Lo script lo dice («16 regioni vietate all'account») e non lo conta come errore; un divieto nella nostra regione invece sì.
- **Quattro interfacce di rete e un gruppo di sicurezza creati da EKS non hanno l'etichetta:** cercando solo quella non si sarebbero visti.
