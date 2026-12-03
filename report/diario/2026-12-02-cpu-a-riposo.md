# 2026-12-02 — run.py: la CPU del Mac a riposo prima del reset

**Chi:** Francesco · **Fase:** F4 · **Durata:** 1 h · **Issue:** #154 · **PR:** #155

## Cosa e perché

Nei 4 run di prova su V2 dell'01/12 tre sono stati scartati dal criterio `cpu` di `validita.py` (99,9-100 %) con i pod sotto 0,2 core: la CPU la occupavano altre applicazioni (voce `2026-12-01-validita-run.md`). Il criterio si guarda a fine run, quindi ogni scarto così costa reset, carico ed esportazione.

Il controllo non prevede l'esito del run (osservazione di Gianmarco nella revisione): dei run dell'01/12, `20261201-214829-V2-nessuno-W1-r2` non è mai sceso sotto il 27 % e ha passato il criterio `cpu` (massimo 42 %), mentre gli altri tre sono stati scartati per picchi arrivati a run già avviato, che 10 s prima del reset non vedono. Verifica invece che il Mac sia nelle condizioni di misura, con le altre applicazioni chiuse: è una scelta prudente, che può fermare anche un run che sarebbe stato valido, ma rilanciarlo dopo aver chiuso le applicazioni costa poco.

Ora `run.py`, prima del reset, misura la CPU del Mac a riposo con lo stesso campionatore di `host.csv` (`riposo.csv`). Se la media raggiunge la soglia il run non parte: `stato: CPU alta a riposo`, codice di uscita 4, e il messaggio dice il valore e di chiudere le altre applicazioni. Il criterio `cpu` di fine run non cambia, perché la CPU può salire anche durante il run.

## Risultato

- **Soglia: 20 %, in media su 10 s** (`run.cpu_riposo_massima_percentuale`, `run.cpu_riposo_misura_s`). È una scelta fatta sulle misure di Gianmarco del 03/12 (nella revisione), con `cpu_a_riposo` di questa PR sul MacBook, cluster kind acceso e senza carico, sei misure da 10 s per versione:

  | Versione accesa | CPU del Mac a riposo (media su 10 s) |
  |---|---|
  | V2 | 9-12 % |
  | V4s | 9-11 % |
  | V5 | 9-13 % |

  Con Docker spento circa 7 %: il cluster a riposo aggiunge 3-4 punti. Il Mac era a batteria con il risparmio energetico acceso e qualche applicazione aperta, quindi i valori sono semmai un po' alti. Occupando dei core con processi `yes`: con un core la media arriva al 19,9 % e il run parte, con due al 29,5 % e il run si ferma con il messaggio giusto. Il 20 % lascia quindi circa 8 punti sopra il Mac pulito e scatta con un'applicazione che occupa due core. Nella prima versione l'avevo ricavato come 70 % (soglia del run) meno il 47 % (picco della scalata di V4s): il conto non regge, perché il 47 % è la CPU totale del Mac e contiene già quella a riposo.
- **Durata: 10 s**, la stessa finestra della soglia del run (`capacita.cpu_finestra_s`): circa 8 valori, uno ogni 1,3 s. Con meno di 3 valori (`top` che non risponde) non si sa, e il run non parte, come «non verificabile» in `validita.py`.
- **Alla soglia non parte**, come il criterio `cpu` («un run che la raggiunge»).
- **`--senza-controllo-cpu`** salta il controllo, solo per le prove; `meta.json` lo dice (`cpu_a_riposo: {"saltato": true}`) e il run viene comunque giudicato a fine run.
- Test con un campionatore finto in `harness/run/test_run.py`: CPU alta (38 % in media) → codice 4, nessun reset; CPU bassa (12 %) → il run va avanti come prima; alla soglia → non parte; 2 valori soli → non parte; controllo saltato → parte e `meta.json` lo dice; lettura di `riposo.csv`. Più i test di prima, con il controllo in testa all'ordine delle chiamate.

## Problemi e limiti

- **Scritto sul PC Windows** con i test e il campionatore finto; la prova sul MacBook l'ha fatta Gianmarco il 03/12 (tabella sopra). Nel blocco di prova della #156 (03/12, `--ambiente prova`) il controllo ha lasciato partire un run completo, con la CPU a riposo al 18,7 % mentre la compilazione dei PDF occupava un core (lo stesso caso di un processo `yes`): il run di controllo W1 su V2 è arrivato in fondo in 5 minuti e mezzo, con la CPU al massimo al 17 % durante il carico, e non è valido solo per il risparmio energetico acceso.
- **Il controllo non vede i picchi a run avviato**: 10 s prima del reset non dicono come andrà il run, e il criterio `cpu` di fine run resta. Se il controllo fermasse spesso run che sarebbero stati validi, o il Mac pulito salisse verso la soglia, si cambia `run.cpu_riposo_massima_percentuale` con quei numeri.
- Su Windows 4 test di `harness/run` falliscono anche su `main` (`os.killpg` e `signal.SIGKILL` non ci sono): non c'entrano con questa modifica, in CI (Linux) passano.
