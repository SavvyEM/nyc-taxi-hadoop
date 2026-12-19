FROM python:3.11-bookworm

ARG HADOOP_VERSION=3.5.0
ENV HADOOP_HOME=/opt/hadoop \
    HADOOP_CONF_DIR=/opt/taxi/conf \
    PYSPARK_PYTHON=/usr/local/bin/python3 \
    SPARK_LOCAL_IP=127.0.0.1

RUN apt-get update \
    && apt-get install -y --no-install-recommends openjdk-17-jdk-headless procps \
    && ln -s "$(dirname "$(dirname "$(readlink -f "$(command -v java)")")")" /opt/java \
    && rm -rf /var/lib/apt/lists/*
ENV JAVA_HOME=/opt/java \
    PATH=/opt/hadoop/bin:/opt/hadoop/sbin:$PATH

RUN set -eu; \
    archive="hadoop-${HADOOP_VERSION}.tar.gz"; \
    case "$(dpkg --print-architecture)" in \
        amd64) ;; \
        arm64) archive="hadoop-${HADOOP_VERSION}-aarch64.tar.gz" ;; \
        *) echo "Supported architectures: amd64 and arm64" >&2; exit 1 ;; \
    esac; \
    base="https://downloads.apache.org/hadoop/common/hadoop-${HADOOP_VERSION}"; \
    curl -fsSL --retry 3 "$base/$archive" -o /tmp/hadoop.tgz; \
    curl -fsSL --retry 3 "$base/$archive.sha512" -o /tmp/hadoop.sha512; \
    checksum="$(grep -Eo '[[:xdigit:]]{128}' /tmp/hadoop.sha512 | head -n 1)"; \
    test -n "$checksum"; \
    printf '%s  %s\n' "$checksum" /tmp/hadoop.tgz | sha512sum --check; \
    mkdir -p /opt/hadoop; \
    tar -xzf /tmp/hadoop.tgz -C /opt/hadoop --strip-components=1; \
    rm /tmp/hadoop.tgz /tmp/hadoop.sha512

WORKDIR /opt/taxi
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
RUN cp -a /opt/hadoop/etc/hadoop /opt/taxi/conf
COPY conf ./conf
COPY pipeline.py verify.py run-hadoop.sh dashboard-local.html ./
RUN sed -i 's/\r$//' run-hadoop.sh
ENTRYPOINT ["bash", "/opt/taxi/run-hadoop.sh"]
