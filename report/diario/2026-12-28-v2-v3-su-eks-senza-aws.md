# 2026-12-28 — V2, V3 e i run di AWS provati prima di accendere AWS

**Chi:** Gianmarco · **Fase:** F6 · **Durata:** ? h · **Issue:** #203, #204 · **PR:** da aprire

## Cosa e perché

Il cluster AWS costa circa 0,57 USD l'ora: gli errori che si possono trovare gratis si cercano prima. Manifest, permessi, guasti e run per AWS sono stati provati su un secondo cluster kind che gli somiglia: quattro nodi con le stesse etichette, tre zone finte, uno riservato a JMeter. Le misure di questa prova non valgono come risultati.

## Risultato

| Prova | Esito |
|---|---|
| V2 e V3 dai manifest di AWS | pronte in meno di 20 s; una copia dell'API per zona |
| Differenze dai manifest locali | solo regola di download dell'immagine e distribuzione per zona, verificato da un test |
| Manifest locali | identici a prima, per le sette varianti e per l'osservabilità |
| F1, F2 e F3 dal pod sul nodo | segnale al processo giusto, incertezza tra 2,3 e 4,5 ms |
| Database e broker su un volume con `lost+found`, come i dischi EBS | partono |
| Run intero F1 su V3 con `--piattaforma aws` e i permessi della macchina di JMeter | **valido**, sette criteri su sette; fermo dell'accettazione 0,858 s, nessun ordine perso |
| `analysis/risultati.py` su quel run | lo legge senza modifiche |
| Campagna ridotta lanciata dal pod di JMeter con `make prova-generale` | W1 su V2 (7290 ordini, nessuno fallito) e F1 su V3 (fermo dell'accettazione 0,693 s, nessun ordine perso): **2 run validi su 2**; il pod scarica il codice, cambia versione e misura da solo |
| Un secondo lancio a campagna in corso | rifiutato |
| Dati | il controllo blocca la distruzione finché i run non sono copiati; copia con somma giusta; restano se il pod si ricrea |
| Run F1 su V2 nel cluster locale, con il codice nuovo | **valido**, sette criteri su sette; fermo dell'accettazione 1,004 s; stessi file di prima, nessun avviso |

## Problemi e limiti

- **`kubectl get --watch` con un formato `jsonpath` che contiene `range`** stampa solo la prima volta e poi si chiude, con codice 0 (kubectl 1.37.1). Senza `range` funziona. Qui avrebbe lasciato vuoto `alb.csv` a ogni guasto.
- **Leggere lo stato ogni secondo non basta:** una copia riavviata esce dal Service per circa 1 s e tra due letture non si vede. Gli endpoint ora si ascoltano, l'ALB si legge ogni secondo.
- **Permessi:** la prima versione dava alla macchina di JMeter ogni permesso nel namespace dell'applicazione. Ristretta ai tipi che i run usano; `make togli` ora li elenca, perché con «all» si sarebbe fermato.
- **Che cosa questa prova non dice:** ALB, dischi EBS, registro delle immagini, permessi di AWS e immagini x86 si vedono solo sul cluster vero. Nel primo run lo stato dell'ALB era finto e JMeter girava sul Mac; nella campagna dal pod `alb.csv` manca, e `prova_generale.py` infatti risponde NO.
