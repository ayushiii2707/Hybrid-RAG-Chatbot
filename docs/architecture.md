# Architecture

## How a question is answered

```mermaid
flowchart TD
    Q[Question] --> R[Rewrite follow-ups into a full question]
    R --> K[Keyword search<br/>BM25 in SQL]
    R --> V[Meaning search<br/>embeddings in pgvector]
    K --> F[Reciprocal rank fusion]
    V --> F
    F --> X[Cross-encoder reranker]
    X --> D{Do the passages help?}
    D -->|clearly| A[Answer from the documents, with citations]
    D -->|perhaps| B[Offer the passages, let the model decide]
    D -->|no| C[Answer from general knowledge]
    X --> O{About a whole document?}
    O -->|yes| A
```

The decision in the middle is what makes this a normal chatbot that also knows your documents. It looks at
four signals: the reranker's score, the embedding similarity, the share of rare question words found in a
passage, and matching codes such as `BX-200`. The limits are settings, measured with `backend/evals`.

The person can overrule it per question: *Auto*, *Documents only* (says so when the documents do not have the
answer) or *General*.

## Parts

| Part | Folder | Job |
|---|---|---|
| API | `backend/app/api` | HTTP, validation, permissions. No business rules. |
| Chat | `backend/app/chat` | Routing, prompts, memory, citations, the filter against hidden orders |
| Retrieval | `backend/app/retrieval` | Both searches, fusion, reranking, whole-document overviews |
| Ingestion | `backend/app/ingestion` | Reading files, OCR, splitting; runs as its own worker process |
| Models | `backend/app/llm` | Ollama or any OpenAI-compatible server, with an optional second model for when the first reaches its limit; plus test models |
| Accounts | `backend/app/auth` | Sign-in, sessions, codes, rate limits, audit log |
| Web app | `frontend/src` | React, one folder per feature |

PostgreSQL holds everything: accounts, conversations, files, passages, vectors, the job queue and rate limits.
One database means one backup, one transaction when a document is replaced or deleted, and permission checks in
the same query as the search.

## Hosted version

The same code runs on Vercel, with four differences that settings switch on:

- The server stops between requests, so a file is read while its upload waits instead of by a background worker.
- There is no model server. Embeddings come from a smaller version of the same model inside the backend
  (`EMBEDDING_PROVIDER=onnx`), and answers from a hosted open-weight model.
- The database is updated when the server starts. Servers that start together take turns.
- Daily limits for the whole site keep it inside a free plan: questions, and passages read from files.

## Decisions, and where they come from

| Decision | Reason or source |
|---|---|
| Fuse keyword and meaning search by rank, k = 60 | Reciprocal Rank Fusion, Cormack et al., SIGIR 2009 |
| Judge the passages before using them | Corrective RAG, [arXiv 2401.15884](https://arxiv.org/abs/2401.15884); Sufficient Context, [2411.06037](https://arxiv.org/abs/2411.06037) |
| Skip retrieval when it does not help | Adaptive-RAG, [2403.14403](https://arxiv.org/abs/2403.14403) |
| Hybrid search, then rerank, then generate | Best Practices in RAG, [2407.01219](https://arxiv.org/abs/2407.01219) |
| Search with both the last message and its rewrite | SemEval-2026 Task 8 system papers on multi-turn RAG |
| Few passages, question after the sources | Lost in the Middle, [2307.03172](https://arxiv.org/abs/2307.03172) |
| Mark sources as quotations, not instructions | Spotlighting, [2403.14720](https://arxiv.org/abs/2403.14720) |
| Passages carry their title and headings | The idea behind Contextual Retrieval, without a model call per passage |
| The reranker runs on ONNX Runtime | No PyTorch: a much smaller install |

## Security

- Passwords use Argon2id. Access tokens live 15 minutes and only in memory; the refresh token is an httpOnly
  cookie, is replaced at each use, and using an old one ends the session.
- Every query for documents, conversations or messages is filtered by the owner. Somebody else's item
  answers "not found", the same as one that does not exist.
- Files are read in a separate process with limits on time and pages (and, in Docker, on memory). Their type is
  checked against their content.
- Text in documents is untrusted. Sentences that give orders to an AI are removed before the model sees them,
  sources are marked as quotations, and the model has no tools, so it cannot act.
- Answers are shown without raw HTML or images, so an answer cannot load a tracking address.
- `ENVIRONMENT=production` refuses to start with a weak signing key, with test models, or without email unless `ALLOW_NO_EMAIL` accepts that.

No filter stops every injected instruction. Treat answers about documents from strangers with care.

## Known limits

- The default model has 3 billion parameters so that it runs on a laptop. It makes more mistakes than large
  hosted models, above all in arithmetic and long reasoning. Set `LLM_MODEL` to a larger one if you can.
- Keyword search computes BM25 in SQL over the passages you can see. That is fine for thousands of
  documents per person; for millions, use a dedicated search engine.
- English stemming and an English reranker are the defaults. For other languages change `TEXT_SEARCH_CONFIG`,
  `RERANKER_REPO` and `OCR_LANGUAGES`, then measure again.
