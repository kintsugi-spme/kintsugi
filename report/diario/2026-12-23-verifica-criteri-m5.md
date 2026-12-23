# 2026-12-23 — La verifica dei criteri di M5

**Chi:** Gianmarco · **Fase:** F5 · **Durata:** 1 h · **Issue:** #179 · **PR:** #198

## Cosa abbiamo fatto

Come per M4 (#133), i tre criteri di M5 si verificano con gli strumenti che ci sono già. I due comandi sono stati lanciati il 23/12 poco dopo la mezzanotte, sul MacBook M5 da 16 GB, da `main` (commit `f7be20f`, la fusione della PR #196) sui dati della campagna in `data/campagna/`, che sono del commit `bb2017d`. Va bene: `stato_campagna.py` legge `campagna.json` e le cartelle dei run e non guarda il commit, e `risultati.py` legge solo le cartelle dei run.

## Risultato

| Criterio | Comando | Esito |
|---|---|---|
| 1. 220 run validi, col numero previsto per ogni configurazione (#169) | `python harness/campagna/stato_campagna.py` (come `make -C deploy/k8s stato-campagna`) | **soddisfatto** (uscita 0) |
| 2. Ogni run valido supera il controllo di coerenza delle categorie | `python analysis/risultati.py data/campagna --uscita <file temporaneo>` | **soddisfatto** (uscita 0) |
| 3. Decisione sulla fase AWS presa e scritta (#178) | PR #197, fusa il 23/12 (`8d3aeae`) | **soddisfatto**: D0028 accettata il 23/12 |

**Criterio 1.** «Validi: 220 su 220 attesi» (220 nel piano, 0 tagliati), in coda 0, dopo 17 blocchi. Nessuna configurazione sta sotto il suo numero: le 8 da 5 ripetizioni e le 18 da 10 sono tutte complete. Sei tentativi scartati, tutti perché la CPU del Mac a riposo era sopra il 20 %: cinque della matrice (quattro run, uno dei quali scartato due volte), tutti rifatti e poi validi, e uno del run di controllo del blocco 4. I run di controllo validi sono 16; i 15 confrontati col primo sono tutti entro la tolleranza (10 % sulle mediane), con lo scarto più grande all'1,7 %.

**Criterio 2.** «242 run, 236 validi»: i 236 sono i 220 della matrice più i 16 di controllo, e i 6 non validi sono i sei tentativi scartati. Nei 236 validi la colonna `problemi` è vuota e gli ordini persi sono 0. Il file scritto è identico, riga per riga, a `data/campagna/risultati.csv` rigenerato il 18/12 (#175): il codice di oggi dà gli stessi risultati di quello di allora. Il file è stato scritto fuori da `data/` con `--uscita`, per non toccare quello della campagna.

**Criterio 3.** La decisione è presa e scritta: D0028 («Quante sessioni fare su AWS») sceglie sessioni complete (2 o 3) dopo la prova di M3b, con riapertura dopo la prova se i costi misurati, le ore o i limiti dell'account lo chiedono. Francesco l'ha approvata il 23/12 e la D0028 è «Accettata» dal 23/12/2026; la PR #197 (#178) è fusa in `main`. I costi sono stime fatte prima della prova: li misura la prova di M3b (30/12).

## Le altre issue di M5

Sono chiuse tutte le altre issue della milestone, dalla #168 alla #177 e le due correzioni del broker (#183 e #186). La #178 si è chiusa con la fusione della PR #197; resta aperta solo questa, che si chiude con la fusione di questa PR. Nessuna è stata spostata. Il piano di taglio non si applica: nessun run è stato tagliato.

## Limiti

I due comandi guardano i file della campagna, non rifanno le misure: un run è valido per i controlli del banco fatti durante la campagna (coerenza delle categorie, CPU a riposo, sonde e risparmio energetico). I dati dei run stanno sul Mac di Gianmarco (`data/` è ignorata da git). L'archivio con la somma di controllo, `data/archivio-campagna-2026-12-18.tar.gz` (#172), ha altre due copie, nella chat privata tra Gianmarco e Francesco e sul computer di Francesco (voce del [20/12](2026-12-20-archivio-dei-dati.md)).
