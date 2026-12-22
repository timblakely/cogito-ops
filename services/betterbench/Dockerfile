FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604

RUN pip install --no-cache-dir "https://github.com/GGZ14/BetterBench/archive/a8269df081461ad1eb520660bbeaf259850614ca.tar.gz" \
    && betterbench --help >/dev/null \
    && python3 -c "from betterbench.session import _Handler"

RUN groupadd -g 1000 betterbench && useradd -u 1000 -g 1000 -d /data -s /usr/sbin/nologin betterbench \
    && mkdir -p /app /data && chown -R 1000:1000 /app /data

WORKDIR /app
COPY serve.py /app/serve.py
ENV HOME=/data BETTERBENCH_HOME=/data BETTERBENCH_NO_UPDATE_CHECK=1 PYTHONUNBUFFERED=1
USER 1000
EXPOSE 8080
ENTRYPOINT ["python3", "/app/serve.py"]
