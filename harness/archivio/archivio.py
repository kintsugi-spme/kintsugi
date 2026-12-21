"""Archivio dei dati fuori dal repository (issue #172): crea e ripristina la copia di sicurezza di una cartella di `data/`.

    make -C deploy/k8s archivia AMBIENTE=campagna                    # data/archivio-campagna-AAAA-MM-GG.tar.gz
    make -C deploy/k8s ripristina ARCHIVIO=archivio-campagna-2026-12-18.tar.gz
    python harness/archivio/archivio.py crea data/campagna [--uscita CARTELLA] [--parti MB]
    python harness/archivio/archivio.py ripristina data/archivio-campagna-2026-12-18.tar.gz [--dove CARTELLA]

**Crea.** Comprime la cartella in `archivio-<nome>-<data>.tar.gz` (di predefinito accanto alla cartella, cioè in
`data/`) e scrive accanto la somma di controllo SHA-256 in `<archivio>.sha256`, nel formato di `shasum`:
`<somma>  <nome del file>`. Dentro l'archivio i percorsi iniziano con `data/<nome>/`, così si ripristina dalla radice del
repository. Con `--parti MB` un archivio più grande di MB megabyte si divide in `<archivio>.parte001`, `.parte002`, ...;
la somma è sempre quella del file intero (le parti, messe una dopo l'altra, danno l'archivio). Non sovrascrive niente:
se l'archivio di oggi per quella cartella esiste già, si ferma.

**Ripristina.** Calcola la somma dell'archivio (o delle sue parti) e la confronta con il `.sha256` accanto: se non
coincide non estrae nulla. Poi estrae in una cartella temporanea e mette `data/<nome>/` nella radice del repository
(`--dove` per un'altra cartella, per esempio una vuota per provare). Non scrive mai sopra una cartella che ha già dei
file: la rinomini o scegli un'altra destinazione. Serve solo Python, senza `tar` né `shasum`: va bene anche su Windows.

Codici di uscita: 0 fatto; 1 la somma di controllo non coincide; 2 non si può fare (cartella o file che mancano, file
che esistono già, destinazione piena, archivio con percorsi inattesi). Non lanciarlo durante un run: legge i file mentre
si scrivono.
"""

import argparse
import hashlib
import io
import re
import shutil
import sys
import tarfile
import tempfile
from datetime import date
from pathlib import Path

RADICE = Path(__file__).resolve().parents[2]
MEGABYTE = 1024 * 1024
SOMMA = re.compile(r"[0-9a-fA-F]{64}")


class Errore(Exception):
    """Qualcosa che impedisce di andare avanti, con il codice di uscita da dare."""

    def __init__(self, codice: int, messaggio: str):
        super().__init__(messaggio)
        self.codice = codice


class Parti(io.RawIOBase):
    """Più file letti uno dopo l'altro, come se fossero uno solo."""

    def __init__(self, percorsi: list[Path]):
        super().__init__()
        self._percorsi = list(percorsi)
        self._prossimo = 0
        self._aperto = None

    def readable(self) -> bool:
        return True

    def readinto(self, b) -> int:
        while True:
            if self._aperto is None:
                if self._prossimo >= len(self._percorsi):
                    return 0
                self._aperto = open(self._percorsi[self._prossimo], "rb")
                self._prossimo += 1
            letti = self._aperto.readinto(b)
            if letti:
                return letti
            self._aperto.close()
            self._aperto = None

    def close(self) -> None:
        if self._aperto is not None:
            self._aperto.close()
            self._aperto = None
        super().close()


def lettore(percorsi: list[Path]) -> io.BufferedReader:
    return io.BufferedReader(Parti(percorsi), buffer_size=MEGABYTE)


def somma_di(percorsi: list[Path]) -> str:
    """La somma SHA-256 dei file messi uno dopo l'altro."""
    impronta = hashlib.sha256()
    with lettore(percorsi) as f:
        while blocco := f.read(MEGABYTE):
            impronta.update(blocco)
    return impronta.hexdigest()


def file_della_somma(archivio: Path) -> Path:
    return archivio.with_name(archivio.name + ".sha256")


def nome_parte(archivio: Path, numero: int) -> Path:
    return archivio.with_name(f"{archivio.name}.parte{numero:03d}")


def parti_presenti(archivio: Path) -> list[Path]:
    """Le parti `.parte001`, `.parte002`, ... di un archivio, in ordine; vuoto se non ce n'è nessuna."""
    return sorted(archivio.parent.glob(glob_escape(archivio.name) + ".parte*"))


def glob_escape(testo: str) -> str:
    return re.sub(r"([\[\]*?])", r"[\1]", testo)


def trova(archivio: Path) -> list[Path]:
    """Il file dell'archivio, o le sue parti. Si ferma se non c'è niente o se nelle parti c'è un buco."""
    if archivio.is_file():
        return [archivio]
    parti = parti_presenti(archivio)
    if not parti:
        raise Errore(2, f"{archivio} non c'è, e non ci sono nemmeno le sue parti ({nome_parte(archivio, 1).name}, ...)")
    attese = [nome_parte(archivio, i) for i in range(1, len(parti) + 1)]
    if parti != attese:
        raise Errore(2, f"le parti di {archivio.name} non sono tutte: ci sono {', '.join(p.name for p in parti)}, "
                        f"dovrebbero essere {attese[0].name} … {attese[-1].name} senza buchi")
    return parti


def somma_scritta(archivio: Path) -> str:
    """La somma scritta nel `.sha256` accanto all'archivio."""
    file = file_della_somma(archivio)
    if not file.is_file():
        raise Errore(2, f"manca {file}: senza la somma di controllo non si ripristina")
    righe = file.read_text(encoding="utf-8").split()
    if not righe or not SOMMA.fullmatch(righe[0]):
        raise Errore(2, f"{file} non ha una somma SHA-256 come prima parola (64 cifre esadecimali)")
    return righe[0].lower()


def crea(cartella: Path, uscita: Path | None = None, oggi: date | None = None, parti_mb: int | None = None) -> list[Path]:
    """Archivia `cartella` e scrive la somma di controllo. Ritorna i file scritti: archivio (o parti) e `.sha256`."""
    cartella = Path(cartella).resolve()
    if not cartella.is_dir():
        raise Errore(2, f"{cartella} non è una cartella")
    if parti_mb is not None and parti_mb < 1:
        raise Errore(2, "--parti vuole un numero di megabyte da 1 in su")
    uscita = Path(uscita).resolve() if uscita else cartella.parent
    if uscita == cartella or cartella in uscita.parents:
        raise Errore(2, f"la cartella di uscita {uscita} sta dentro la cartella da archiviare")
    archivio = uscita / f"archivio-{cartella.name}-{(oggi or date.today()).isoformat()}.tar.gz"
    esistenti = [p for p in (archivio, file_della_somma(archivio), *parti_presenti(archivio)) if p.exists()]
    if esistenti:
        raise Errore(2, f"esiste già {esistenti[0].name} in {uscita}: spostalo o cancellalo, non lo sovrascrivo")
    uscita.mkdir(parents=True, exist_ok=True)
    provvisorio = archivio.with_name(archivio.name + ".in-corso")
    scritti: list[Path] = []
    try:
        with tarfile.open(provvisorio, "w:gz") as t:
            t.add(cartella, arcname=f"data/{cartella.name}")
        somma = somma_di([provvisorio])
        if parti_mb and provvisorio.stat().st_size > parti_mb * MEGABYTE:
            with open(provvisorio, "rb") as f:
                numero = 0
                while blocco := f.read(parti_mb * MEGABYTE):
                    numero += 1
                    parte = nome_parte(archivio, numero)
                    parte.write_bytes(blocco)
                    scritti.append(parte)
        else:
            provvisorio.rename(archivio)
            scritti.append(archivio)
        file_somma = file_della_somma(archivio)
        file_somma.write_text(f"{somma}  {archivio.name}\n", encoding="utf-8")
        scritti.append(file_somma)
    except BaseException:
        for p in scritti:
            p.unlink(missing_ok=True)
        raise
    finally:
        provvisorio.unlink(missing_ok=True)
    return scritti


def inatteso(membro: tarfile.TarInfo) -> bool:
    """Un percorso che non sta sotto `data/<nome>/` o che esce dalla cartella, o un tipo che non sia file o cartella."""
    parti = Path(membro.name).parts
    return (membro.name.startswith("/") or ".." in parti or len(parti) < 2 or parti[0] != "data"
            or not (membro.isfile() or membro.isdir()))


def ripristina(archivio: Path, dove: Path | None = None) -> Path:
    """Controlla la somma ed estrae `data/<nome>/` sotto `dove` (predefinito: la radice del repository)."""
    archivio = Path(archivio)
    dove = Path(dove).resolve() if dove else RADICE
    parti = trova(archivio)
    attesa = somma_scritta(archivio)
    calcolata = somma_di(parti)
    if calcolata != attesa:
        raise Errore(1, f"la somma di controllo non coincide: nel .sha256 c'è {attesa}, il file dà {calcolata}. "
                        "Non estraggo niente: il file è arrivato danneggiato, va rimandato")
    dove.mkdir(parents=True, exist_ok=True)
    provvisoria = Path(tempfile.mkdtemp(prefix=".ripristino-", dir=dove))
    filtro = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
    nome = bersaglio = None
    try:
        with lettore(parti) as f, tarfile.open(fileobj=f, mode="r|gz") as t:
            for membro in t:
                if inatteso(membro):
                    raise Errore(2, f"nell'archivio c'è un elemento che non so ripristinare: {membro.name}")
                if nome is None:
                    nome = Path(membro.name).parts[1]
                    bersaglio = dove / "data" / nome
                    if bersaglio.exists() and (not bersaglio.is_dir() or any(bersaglio.iterdir())):
                        raise Errore(2, f"{bersaglio} esiste già e non è vuota: rinominala, o scegli un'altra "
                                        "destinazione con --dove")
                elif Path(membro.name).parts[1] != nome:
                    raise Errore(2, f"nell'archivio ci sono due cartelle diverse in data/ ({nome} e "
                                    f"{Path(membro.name).parts[1]}): non è un archivio fatto da questo comando")
                t.extract(membro, provvisoria, **filtro)
        if nome is None:
            raise Errore(2, "l'archivio è vuoto")
        (dove / "data").mkdir(exist_ok=True)
        if bersaglio.exists():
            bersaglio.rmdir()
        shutil.move(str(provvisoria / "data" / nome), str(bersaglio))
    finally:
        shutil.rmtree(provvisoria, ignore_errors=True)
    return bersaglio


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    comandi = parser.add_subparsers(dest="comando", required=True)
    c = comandi.add_parser("crea", help="archivia una cartella di data/ con la somma di controllo")
    c.add_argument("cartella", type=Path, help="la cartella da archiviare, per esempio data/campagna")
    c.add_argument("--uscita", type=Path, default=None, help="dove scrivere l'archivio (predefinito: accanto alla cartella)")
    c.add_argument("--parti", type=int, default=None, metavar="MB", help="divide l'archivio in parti da MB megabyte al massimo")
    r = comandi.add_parser("ripristina", help="controlla la somma ed estrae data/<nome>/")
    r.add_argument("archivio", type=Path, help="il file .tar.gz (o il nome senza .parte001), con il .sha256 accanto")
    r.add_argument("--dove", type=Path, default=None, help="la cartella in cui si crea data/<nome>/ (predefinito: la radice del repository)")
    a = parser.parse_args(argv)
    try:
        if a.comando == "crea":
            scritti = crea(a.cartella, a.uscita, parti_mb=a.parti)
            for p in scritti:
                print(f"{p}  ({p.stat().st_size / MEGABYTE:.1f} MB)")
            print(f"SHA-256 dell'archivio: {scritti[-1].read_text(encoding='utf-8').split()[0]}")
        else:
            bersaglio = ripristina(a.archivio, a.dove)
            file = sum(1 for p in bersaglio.rglob("*") if p.is_file())
            print(f"somma di controllo coincide; ripristinata in {bersaglio} ({file} file)")
    except Errore as e:
        print(f"errore: {e}", file=sys.stderr)
        sys.exit(e.codice)


if __name__ == "__main__":
    main()
