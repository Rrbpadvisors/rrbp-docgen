# RRBP DocGen web - container image.  RRBP Advisors | www.rrbp.in
FROM python:3.12-slim-bookworm
ARG GIT_SHA=dev

ENV GIT_SHA=$GIT_SHA PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    RRBP_DOCGEN_HOME=/data DOCGEN_PORT=8000 TZ=Asia/Kolkata HOME=/data

# LibreOffice Writer (run headless) for PDF output; Caladea/Carlito are metric-compatible
# with Cambria/Calibri, DejaVu covers the rupee sign
RUN apt-get update && apt-get install -y --no-install-recommends \
        libreoffice-writer fonts-crosextra-caladea fonts-crosextra-carlito \
        fonts-dejavu-core fonts-liberation2 tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements-web.txt .
RUN pip install --no-cache-dir -r requirements-web.txt

COPY docgen ./docgen
COPY web ./web
COPY assets ./assets
COPY tests ./tests

RUN useradd -m -u 1000 docgen && mkdir -p /data && chown -R docgen /data
USER docgen
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=10s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" || exit 1
CMD ["python", "-m", "web"]
