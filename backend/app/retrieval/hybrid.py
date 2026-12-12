"""Hybrid search: BM25 and vector search run independently, are fused by rank, then reranked."""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache

from sqlalchemy import func, literal, or_, select, text, true
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Chunk, Collection, Document
from app.db.session import session_scope
from app.retrieval.embedder import Embedder, get_embedder
from app.retrieval.reranker import Reranker, get_reranker

MAX_QUERY_CHARS = 2000

# Okapi BM25 (Robertson et al.) over PostgreSQL's own index. `ts_rank` is not used because it ignores
# how rare a word is, which is most of what makes keyword search useful.
_BM25 = text(
    r"""
    WITH terms AS (
        SELECT lexeme FROM unnest(to_tsvector(CAST(:config AS regconfig), :query))
    ), wanted AS (
        SELECT CAST(string_agg(
            '''' || replace(replace(lexeme, '\', '\\'), '''', '''''') || '''', ' | '
        ) AS tsquery) AS q FROM terms
    ), stats AS (
        SELECT count(*)::float8 AS n, greatest(avg(token_count), 1)::float8 AS avgdl
        FROM chunks WHERE collection_id = ANY(:collections)
    ), postings AS (
        SELECT c.id, c.token_count AS len, entry.lexeme, cardinality(entry.positions)::float8 AS tf
        FROM chunks c CROSS JOIN wanted CROSS JOIN LATERAL unnest(c.tsv) AS entry
        WHERE c.collection_id = ANY(:collections) AND c.tsv @@ wanted.q
          AND entry.lexeme IN (SELECT lexeme FROM terms)
    ), frequencies AS (
        SELECT lexeme, count(*)::float8 AS df FROM postings GROUP BY lexeme
    ), weights AS (
        SELECT t.lexeme, ln(1 + (s.n - coalesce(f.df, 0) + 0.5) / (coalesce(f.df, 0) + 0.5)) AS idf,
               t.lexeme ~ '[[:alpha:]]' AS is_word
        FROM terms t CROSS JOIN stats s LEFT JOIN frequencies f USING (lexeme)
    )
    SELECT p.id, sum(
        w.idf * p.tf * (:k1 + 1) / (p.tf + :k1 * (1 - :b + :b * p.len / s.avgdl))
    ) AS score,
    -- Share of the question found here, rare words counting more. Bare numbers match by chance.
    coalesce(sum(w.idf) FILTER (WHERE w.is_word), 0)
        / greatest((SELECT sum(idf) FROM weights WHERE is_word), 1e-9) AS coverage
    FROM postings p JOIN weights w USING (lexeme) CROSS JOIN stats s
    GROUP BY p.id ORDER BY score DESC, p.id LIMIT :limit
    """
)


@dataclass(frozen=True)
class Passage:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    page: int | None
    section: str
    text: str
    search_text: str = field(repr=False, default="")
    ordinal: int = 0
    score: float = 0.0
    similarity: float = 0.0
    coverage: float = 0.0


def accessible_collections(db: Session, user_id: uuid.UUID) -> list[uuid.UUID]:
    """The single place that decides what a user may read: their own collections and shared ones."""
    query = select(Collection.id).where(or_(Collection.owner_id == user_id, Collection.is_shared))
    return list(db.scalars(query))


def has_documents(db: Session, collections: list[uuid.UUID]) -> bool:
    query = select(Chunk.id).where(Chunk.collection_id.in_(collections)).limit(1)
    return bool(collections) and db.scalar(query) is not None


def keyword_search(
    db: Session, query: str, collections: list[uuid.UUID], limit: int
) -> dict[uuid.UUID, float]:
    """Best matches first, each with the share of the question's words it contains."""
    settings = get_settings()
    rows = db.execute(
        _BM25,
        {
            "config": settings.text_search_config,
            "query": query[:MAX_QUERY_CHARS],
            "collections": collections,
            "k1": settings.bm25_k1,
            "b": settings.bm25_b,
            "limit": limit,
        },
    )
    return {row.id: float(row.coverage) for row in rows}


@lru_cache
def _iterative_scan_supported() -> bool:
    with session_scope() as db:
        version = db.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")) or "0"
    return tuple(int(part) for part in version.split(".")[:2]) >= (0, 8)


def vector_search(
    db: Session, vector: list[float], model: str, collections: list[uuid.UUID], limit: int
) -> list[uuid.UUID]:
    # A filtered HNSW search can otherwise return too few rows: the index finds neighbours first and
    # drops the ones the user may not see. Older pgvector versions fall back to an exact scan.
    if _iterative_scan_supported():
        db.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
        db.execute(text(f"SET LOCAL hnsw.ef_search = {max(int(limit), 100)}"))
    else:
        db.execute(text("SET LOCAL enable_indexscan = off"))
    query = (
        select(Chunk.id)
        .where(Chunk.collection_id.in_(collections), Chunk.embedding_model == model)
        .order_by(Chunk.embedding.cosine_distance(vector))
        .limit(limit)
    )
    return list(db.scalars(query))


def reciprocal_rank_fusion(rankings: Sequence[Sequence[uuid.UUID]], k: int) -> list[uuid.UUID]:
    """Cormack et al., SIGIR 2009: needs only ranks, so the two scores never have to be comparable."""
    scores: dict[uuid.UUID, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1 / (k + rank)
    return sorted(scores, key=lambda item: (-scores[item], str(item)))


def load_passages(
    db: Session,
    ids: list[uuid.UUID],
    vector: list[float] | None = None,
    collections: list[uuid.UUID] | None = None,
) -> list[Passage]:
    """Pass `collections` unless the ids come from a search that was already limited to them."""
    distance = Chunk.embedding.cosine_distance(vector) if vector else literal(1.0)
    rows = db.execute(
        select(Chunk, Document.filename, distance)
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.id.in_(ids), Chunk.collection_id.in_(collections) if collections is not None else true())
    )
    found = {
        chunk.id: Passage(
            chunk_id=chunk.id,
            document_id=chunk.document_id,
            title=filename,
            page=chunk.page,
            section=chunk.section,
            text=chunk.text,
            search_text=chunk.search_text,
            ordinal=chunk.ordinal,
            similarity=1 - float(far if far is not None else 1),
        )
        for chunk, filename, far in rows
    }
    return [found[item] for item in ids if item in found]


class HybridRetriever:
    def __init__(self, embedder: Embedder | None = None, reranker: Reranker | None = None) -> None:
        self.embedder = embedder or get_embedder()
        self.reranker = reranker or get_reranker()

    def candidates(self, query: str, collections: list[uuid.UUID]) -> list[Passage]:
        settings = get_settings()
        vector = self.embedder.embed_query(query[:MAX_QUERY_CHARS])
        limit = settings.candidates_per_retriever
        with session_scope() as db:
            by_meaning = vector_search(db, vector, self.embedder.name, collections, limit)
            by_words = keyword_search(db, query, collections, limit)
            fused = reciprocal_rank_fusion([by_meaning, list(by_words)], settings.rrf_k)
            found = load_passages(db, fused[: settings.rerank_candidates], vector)
            return [replace(p, coverage=by_words.get(p.chunk_id, 0.0)) for p in found]

    def search(
        self, query: str, collections: list[uuid.UUID], *, rerank_query: str | None = None
    ) -> list[Passage]:
        """Best passages first, each with a 0-1 relevance score."""
        if not collections or not query.strip():
            return []
        passages = self.candidates(query, collections)
        scores = self.reranker.score(rerank_query or query, [p.search_text for p in passages])
        ranked = [replace(p, score=score) for p, score in zip(passages, scores, strict=True)]
        # Below the weak threshold the reranker's scores are noise, so those keep their fused order.
        settings = get_settings()
        ranked.sort(key=lambda p: -p.score if p.score >= settings.relevance_weak else 0)
        return ranked[: settings.context_chunks]


# Error codes, part and model numbers: E07, BX-200, KB4012. They start with a letter, unlike "3pm" or "25th".
_CODE = re.compile(r"\b[A-Za-z][A-Za-z-]*\d[\w-]*")


def shares_code(query: str, passage: Passage) -> bool:
    """A code the question and passage have in common is strong evidence, though models see only noise."""
    written = {code.lower() for code in _CODE.findall(passage.search_text)}
    return any(code.lower() in written for code in _CODE.findall(query))


def with_neighbours(passage: Passage) -> Passage:
    """Adds the passages just before and after, so a list of steps is not cut in half."""
    with session_scope() as db:
        rows = db.scalars(
            select(Chunk)
            .where(
                Chunk.document_id == passage.document_id,
                Chunk.ordinal.between(passage.ordinal - 1, passage.ordinal + 1),
                func.coalesce(Chunk.section, "") == passage.section,
            )
            .order_by(Chunk.ordinal)
        ).all()
    if len(rows) < 2:
        return passage
    merged = rows[0].text
    for row in rows[1:]:
        merged = _join_overlap(merged, row.text)
    return replace(passage, text=merged, page=rows[0].page)


def _join_overlap(left: str, right: str) -> str:
    """Joins two passages without repeating the lines they share."""
    left_lines, right_lines = left.split("\n"), right.split("\n")
    for size in range(min(len(left_lines), len(right_lines)), 0, -1):
        if left_lines[-size:] == right_lines[:size]:
            return "\n".join(left_lines + right_lines[size:])
    return f"{left}\n{right}"
