# 2026-12-22 — Costi e ore della fase AWS, prima della decisione

**Chi:** Gianmarco · **Fase:** F6 · **Durata:** 3 h · **Issue:** #178 · **PR:** #197

<!-- Una voce solo se c'è almeno una di queste: una misura o una verifica con dei numeri, un limite di uno
strumento (va anche nella tabella di README.md), un problema che ha fatto perdere tempo, una scelta non ovvia
che non merita una scheda di decisione, un run scartato o un'anomalia nei dati, lo scarto di una misura da una
previsione. Il resto sta nella PR e nella sua riga di registro.md. -->

## Cosa e perché

La #178 (decisione sulla fase AWS: sessioni complete, una sola o solo la prova) chiede costi, budget, ore e cosa cambia per RQ6. La prova di M3b passa dopo M5, quindi nessun costo è misurato: questa voce scrive da dove vengono le cifre di D0028 e quali non sono verificate, perché la decisione dice «circa» e il report deve poter dire quanto.

Scelta: **sessioni complete** (2 o 3), con riapertura dopo la prova. Il 22/12 Gianmarco ha scelto questa opzione guardando i costi.

## Risultato

Cifre usate in D0028, tutte stimate:

- **Un'ora di cluster acceso:** circa 0,6 USD con 4 macchine `m5.large` (3 nodi e JMeter, 4 × 0,107 USD) più il controllo di EKS (0,10 USD), il NAT gateway (circa 0,045 USD) e l'ALB (circa 0,03 USD con le unità di carico); circa 1,0 USD con `m5.xlarge` (4 × 0,214 USD).
- **Ipotesi di 4 ore a sessione** (creazione e distruzione comprese) e 2 ore per la prova: prova 1,2–2,1 USD, una sessione 2,4–4,1 USD, tutta la fase con 3 sessioni 8,4–14,4 USD. Il capitolo «Deployment» stima 15–20 USD per tutta la fase: la nostra stima ci sta dentro, con margine per traffico dati, dischi e unità di carico non contati.
- **Cluster dimenticato acceso:** circa 15–25 USD al giorno (0,6–1,0 USD × 24 ore).
- **Ore:** la fase F6 vale circa 40 h; la prova 13 h (le cinque issue #108–#112 valgono 2 + 3 + 2 + 4 + 2); per differenza le sessioni circa 27 h. Con F7 (circa 26 h) e F8 (circa 27 h) restano circa 93 h tra il 24/12 e il 13/01: circa 15,5 h a settimana a testa contro le 12,7 del piano (306 h in due su 12 settimane). Con una sola sessione, circa 80 h (stima: circa 13 h in meno); con la sola prova circa 66 h.
- **Kubernetes 1.37 su EKS:** disponibile dal 1–2 ottobre 2026 (annuncio di AWS del 02/10/2026), in supporto standard fino al 1 dicembre 2027. La D0009 regge e la tariffa del controllo è quella normale, 0,10 USD l'ora, non quella del supporto esteso (0,60 USD).
- **Crediti dell'account nuovo:** 100 USD all'apertura e fino a 100 USD in più con delle attività, secondo la documentazione di AWS.

## Problemi e limiti

- **Prezzi delle macchine da una fonte di terzi.** Il prezzo di `m5.large` in Irlanda (0,107 USD l'ora) viene da DoiT; un'altra fonte dava 0,092 USD. Ho usato il più alto. Non l'ho letto dalla pagina di AWS.
- **NAT gateway e ALB:** non ho trovato i prezzi dell'Irlanda; ho usato quelli della Virginia (0,045 e 0,0225 USD l'ora). Quelli dell'Irlanda sono di solito un po' più alti.
- **Non contati:** traffico dati, unità di carico dell'ALB oltre la quota fissa, dischi EBS, indirizzi IP. Sono piccoli ma non misurati.
- **Durata delle sessioni, tipo di macchina e numero di macchine** sono ipotesi: il tipo si fissa nella prova (D0009) e la durata nel piano delle sessioni.
- **Crediti ed EKS:** non è confermato che i crediti coprano la tariffa di EKS né che il piano gratuito includa EKS; AWS dice che i piani gratuiti non hanno accesso a certi servizi. Si verifica alla creazione dell'account (#108).
- **Le 27 h delle sessioni** non sono scritte in nessun documento: sono 40 meno 13 (differenza calcolata).
- **La disponibilità nelle feste.** Gianmarco ha detto il 22/12 di essere disponibile in tutto il periodo, dal 24/12 al 06/01; Francesco l'ha dichiarata il 23/12, nella revisione: in tutto il periodo, dal 24/12 al 06/01.
