# Zentraler Betrieb an der Hochschule. Läuft ohne Root-Rechte, Dateisystem schreibgeschützt außer /data.
FROM python:3.12-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --no-deps .

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 kib && mkdir /data && chown kib /data
COPY --from=build /usr/local /usr/local
COPY config /app/config
WORKDIR /app
USER kib
ENV KIB_DATA_DIR=/data KIB_SOURCES_FILE=/app/config/sources.yaml PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=3)" || exit 1
CMD ["kibriefing", "run", "--host", "0.0.0.0", "--port", "8000"]
