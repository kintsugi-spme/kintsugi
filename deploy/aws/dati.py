"""I dati dei run, dalla macchina di JMeter al computer (#204). Li lancia deploy/aws/Makefile:

    make copia AMBIENTE=aws      copia data/aws/ sul computer e controlla la somma (SHA-256); si può ripetere
    make riporta AMBIENTE=aws    rimette campagna.json su un cluster nuovo: la seconda sessione riprende la coda della prima
    make spegni                  prima di distruggere controlla che ogni run sia già sul computer (`controlla`)

I run già sul computer non si toccano: si aggiungono quelli nuovi, si aggiorna campagna.json e si rifà risultati.csv su tutti.
L'archivio e la somma sono quelli di harness/archivio/archivio.py. Serve PyYAML.
"""

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RADICE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RADICE / "harness" / "archivio"))

import archivio  # noqa: E402

LONTANO = "/lavoro/kintsugi"
TENTATIVI = 3  # una copia lunga con kubectl può interrompersi: la somma se ne accorge e si rifà


class ErroreDati(RuntimeError):
    """I dati non sono arrivati, o non si può controllare che ci siano."""


def macchina(comando: str, **opzioni) -> subprocess.CompletedProcess:
    """Un comando di shell sulla macchina di JMeter. KUBECTL lo passa il Makefile."""
    kubectl = shlex.split(os.environ.get("KUBECTL", "kubectl --context kintsugi-aws"))
    return subprocess.run([*kubectl, "-n", "strumenti", "exec", *(["-i"] if "stdin" in opzioni else []), "deployment/jmeter",
                           "--", "bash", "-c", comando], check=True, **opzioni)


def elenco(testo: str) -> dict[str, int]:
    """Da «ambiente/run-id numero-di-file» per riga: {ambiente/run-id: numero di file}."""
    return {campi[0]: int(campi[1]) for campi in (r.split() for r in testo.splitlines()) if len(campi) == 2}


COMANDO_ELENCO = (f"cd {LONTANO}/data 2>/dev/null || exit 0; for m in */*/meta.json; do [ -f \"$m\" ] || continue; "
                  "d=${m%/meta.json}; echo \"$d $(find \"$d\" -type f | wc -l)\"; done")


def mancanti(lontani: dict[str, int], dati: Path) -> list[str]:
    """I run della macchina di JMeter che sul computer non ci sono, o hanno meno file."""
    return [f"{run} ({n} file)" for run, n in sorted(lontani.items())
            if sum(1 for f in (dati / run).rglob("*") if f.is_file()) < n]


def unisci(arrivati: Path, qui: Path) -> list[str]:
    """Aggiunge a `qui` le cartelle dei run arrivati e aggiorna campagna.json. Ritorna i run aggiunti. Un run che c'è già
    con meno file (la copia era partita a run in corso) si sostituisce."""
    qui.mkdir(parents=True, exist_ok=True)
    aggiunti = []
    for cartella in sorted(c for c in arrivati.iterdir() if c.is_dir()):
        destinazione = qui / cartella.name
        if destinazione.exists():
            if not mancanti({cartella.name: sum(1 for f in cartella.rglob("*") if f.is_file())}, qui):
                continue
            shutil.rmtree(destinazione)
        shutil.move(str(cartella), destinazione)
        aggiunti.append(cartella.name)
    if (arrivati / "campagna.json").is_file():
        shutil.copy2(arrivati / "campagna.json", qui / "campagna.json")
    return aggiunti


def copia(ambiente: str) -> None:
    prepara = (f"cd {LONTANO} && rm -f data/archivio-{ambiente}-*.tar.gz* && "
               f"python harness/archivio/archivio.py crea data/{ambiente} >&2 && basename data/archivio-{ambiente}-*.tar.gz")
    nome = macchina(prepara, stdout=subprocess.PIPE, text=True).stdout.strip()
    with tempfile.TemporaryDirectory(dir=RADICE / "data") as t:
        temporanea = Path(t)
        for tentativo in range(1, TENTATIVI + 1):
            for file in (nome, f"{nome}.sha256"):
                with open(temporanea / file, "wb") as f:
                    macchina(f"cat {LONTANO}/data/{file}", stdout=f)
            try:
                arrivati = archivio.ripristina(temporanea / nome, temporanea)
                break
            except archivio.Errore as errore:
                if tentativo == TENTATIVI:
                    raise ErroreDati(f"copia non riuscita dopo {TENTATIVI} tentativi: {errore}") from errore
                print(f"copia da rifare: {errore}", file=sys.stderr)
        aggiunti = unisci(arrivati, RADICE / "data" / ambiente)
    print(f"data/{ambiente}: {len(aggiunti)} run nuovi, somma di controllo giusta")
    subprocess.run([sys.executable, str(RADICE / "analysis" / "risultati.py"), str(RADICE / "data" / ambiente)])


def riporta(ambiente: str) -> None:
    file = RADICE / "data" / ambiente / "campagna.json"
    if not file.is_file():
        raise ErroreDati(f"{file} non c'è: per la prima sessione non serve")
    destinazione = f"{LONTANO}/data/{ambiente}/campagna.json"
    macchina(f"if [ -e {destinazione} ]; then echo 'errore: sulla macchina di JMeter campagna.json esiste già' >&2; exit 1; fi")
    with open(file, "rb") as f:
        macchina(f"mkdir -p {LONTANO}/data/{ambiente} && cat > {destinazione}", stdin=f)
    print(f"campagna.json di data/{ambiente} riportato: {len(json.loads(file.read_text(encoding='utf-8'))['coda'])} run in coda")


def controlla() -> None:
    lontani = elenco(macchina(COMANDO_ELENCO, stdout=subprocess.PIPE, text=True).stdout)
    persi = mancanti(lontani, RADICE / "data")
    if persi:
        raise ErroreDati(f"{len(persi)} run non sono ancora sul computer e andrebbero persi: {', '.join(persi[:5])}"
                         f"{'…' if len(persi) > 5 else ''}. Prima: make copia AMBIENTE=<nome>")
    print(f"i {len(lontani)} run della macchina di JMeter sono tutti sul computer")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("azione", choices=["copia", "riporta", "controlla"])
    parser.add_argument("ambiente", nargs="?", help="cartella di data/: aws o aws-prova")
    a = parser.parse_args()
    if a.azione != "controlla" and not a.ambiente:
        parser.error("serve l'ambiente: aws o aws-prova")
    (RADICE / "data").mkdir(exist_ok=True)
    try:
        {"copia": lambda: copia(a.ambiente), "riporta": lambda: riporta(a.ambiente), "controlla": controlla}[a.azione]()
    except (ErroreDati, archivio.Errore) as errore:
        sys.exit(f"errore: {errore}")
    except subprocess.CalledProcessError as errore:
        sys.exit(f"errore: la macchina di JMeter ha risposto con codice {errore.returncode}")


if __name__ == "__main__":
    main()
