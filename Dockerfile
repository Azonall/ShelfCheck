FROM python:3.13-slim

WORKDIR /app
ENV BIND=0.0.0.0 PORT=8092 DATA_DIR=/data TZ=Europe/London \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt ./
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt \
    && install -d -o 99 -g 100 -m 0775 /data

COPY VERSION household.py amazon_uk.py providers.py app.py sources.py store.py ./
COPY legacy/ ./legacy/
COPY web/ ./web/
COPY unraid/my-ShelfCheck.xml ./unraid/

ARG REVISION=local
LABEL org.opencontainers.image.title="ShelfCheck" \
      org.opencontainers.image.description="English print and anime library for a trusted LAN" \
      org.opencontainers.image.source="https://github.com/Azonall/ShelfCheck" \
      org.opencontainers.image.revision="${REVISION}"

USER 99:100
EXPOSE 8092
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8092/health', timeout=4).close()"]
CMD ["python", "app.py"]
