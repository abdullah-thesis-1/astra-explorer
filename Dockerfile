# ASTRA Explorer (deployed on Render, also runs on Hugging Face Spaces): one container = website + API (+ live mode with the ASTRA code in astra_core/)
# Stage 1: build the React website
FROM node:20-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: Python server
FROM python:3.11-slim
RUN useradd -m -u 1000 user
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY --chown=user backend/ backend/
COPY --chown=user astra_core/ astra_core/
COPY --chown=user data/astra.db data/astra.db
COPY --chown=user --from=web /web/dist frontend/dist
ENV ASTRA_DB=/app/data/astra.db \
    ASTRA_REPRO=/app/astra_core \
    LIVE_USAGE_FILE=/tmp/live_usage.json \
    LIVE_DAILY_LIMIT=30 \
    LIVE_DAILY_BUDGET_USD=0.50 \
    PYTHONUNBUFFERED=1
USER user
# Render (and most hosts) pass the port in $PORT; 7860 is the local/Hugging Face default
EXPOSE 7860
CMD ["sh", "-c", "uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
