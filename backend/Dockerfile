FROM python:3.11-slim AS build
COPY requirements.lock .
RUN python -m venv /venv && /venv/bin/pip install --no-cache-dir --require-hashes -r requirements.lock

FROM python:3.11-slim AS app
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 app \
 && mkdir /models && chown app /models
COPY --from=build /venv /venv
WORKDIR /srv
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HF_HOME=/models
USER app
# Puts the reranker into /models now, so a new server does not have to download it first.
RUN python -c "from app.retrieval.reranker import get_reranker; get_reranker()"
EXPOSE 8000
# The caller's address comes from X-Forwarded-For. That is safe only because nothing but the web server can
# reach this port: do not publish it.
# MIGRATE_ON_START is for hosts that cannot run `alembic upgrade head` as a step of its own.
CMD ["sh", "-c", "if [ \"$MIGRATE_ON_START\" = true ]; then alembic upgrade head || exit 1; fi; exec uvicorn --factory app.main:create_app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips '*' --no-server-header"]

# For hosts without a model server, with EMBEDDING_PROVIDER=onnx: adds the embedding model (600 MB).
# It comes last because Vercel builds the last stage; compose.yaml stops at "app".
FROM app AS hosted
RUN EMBEDDING_PROVIDER=onnx python -c "from app.retrieval.embedder import get_embedder; get_embedder()"
