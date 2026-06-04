# ── Build stage ───────────────────────────────────────────────────────────
FROM python:3.13-slim AS builder

WORKDIR /build

# Install dependencies into an isolated prefix
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt


# ── Runtime stage ─────────────────────────────────────────────────────────
FROM python:3.13-slim

# Non-root user
RUN groupadd --gid 1001 appgroup && \
    useradd --uid 1001 --gid appgroup --no-create-home appuser

WORKDIR /app

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy only the files the app needs at runtime
COPY app.py rag_pipeline.py worker.py ingest.py chunking.py ./
COPY templates/ templates/
COPY static/ static/

# Writable directories (mounted as volumes in compose)
RUN mkdir -p static/pdf_images inbox backup && \
    chown -R appuser:appgroup static/pdf_images inbox backup

USER appuser

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FLASK_APP=app.py

EXPOSE 5000

CMD ["python", "-m", "flask", "run", "--host=0.0.0.0", "--port=5000"]
