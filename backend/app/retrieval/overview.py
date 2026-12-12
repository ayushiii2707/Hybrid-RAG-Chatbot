"""Finds text for questions about whole documents, such as "summarise the file I uploaded".

Passage search cannot answer these: no passage resembles the request, because it is about all of them.
"""

import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Chunk, Document
from app.ingestion.chunker import readable_name
from app.retrieval.hybrid import Passage, load_passages

_SUMMARY = re.compile(
    r"\b(summar\w+|overview|outline|key (?:points|takeaways)|main (?:points|ideas)|tl;?dr|gist)\b", re.I
)
_ASKS_ABOUT = re.compile(r"\b(what|which|describe|explain|list|tell me about)\b", re.I)
# "file system" or "PDF format" is about computers, not about somebody's documents.
_NOUN = (
    r"(?:documents?|docs?|files?|pdfs?|uploads?|attachments?|spreadsheets?)\b"
    r"(?!\s+(?:systems?|formats?|permissions?|names?|types?|sizes?|paths?|extensions?|management)\b)"
)
_OWN_DOCUMENTS = re.compile(
    rf"\b(?:my|our|these|this|uploaded|attached)\s+(?:\w+\s+)?{_NOUN}"
    r"|\b(?:I|we)(?:'ve|\s+have)?\s+(?:just\s+)?(?:uploaded|attached)\b|\bdid I upload\b",
    re.I,
)
_THE_DOCUMENTS = re.compile(rf"\b(?:the|all|each|every)\s+(?:\w+\s+)?{_NOUN}", re.I)


def _words(text: str) -> set[str]:
    return {word for word in re.findall(r"\w+", text.lower()) if len(word) > 2}


def overview(db: Session, question: str, collections: list[uuid.UUID], limit: int) -> list[Passage]:
    """Opening passages of the documents meant: the ones named in the question, or else the newest."""
    summary = bool(_SUMMARY.search(question))
    if not summary and not _ASKS_ABOUT.search(question):
        return []
    recent = db.execute(
        select(Document.id, Document.filename)
        .where(Document.collection_id.in_(collections), Document.status == "ready")
        .order_by(Document.created_at.desc())
        .limit(200)
    ).all()
    asked = _words(question)
    # One ordinary word, as in "notes.md", names a document only when a summary is asked for.
    enough = 1 if summary else 2
    names = [(row.id, _words(readable_name(row.filename))) for row in recent]
    named = [document_id for document_id, name in names if len(name) >= enough and name <= asked]
    meant = _OWN_DOCUMENTS.search(question) or (summary and _THE_DOCUMENTS.search(question))
    if not named and not meant:
        return []
    chosen = named or [row.id for row in recent[:limit]]
    each = max(1, limit // len(chosen))
    ids: list[uuid.UUID] = []
    for document_id in chosen[:limit]:
        total = db.scalars(
            select(Chunk.id).where(Chunk.document_id == document_id).order_by(Chunk.ordinal)
        ).all()
        # Spread over the document, so the end is represented as well as the beginning.
        step = max(1, len(total) // each)
        ids.extend(total[::step][:each])
    return load_passages(db, ids)
