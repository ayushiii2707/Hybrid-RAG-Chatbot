"""Background document processing. Run with `python -m app.ingestion.worker`, or inside the API."""

import logging
import multiprocessing
import threading
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from concurrent.futures.process import BrokenProcessPool
from pathlib import PurePath

from sqlalchemy import delete, func, insert, select, text, update

from app.auth.rate_limit import enforce
from app.config import get_settings
from app.db.models import Chunk, Document
from app.db.session import session_scope
from app.errors import AppError, ModelUnavailable
from app.ingestion.blocks import ParsedDocument, ParseError, estimate_tokens
from app.ingestion.chunker import chunk, readable_name
from app.ingestion.parsers import parse
from app.observability import DOCUMENTS, QUEUE_DEPTH, setup_logging
from app.retrieval.embedder import BATCH, Embedder, get_embedder

logger = logging.getLogger(__name__)

MAINTENANCE_SECONDS = 3600

_CLAIM = text(
    """
    UPDATE documents SET status = 'processing', attempts = attempts + 1, updated_at = now()
    WHERE id = (
        SELECT id FROM documents
        WHERE status = 'queued'
           OR (status = 'processing' AND updated_at < now() - make_interval(mins => :stale))
        ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED
    )
    RETURNING id, attempts
    """
)


def parse_isolated(media_type: str, data: bytes) -> ParsedDocument:
    """Parses in a separate process: a crash or hang there cannot take the service down."""
    pool = ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"))
    try:
        return pool.submit(parse, media_type, data).result(timeout=get_settings().parse_timeout_seconds)
    except BrokenProcessPool as exc:
        raise ParseError("This file could not be read: it crashed the parser.") from exc
    except FutureTimeout as exc:
        for process in list(getattr(pool, "_processes", {}).values()):
            process.kill()
        raise ParseError("This file took too long to read.") from exc
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def claim_next() -> uuid.UUID | None:
    settings = get_settings()
    with session_scope() as db:
        row = db.execute(_CLAIM, {"stale": settings.ingestion_stale_minutes}).first()
        if row and row.attempts > settings.ingestion_max_attempts:
            _finish(row.id, "failed", "Processing stopped repeatedly. Please delete the file and try again.")
            return None
        return row.id if row else None


def _finish(document_id: uuid.UUID, status: str, error: str | None) -> None:
    with session_scope() as db:
        db.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(status=status, error=error, updated_at=func.now())
        )


def _check_size(passages: int) -> None:
    settings = get_settings()
    if passages > settings.max_passages_per_document:
        raise ParseError("This file has too much text. Please split it into smaller files.")
    if settings.site_passages_per_day:
        try:
            with session_scope() as db:
                enforce(db, "site:passages", settings.site_passages_per_day, 24 * 3600, passages)
        except AppError as exc:
            raise ParseError("This site has read as many files as it can today. Try again tomorrow.") from exc


def process(document_id: uuid.UUID, embedder: Embedder | None = None) -> None:
    """Everything slow happens first; the old passages are swapped for the new ones in one transaction."""
    settings = get_settings()
    embedder = embedder or get_embedder()
    with session_scope() as db:
        row = db.execute(
            select(Document.filename, Document.media_type, Document.content, Document.collection_id).where(
                Document.id == document_id
            )
        ).first()
    if row is None:
        return
    parsed = parse_isolated(row.media_type, row.content)
    title = PurePath(row.filename).stem.replace("_", " ").replace("-", " ")
    passages = chunk(parsed, settings.chunk_tokens, settings.chunk_overlap_tokens)
    _check_size(len(passages))
    texts = [passage.search_text(readable_name(title)) for passage in passages]
    vectors: list[list[float]] = []
    for start in range(0, len(texts), BATCH):
        vectors += embedder.embed_documents(texts[start : start + BATCH])
        with session_scope() as db:  # shows the job is alive, so no other worker takes it over
            db.execute(update(Document).where(Document.id == document_id).values(updated_at=func.now()))
    with session_scope() as db:
        exists = db.scalar(select(Document.id).where(Document.id == document_id).with_for_update())
        if exists is None:  # deleted while it was being processed
            return
        db.execute(delete(Chunk).where(Chunk.document_id == document_id))
        db.execute(
            insert(Chunk),
            [
                {
                    "document_id": document_id,
                    "collection_id": row.collection_id,
                    "ordinal": ordinal,
                    "page": passage.page,
                    "section": passage.section,
                    "text": passage.text,
                    "search_text": search_text,
                    "token_count": estimate_tokens(passage.text),
                    "embedding": vector,
                    "embedding_model": embedder.name,
                }
                for ordinal, (passage, search_text, vector) in enumerate(
                    zip(passages, texts, vectors, strict=True)
                )
            ],
        )
        db.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(
                status="ready",
                error=None,
                page_count=parsed.page_count,
                chunk_count=len(passages),
                updated_at=func.now(),
            )
        )


def run_once() -> bool:
    """Processes one document. Returns whether there was one."""
    document_id = claim_next()
    if document_id is None:
        return False
    started = time.perf_counter()
    try:
        process(document_id)
    except ParseError as exc:
        _finish(document_id, "failed", str(exc))
        DOCUMENTS.labels("failed").inc()
    except ModelUnavailable:
        logger.warning("Embedding model unavailable; document %s goes back to the queue", document_id)
        _retry_or_fail(document_id, "The embedding model is not available.")
    except Exception:  # noqa: BLE001 - one bad document must not stop the worker
        logger.exception("Processing document %s failed", document_id)
        _retry_or_fail(document_id, "Something went wrong while processing this file.")
    else:
        DOCUMENTS.labels("ready").inc()
        logger.info("Processed document %s in %.1fs", document_id, time.perf_counter() - started)
    return True


def run_pending() -> None:
    """Processes everything that is waiting, for hosts without a permanent worker."""
    while run_once():
        pass
    maintain()


def _retry_or_fail(document_id: uuid.UUID, reason: str) -> None:
    with session_scope() as db:
        attempts = db.scalar(select(Document.attempts).where(Document.id == document_id)) or 0
    if attempts >= get_settings().ingestion_max_attempts:
        _finish(document_id, "failed", reason)
        DOCUMENTS.labels("failed").inc()
    else:
        _finish(document_id, "queued", reason)


def maintain() -> None:
    """Removes expired rows."""
    with session_scope() as db:
        db.execute(text("DELETE FROM rate_limits WHERE window_start < now() - interval '1 day'"))
        db.execute(text("DELETE FROM refresh_tokens WHERE expires_at < now()"))
        db.execute(text("DELETE FROM one_time_codes WHERE expires_at < now() - interval '1 day'"))
        db.execute(
            text("DELETE FROM audit_events WHERE created_at < now() - make_interval(days => :days)"),
            {"days": get_settings().audit_retention_days},
        )


def run(stop: threading.Event) -> None:
    settings = get_settings()
    next_maintenance = 0.0
    while not stop.is_set():
        pause = settings.worker_poll_seconds
        try:
            if time.monotonic() >= next_maintenance:
                maintain()
                next_maintenance = time.monotonic() + MAINTENANCE_SECONDS
            worked = run_once()
            with session_scope() as db:
                queued = db.scalar(
                    select(func.count()).select_from(Document).where(Document.status == "queued")
                )
            QUEUE_DEPTH.set(queued or 0)
            # After a failure that requeued the document, wait before trying it again.
            if worked and not _waiting_for_model():
                continue
            pause = settings.worker_poll_seconds if not worked else 10.0
        except Exception:  # noqa: BLE001 - for example the database restarting
            logger.exception("Worker loop error")
            pause = 10.0
        stop.wait(pause)


def _waiting_for_model() -> bool:
    with session_scope() as db:
        query = select(Document.id).where(Document.status == "queued", Document.error.is_not(None)).limit(1)
        return db.scalar(query) is not None


if __name__ == "__main__":
    import signal

    setup_logging(get_settings().log_level)
    stopping = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stopping.set())
    logger.info("Worker started")
    run(stopping)
