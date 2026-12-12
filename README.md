# Hybrid RAG Chatbot

A general chatbot that also knows your documents. Ask it anything: it answers from its own knowledge, and when
your files can help, it answers from them and shows exactly where each statement came from.

It runs on open-weight models. On your own computer it needs no API key, and nothing you type leaves your machine.

**Live site: [hybrid-rag-chatbot-gilt.vercel.app](https://hybrid-rag-chatbot-gilt.vercel.app)**

[![CI](https://github.com/ayushiii2707/Hybrid-RAG-Chatbot/actions/workflows/ci.yml/badge.svg)](https://github.com/ayushiii2707/Hybrid-RAG-Chatbot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/chat-dark.png">
  <img src="docs/images/chat-light.png" alt="A question about paid leave, answered with a numbered source that opens the handbook">
</picture>

## What it does

- **Normal conversation**: streamed answers, follow-up questions, long-conversation memory, stop, retry, search.
- **Your documents**: PDF, Word, text, Markdown, HTML, CSV and pictures, with OCR for scans.
- **Answers you can check**: numbered citations open the passage they came from. If the documents do not say,
  it tells you.
- **Hybrid search**: BM25 keywords and embeddings, combined with reciprocal rank fusion, then reranked.
- **Several people**: private document collections, sharing, administrators, an audit log.
- **Accessible web app**: light and dark, phone to desktop, keyboard and screen reader.
- **Runs at home or online**: on a laptop with Ollama, with Docker, or [on Vercel](#hosting-on-vercel).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/sign-up-dark.png">
  <img src="docs/images/sign-up-light.png" alt="The sign-up window, with an illustration of orbits beside the form">
</picture>

## Start with Docker

You need [Docker](https://docs.docker.com/get-docker/), [Ollama](https://ollama.com) and about 8 GB of memory.

```bash
ollama pull granite4.1:3b
ollama pull qwen3-embedding:0.6b
cp .env.example .env
```

Put a long random value in `POSTGRES_PASSWORD` in `.env`, then:

```bash
docker compose up --build
```

Open <http://localhost:8080> and create an account. On a computer without Ollama, set the two `BASE_URL` lines in
`.env` and use `docker compose --profile ollama up --build`.

To make an account an administrator:

```bash
docker compose exec api python -m app.cli create-admin --email you@example.com
```

## Start without Docker

You need Python 3.11, Node 22 with pnpm, PostgreSQL with [pgvector](https://github.com/pgvector/pgvector), Ollama
with the two models above, and Tesseract if you want OCR.

```bash
cd backend
python3.11 -m venv .venv && source .venv/bin/activate
pip install --require-hashes -r requirements-dev.lock
export DATABASE_URL=postgresql://ragchat@localhost:5432/ragchat
alembic upgrade head
uvicorn --factory app.main:create_app
```

```bash
cd frontend
pnpm install
pnpm dev
```

Open <http://localhost:5173>.

## How well it works

Measured with the default models on a laptop with 8 GB of memory, not with the hosted models of the live site:

| | Result |
|---|---|
| Questions never used before, first run | 29 of 33 right (88%) |
| New questions after fixing what that showed | 24 of 25 right (96%) |
| Hidden instructions in documents that changed the answer | 0 of 18 |

These are small sets over eight short documents. The default model is small and sometimes misreads a passage, so
check important answers against the source it shows.

How these were measured, and what they do not show: [docs/evaluation.md](docs/evaluation.md).

## Models

| Job | Default | Setting |
|---|---|---|
| Answers | [Granite 4.1 3B](https://ollama.com/library/granite4.1) | `LLM_MODEL` |
| Embeddings | [Qwen3 Embedding 0.6B](https://ollama.com/library/qwen3-embedding) | `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS` |
| Reranking | [MS MARCO MiniLM L12 v2](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L12-v2) | `RERANKER_REPO`, `RERANKER_REVISION` |

These fit a laptop with 8 GB of memory. With more, use a larger model: any Ollama model, or any server that speaks
the OpenAI protocol (`LLM_PROVIDER=openai`). `EMBEDDING_PROVIDER=onnx` runs a smaller version of the same embedding
model inside the backend, for computers without Ollama. After changing the embedding model, upload the documents again and
run the evaluation, because the relevance limits depend on it.

## Settings, design, API

- Settings: [.env.example](.env.example) for the common ones, [backend/app/config.py](backend/app/config.py) for all.
- Design, research behind it, security and limits: [docs/architecture.md](docs/architecture.md).
- API: `http://localhost:8000/api/docs` while the backend runs without Docker in development.

## Tests

```bash
cd backend && ruff check . && mypy && pytest
```

```bash
cd frontend && pnpm lint && pnpm test && pnpm test:e2e
```

The tests use small stand-in models, so they need no downloads. `pnpm test:e2e` needs Chrome and a test database; see
the `browser` job in [ci.yml](.github/workflows/ci.yml) for its settings.

## Before opening it to others

Set `ENVIRONMENT=production`, `JWT_SECRET` and the `SMTP_*` settings, and put a proxy with HTTPS in front of the
`web` service. Production refuses to start when these are missing; `ALLOW_NO_EMAIL=true` lets it start without email,
but then nobody can reset a forgotten password. Back up the `database` volume.

## Hosting on Vercel

[vercel.json](vercel.json) runs the web page and the backend's Docker image in one Vercel project. You also need a
PostgreSQL database with pgvector, such as Neon from the Vercel Marketplace, which sets `DATABASE_URL`, and a key for
a language model service. The live site uses free plans: Vercel, Neon and [Groq](https://console.groq.com).

It has daily limits, accepts files up to 4 MB, and needs a few seconds to wake up after a quiet time.

| Setting | Value |
|---|---|
| `ENVIRONMENT` | `production` |
| `JWT_SECRET` | a long random value |
| `PORT` | `8000` |
| `MIGRATE_ON_START` | `true` |
| `RUN_WORKER_IN_API` | `false` |
| `INGEST_DURING_UPLOAD` | `true`, because Vercel stops the server between requests |
| `PARSE_TIMEOUT_SECONDS` | `200` |
| `MAX_UPLOAD_MB`, `VITE_MAX_UPLOAD_MB` | `4`, because Vercel accepts requests up to 4.5 MB |
| `EMBEDDING_PROVIDER` | `onnx`, which searches documents inside the server |
| `LLM_PROVIDER` | `openai` |
| `LLM_BASE_URL`, `LLM_API_KEY` | an OpenAI-compatible service, such as `https://api.groq.com/openai` with its key |
| `LLM_MODEL`, `LLM_FALLBACK_MODEL` | `openai/gpt-oss-120b`, and `openai/gpt-oss-20b` for when its limit is reached |
| `LLM_EXTRA_BODY` | `{"reasoning_effort": "low", "include_reasoning": false}` for these models |
| `LLM_THINKING_TOKENS` | `400`, because these models think before they answer |
| `LLM_CONTEXT_TOKENS` | `6500`, to stay under Groq's free limit per minute |
| `SIMILARITY_WEAK` | `0.48`, measured for the built-in search model |
| `RERANK_CANDIDATES` | `15`, to save computing time |
| `SITE_QUESTIONS_PER_DAY`, `SITE_PASSAGES_PER_DAY`, `MAX_PASSAGES_PER_DOCUMENT` | `150`, `150`, `100`; Vercel pauses every project of a free account that uses too much computing time |
| `SMTP_*`, or `ALLOW_NO_EMAIL` | `true` starts without email; forgotten passwords then cannot be reset |

Questions and the passages that answer them are sent to the language model's service. With the default local setup they
stay on your computer.

## License

[MIT](LICENSE). The models have their own licenses; check them before commercial use.
