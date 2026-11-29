# MAINSU for Google Cloud Run: one container serves the web page and the API at the same address.
# Build from the MAINSU-main folder:  gcloud run deploy mainsu --source .   (see DEPLOY.md)

# --- Web page ---
FROM node:22-slim AS web
WORKDIR /web
RUN corepack enable
COPY MAINSU_web/package.json MAINSU_web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY MAINSU_web/ ./
RUN pnpm build

# --- API ---
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/models/huggingface \
    MAINSU_WEB_DATA=/tmp/mainsu \
    MAINSU_STATIC_DIR=/app/static \
    LLM_PROVIDER=gemini \
    GEMINI_TRANSPORT=rest
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app/github-share

# CPU-only PyTorch keeps the image several GB smaller than the default CUDA build.
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu
COPY github-share/integration_review/integrated/requirements-ai.txt /tmp/requirements-ai.txt
COPY github-share/integration_review/integrated/requirements-web.txt /tmp/requirements-web.txt
COPY github-share/docling_pdf/requirements.txt /tmp/requirements-docling.txt
RUN pip install -r /tmp/requirements-ai.txt -r /tmp/requirements-web.txt -r /tmp/requirements-docling.txt

COPY github-share/ ./
RUN python deploy/warm_models.py
COPY --from=web /web/dist /app/static

WORKDIR /app/github-share/integration_review/integrated
# Cloud Run terminates HTTPS in front of the container; trust its forwarded headers so the
# login cookie is marked Secure.
CMD exec uvicorn api_server:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'
