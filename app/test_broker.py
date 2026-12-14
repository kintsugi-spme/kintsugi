"""Prove contro un RabbitMQ vero. Nella CI girano con quello del job «Test dell'app»; in locale si saltano se non c'è.

    docker run -d --rm --name kintsugi-rabbit -p 5672:5672 \
        -e RABBITMQ_DEFAULT_USER=prova -e RABBITMQ_DEFAULT_PASS=prova rabbitmq:4-alpine
    TEST_BROKER_URL=amqp://prova:prova@127.0.0.1:5672/ pytest test_broker.py

L'utente `guest` di RabbitMQ può collegarsi solo da localhost: da fuori del container, con la
porta pubblicata, serve un utente creato apposta.
"""

import asyncio
import os
import uuid

import aio_pika
import pytest
import yarl

from broker import Broker, dichiara_code

URL = os.environ.get("TEST_BROKER_URL")
pytestmark = pytest.mark.skipif(not URL, reason="serve un RabbitMQ: imposta TEST_BROKER_URL")


def test_il_messaggio_arriva_in_una_coda_durevole_ed_e_persistente():
    nome = f"prova-{uuid.uuid4()}"

    async def prova():
        broker = Broker(URL, nome_coda=nome)
        connessione = await aio_pika.connect(URL)
        try:
            await broker.pubblica(b'{"id": "x"}')
            canale = await connessione.channel()
            coda = await dichiara_code(canale, nome)  # stessi argomenti dell'API: RabbitMQ non rifiuta
            messaggio = await coda.get(timeout=2)
            assert messaggio.body == b'{"id": "x"}'
            assert messaggio.delivery_mode == aio_pika.DeliveryMode.PERSISTENT
            await messaggio.ack()
        finally:
            canale = await connessione.channel()
            await canale.queue_delete(nome)
            await canale.queue_delete(f"{nome}.falliti")
            await connessione.close()
            await broker.chiudi()

    asyncio.run(prova())


def test_con_il_broker_spento_la_pubblicazione_fallisce():
    async def prova():
        broker = Broker("amqp://prova:prova@127.0.0.1:1/")
        with pytest.raises(Exception):
            await asyncio.wait_for(broker.pubblica(b"{}"), timeout=3)

    asyncio.run(prova())


def test_un_collegamento_interrotto_dalla_scadenza_si_chiude():
    """Un broker che accetta e non risponde, come mentre si riavvia: la scadenza dell'API interrompe il collegamento,
    che deve chiudersi invece di restare a riprovare in sottofondo (#186)."""
    arrivati, aperti = [], set()

    async def muto(lettore, scrittore):
        arrivati.append(scrittore)
        aperti.add(scrittore)
        while await lettore.read(1024):  # b"" quando l'API chiude
            pass
        aperti.discard(scrittore)
        scrittore.close()

    async def prova():
        server = await asyncio.start_server(muto, "127.0.0.1", 0)
        broker = Broker(f"amqp://prova:prova@127.0.0.1:{server.sockets[0].getsockname()[1]}/")
        for _ in range(3):
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(broker.pubblica(b"{}"), timeout=0.2)
        for _ in range(100):
            if not aperti:
                break
            await asyncio.sleep(0.02)
        server.close()

    # Non asyncio.run: un collegamento che riprova non si lascia annullare e il test non finirebbe mai.
    ciclo = asyncio.new_event_loop()
    try:
        ciclo.run_until_complete(prova())
    finally:
        ciclo.close()
    assert len(arrivati) == 3
    assert not aperti


def test_dopo_che_il_collegamento_cade_l_api_ne_apre_uno_solo_e_riprende():
    """Tra l'API e il broker c'è un passante che a un certo punto taglia il collegamento, come un broker che muore."""
    nome = f"prova-{uuid.uuid4()}"
    vero = yarl.URL(URL)
    aperti = set()

    async def copia(da, a):
        while dati := await da.read(65536):
            a.write(dati)
        a.close()

    async def passante(lettore, scrittore):
        dal_broker, al_broker = await asyncio.open_connection(vero.host, vero.port or 5672)
        aperti.add(scrittore)
        await asyncio.gather(copia(lettore, al_broker), copia(dal_broker, scrittore), return_exceptions=True)
        aperti.discard(scrittore)

    async def prova():
        server = await asyncio.start_server(passante, "127.0.0.1", 0)
        porta = server.sockets[0].getsockname()[1]
        broker = Broker(str(vero.with_host("127.0.0.1").with_port(porta)), nome_coda=nome)
        try:
            await broker.pubblica(b'{"id": "prima"}')
            for scrittore in list(aperti):
                scrittore.transport.abort()
            for _ in range(100):  # la prima pubblicazione dopo il taglio può ancora fallire
                try:
                    await asyncio.wait_for(broker.pubblica(b'{"id": "dopo"}'), timeout=1)
                    break
                except Exception:
                    await asyncio.sleep(0.05)
            else:
                pytest.fail("l'API non ha ripreso a pubblicare")
            await asyncio.sleep(6)  # più dei 5 s dopo cui un collegamento «robusto» riprova da solo
            assert len(aperti) == 1
        finally:
            await broker.chiudi()
            server.close()
            pulizia = await aio_pika.connect(URL)
            canale = await pulizia.channel()
            await canale.queue_delete(nome)
            await canale.queue_delete(f"{nome}.falliti")
            await pulizia.close()

    ciclo = asyncio.new_event_loop()
    try:
        ciclo.run_until_complete(prova())
    finally:
        ciclo.close()
