# Engine image: FastAPI + RQ worker + veraPDF, running as a non-root user.
# Resource limits (memory, CPU, PIDs, read-only root) are set at run time; see docker-compose.yml.

FROM maven:3.9-eclipse-temurin-17 AS verapdf
WORKDIR /build
RUN printf '%s' '<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion><groupId>local</groupId><artifactId>verapdf-cli</artifactId><version>1</version><dependencies><dependency><groupId>org.verapdf.apps</groupId><artifactId>cli</artifactId><version>1.30.4</version></dependency></dependencies></project>' > pom.xml \
 && mvn -q dependency:copy-dependencies -DoutputDirectory=/opt/verapdf/lib

FROM python:3.12-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    A11Y_VERAPDF_CMD="java -Xmx768m -cp /opt/verapdf/lib/* org.verapdf.apps.GreenfieldCliWrapper" \
    A11Y_DATA_DIR=/data
# fonts-*: free fonts with the same letter widths as Arial/Helvetica, Times, Courier, Calibri
# and Cambria, embedded in files that do not carry their fonts (docs/decisions/0011).
# libreoffice-writer-nogui: turns fixed Word files into tagged PDFs (docs/decisions/0022-word-files.md), headless,
# with no GUI libraries.
RUN apt-get update && apt-get install -y --no-install-recommends default-jre-headless \
    fonts-liberation fonts-crosextra-carlito fonts-crosextra-caladea fonts-urw-base35 \
    libreoffice-writer-nogui \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 engine && mkdir -p /data && chown engine /data
COPY --from=verapdf /opt/verapdf /opt/verapdf
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
# Postgres driver included: the single-server stack and Supabase both use Postgres
RUN uv sync --frozen --no-dev --extra postgres
# Docling's table models (layout and TableFormer, about 500 MB) are fetched once here, so the
# worker never downloads at run time and can run with no internet access.
RUN HF_HUB_DISABLE_XET=1 /app/.venv/bin/a11y-engine fetch-table-models /app/models \
 && /app/.venv/bin/a11y-engine fetch-ocr-models /app/ocr-models \
 && chown -R engine /app
# OCR models (Tesseract's English, Spanish and orientation data, PaddleOCR's detection and
# Latin recognition, about 50 MB) come from fetch-ocr-models above, checked by checksum.
ENV A11Y_TABLE_MODELS_DIR=/app/models A11Y_OCR_MODELS_DIR=/app/ocr-models HF_HUB_OFFLINE=1 \
    HF_HOME=/tmp/hf XDG_CACHE_HOME=/tmp/cache OMP_NUM_THREADS=3 MKL_NUM_THREADS=3 OMP_THREAD_LIMIT=3
USER engine
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "a11y_engine.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
