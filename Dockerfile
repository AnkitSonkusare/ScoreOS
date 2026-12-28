# Multi-stage ScoreOS image serving both FastAPI API and built React SPA from port 8000
FROM node:24-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SCOREOS_SERVE_FRONTEND=true \
    SCOREOS_DATA_DIR=/app/data \
    SCOREOS_USE_KEYRING=false \
    HF_HUB_DISABLE_SYMLINKS_WARNING=1

WORKDIR /app

# System libraries needed by OpenCV / PDFium runtime
RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir --prefer-binary -r backend/requirements.txt

COPY backend/ ./backend/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

RUN groupadd --system scoreos && useradd --system --gid scoreos --create-home scoreos \
    && mkdir -p /app/data && chown -R scoreos:scoreos /app
USER scoreos
VOLUME ["/app/data"]
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000"]
