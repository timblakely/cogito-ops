FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin inbox \
    && mkdir -p /var/lib/inbox && chown 1000:1000 /var/lib/inbox

WORKDIR /app
COPY inbox/ /app/inbox/

USER 1000
EXPOSE 8443
ENTRYPOINT ["python3", "-m", "inbox.main"]
