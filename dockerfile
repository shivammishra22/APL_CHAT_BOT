# syntax=docker/dockerfile:1
# =====================================================================
#  APL-AI-Platform  —  multi-stage image
#    stage 1: build the React UI (Node)
#    stage 2: Python runtime + Tesseract OCR, serves API + UI on :8000
# =====================================================================

############################ Stage 1: frontend ############################
FROM node:20-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build


############################ Stage 2: runtime #############################
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/app/data \
    STORAGE_DIR=/app/storage

# OCR engine (+ Hindi language pack for bilingual scans; drop it to save ~10 MB)
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# dependencies first -> cached layer, rebuilt only when requirements change
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app/ ./app/
COPY scripts/ ./scripts/
COPY --from=frontend /build/dist ./frontend/dist

# run as non-root
RUN useradd --create-home --uid 1000 appuser \
 && mkdir -p /app/data /app/storage \
 && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

# 1 worker on purpose: background-job status lives in process memory and Ollama is the
# real bottleneck. Sync endpoints still run concurrently in uvicorn's thread pool.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-keep-alive", "75"]