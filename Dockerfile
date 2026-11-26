FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8080 \
    ASSET_FOLDER=/asset_folder \
    CONFIG_PATH=/config/config.yml

# Links the package to the repo on GHCR, so it inherits the README and
# visibility rather than appearing as an orphaned image.
LABEL org.opencontainers.image.source="https://github.com/SuFxGIT/assetory" \
      org.opencontainers.image.description="See which Plex posters are missing from a Kometa asset folder and fill them from ThePosterDB" \
      org.opencontainers.image.title="assetory"

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py ./
COPY src/ ./src/
COPY templates/ ./templates/
COPY static/ ./static/

EXPOSE 8080

HEALTHCHECK --interval=60s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4).status == 200 else 1)"

CMD ["python", "main.py"]
