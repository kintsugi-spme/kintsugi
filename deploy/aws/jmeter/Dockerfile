# La macchina che fa i run su AWS (#204): JMeter, kubectl e quello che serve agli script di harness/ e analysis/. Il codice
# non è qui dentro: avvio.sh scarica da GitHub il commit dell'immagine dell'app, così i due non possono essere diversi.
# Stessa base di app/Dockerfile. Java 21 e JMeter 5.6.3 come sul Mac della campagna locale.
FROM python:3.14-slim@sha256:af8a5aa14780025dbfbcfbc81bd8a91ebd87711dd5b0f48ed71090949dd7cb1d

RUN apt-get update \
    && apt-get install -y --no-install-recommends openjdk-21-jre-headless git make curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

ARG JMETER=5.6.3
ARG JMETER_SHA512=5978a1a35edb5a7d428e270564ff49d2b1b257a65e17a759d259a9283fc17093e522fe46f474a043864aea6910683486340706d745fcdf3db1505fd71e689083
RUN curl -fsSL -o /tmp/jmeter.tgz "https://archive.apache.org/dist/jmeter/binaries/apache-jmeter-${JMETER}.tgz" \
    && echo "${JMETER_SHA512}  /tmp/jmeter.tgz" | sha512sum -c - \
    && tar -xzf /tmp/jmeter.tgz -C /opt && rm /tmp/jmeter.tgz \
    && ln -s "/opt/apache-jmeter-${JMETER}/bin/jmeter" /usr/local/bin/jmeter

# La stessa versione di kubectl del Mac; la somma viene dallo stesso sito, per l'architettura giusta.
ARG KUBECTL=v1.37.1
ARG TARGETARCH
RUN curl -fsSL -o /usr/local/bin/kubectl "https://dl.k8s.io/release/${KUBECTL}/bin/linux/${TARGETARCH}/kubectl" \
    && echo "$(curl -fsSL "https://dl.k8s.io/release/${KUBECTL}/bin/linux/${TARGETARCH}/kubectl.sha256")  /usr/local/bin/kubectl" | sha256sum -c - \
    && chmod +x /usr/local/bin/kubectl

RUN pip install --no-cache-dir PyYAML==6.0.5 boto3==1.45.8

COPY avvio.sh /usr/local/bin/avvio.sh
ENV PYTHONUNBUFFERED=1
WORKDIR /lavoro
CMD ["bash", "/usr/local/bin/avvio.sh"]
