"""Turns one user message into a streamed answer.

1. Follow-ups are rewritten into standalone questions, the step that helped multi-turn retrieval most in
   SemEval-2026 Task 8.
2. Documents are searched, and the reranker's score decides the route (after CRAG and Adaptive-RAG, without an
   extra model call): strong evidence leads the answer, weak evidence may be ignored, none means plain chat.
3. The answer streams to the user, then its citations are checked and it is saved.
"""

import logging
import uuid
from collections.abc import Generator, Iterator
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.chat import citations, injection, memory, prompts
from app.config import get_settings
from app.db.models import Conversation, Message
from app.db.session import session_scope
from app.errors import AppError
from app.ingestion.blocks import estimate_tokens
from app.llm.chat_models import ChatMessage, ChatModel, complete, get_chat_model
from app.observability import CHAT_ANSWERS, Trace
from app.retrieval.hybrid import (
    HybridRetriever,
    Passage,
    accessible_collections,
    has_documents,
    load_passages,
    shares_code,
    with_neighbours,
)
from app.retrieval.overview import overview

logger = logging.getLogger(__name__)

NO_DOCUMENTS = "There is nothing to search yet. Upload a document, or switch off documents-only mode."

Mode = Literal["auto", "documents", "general"]
Event = dict[str, Any]


@dataclass
class Turn:
    """Everything known about the message being answered."""

    conversation_id: uuid.UUID
    question: str
    mode: Mode
    remembered: memory.Memory
    collections: list[uuid.UUID]
    has_documents: bool
    trace: Trace
    previous_sources: list[uuid.UUID]  # passages the last answer cited
    route: str = "general"
    passages: list[Passage] = field(default_factory=list)


def message_view(message: Message) -> dict[str, Any]:
    return {
        "id": str(message.id),
        "role": message.role,
        "content": message.content,
        "status": message.status,
        "route": message.route,
        "citations": message.citations or [],
        "feedback": message.feedback,
        "created_at": message.created_at.isoformat(),
    }


def source_view(number: int, passage: Passage) -> dict[str, Any]:
    return {
        "number": number,
        "document_id": str(passage.document_id),
        "title": passage.title,
        "page": passage.page,
        "section": passage.section,
        "excerpt": passage.text[:1200],
        "score": round(passage.score, 3),
    }


def _previous_sources(db: Session, conversation_id: uuid.UUID, before_seq: int) -> list[uuid.UUID]:
    trace = db.scalar(
        select(Message.trace)
        .where(
            Message.conversation_id == conversation_id, Message.role == "assistant", Message.seq < before_seq
        )
        .order_by(Message.seq.desc())
        .limit(1)
    )
    return [uuid.UUID(item) for item in (trace or {}).get("cited_passages", [])]


def _possibly_relevant(passage: Passage, query: str) -> bool:
    settings = get_settings()
    return (
        passage.score >= settings.relevance_weak
        or passage.coverage >= settings.coverage_weak
        # Shared words top up a similarity that is just short.
        or passage.similarity + passage.coverage / 5 >= settings.similarity_weak
        or shares_code(query, passage)
    )


class ChatOrchestrator:
    def __init__(self, model: ChatModel | None = None, retriever: HybridRetriever | None = None) -> None:
        self.model = model or get_chat_model()
        self.retriever = retriever or HybridRetriever()

    def answer(
        self, conversation_id: uuid.UUID, user_message: Message, user_id: uuid.UUID, mode: Mode
    ) -> Generator[Event, None, None]:
        """Yields events. If the reader disconnects, the part written so far is kept."""
        trace = Trace()
        with session_scope() as db:
            conversation = db.get_one(Conversation, conversation_id)
            collections = [] if mode == "general" else accessible_collections(db, user_id)
            turn = Turn(
                conversation_id=conversation_id,
                question=user_message.content,
                mode=mode,
                remembered=memory.load(db, conversation, user_message.seq),
                collections=collections,
                has_documents=has_documents(db, collections),
                trace=trace,
                previous_sources=_previous_sources(db, conversation_id, user_message.seq),
            )
        written: list[str] = []
        status = "failed"
        yield {
            "type": "start",
            "conversation_id": str(conversation_id),
            "user_message_id": str(user_message.id),
        }
        try:
            if turn.has_documents:
                yield {"type": "status", "stage": "searching"}
                self._retrieve(turn)
            yield {
                "type": "sources",
                "route": turn.route,
                "sources": [source_view(n, p) for n, p in enumerate(turn.passages, start=1)],
            }
            for piece in self._generate(turn):
                if not written:
                    trace.mark("first_token")
                written.append(piece)
                yield {"type": "delta", "text": piece}
            status = "complete"
        except GeneratorExit:
            status = "stopped"
            raise
        except AppError as exc:
            yield {"type": "error", "code": exc.code, "message": exc.message}
        except Exception:  # noqa: BLE001 - the response has started, so report it as an event
            logger.exception("Answering failed")
            yield {"type": "error", "code": "internal", "message": "Something went wrong. Please try again."}
        finally:
            saved = self._save(turn, "".join(written), status)
        yield {"type": "done", "message": saved}
        if status == "complete":
            memory.summarise_if_needed(conversation_id, self.model)

    def _standalone_question(self, turn: Turn) -> str:
        if not turn.remembered.recent:
            return turn.question
        with turn.trace.stage("rewrite"):
            prompt = prompts.rewrite_messages(turn.remembered.recent, turn.question)
            rewritten = complete(self.model, prompt, max_tokens=120)
        rewritten = rewritten.split("\n")[0].strip().strip('"')
        # A rewrite far longer than the original is the model answering instead of rewriting.
        if not rewritten or len(rewritten) > 4 * len(turn.question) + 300:
            return turn.question
        return rewritten

    def _retrieve(self, turn: Turn) -> None:
        settings = get_settings()
        standalone = self._standalone_question(turn)
        # Searching with both wordings beats either alone (Sifei, SemEval-2026 Task 8).
        query = turn.question if standalone == turn.question else f"{turn.question}\n{standalone}"
        with turn.trace.stage("retrieve"):
            found = self.retriever.search(query, turn.collections, rerank_query=standalone)
        best = found[0].score if found else 0.0
        # Only the user's own words count here; a rewrite may mention documents by itself.
        whole: list[Passage] = []
        if best < settings.relevance_strong:
            with session_scope() as db:
                whole = overview(db, turn.question, turn.collections, settings.context_chunks)
        if whole:
            turn.route, turn.passages = "documents", whole
            turn.trace.set(best_score=round(best, 4), overview=True)
            return
        if best >= settings.relevance_strong:
            turn.route = "documents"
        elif any(_possibly_relevant(p, query) for p in found) or (turn.mode == "documents" and found):
            turn.route = "mixed" if turn.mode == "auto" else "documents"
        closest = max((p.similarity for p in found), default=0.0)
        turn.trace.set(best_score=round(best, 4), similarity=round(closest, 4), candidates=len(found))
        turn.trace.set(coverage=round(max((p.coverage for p in found), default=0.0), 3))
        if settings.trace_content:
            turn.trace.set(standalone_question=standalone)
        if turn.route != "general":
            relevant = [p for p in found if _possibly_relevant(p, query)] or found[:3]
            turn.passages = [with_neighbours(relevant[0]), *relevant[1:]]
        if standalone != turn.question and best < settings.relevance_strong:
            self._recall_sources(turn)

    def _recall_sources(self, turn: Turn) -> None:
        """Offers what the last answer cited again. A follow-up like "and the other one?" is often answered
        right next to it, though searching for those words finds nothing."""
        known = {p.chunk_id for p in turn.passages}
        wanted = [item for item in turn.previous_sources if item not in known]
        if not wanted:
            return
        with session_scope() as db:
            # Asked again for permission: a shared collection may have been withdrawn since.
            recalled = load_passages(db, wanted, collections=turn.collections)
        if recalled:
            turn.passages = [*turn.passages, *recalled]
            if turn.route == "general":
                turn.route = "mixed" if turn.mode == "auto" else "documents"
            turn.trace.set(recalled=len(recalled))

    def _fit(self, turn: Turn, fixed_tokens: int) -> list[Passage]:
        """Keeps the best passages that fit into the model's context next to everything else."""
        settings = get_settings()
        room = settings.llm_context_tokens - settings.llm_max_output_tokens - fixed_tokens - 256
        kept: list[Passage] = []
        for passage in turn.passages:
            room -= estimate_tokens(passage.text) + 40
            if room < 0 and kept:
                break
            kept.append(passage)
        return kept

    def _generate(self, turn: Turn) -> Iterator[str]:
        if turn.mode == "documents" and not turn.passages:
            yield NO_DOCUMENTS
            return
        settings = get_settings()
        system = prompts.system_prompt(
            settings.app_name, turn.route, turn.has_documents, turn.remembered.summary
        )
        content = turn.question
        if turn.passages:
            history = sum(estimate_tokens(m["content"]) for m in turn.remembered.recent)
            turn.passages = self._fit(turn, estimate_tokens(system) + history + estimate_tokens(content))
            cleaned = [injection.remove_orders(p.text) for p in turn.passages]
            turn.trace.set(orders_removed=sum(count for _, count in cleaned))
            # Only the model sees the cleaned text; the reader is shown the document as it is.
            safe = [replace(p, text=text) for p, (text, _) in zip(turn.passages, cleaned, strict=True)]
            content = prompts.question_with_sources(turn.question, safe)
        messages: list[ChatMessage] = [
            {"role": "system", "content": system},
            *turn.remembered.recent,
            {"role": "user", "content": content},
        ]
        with turn.trace.stage("generate"):
            yield from self.model.stream(messages)

    def _save(self, turn: Turn, answer: str, status: str) -> dict[str, Any]:
        content, cited = citations.resolve(answer, len(turn.passages))
        route = turn.route
        if status == "complete" and route == "mixed":
            route = "documents" if cited else "general"
        turn.trace.set(route=route, evidence=turn.route, model=self.model.name, cited=cited)
        turn.trace.set(cited_passages=[str(turn.passages[n - 1].chunk_id) for n in cited])
        turn.trace.mark("total")
        CHAT_ANSWERS.labels(route, status).inc()
        logger.info("Answered", extra={"fields": {**turn.trace.data, "status": status}})
        with session_scope() as db:
            message = Message(
                conversation_id=turn.conversation_id,
                role="assistant",
                content=content,
                status=status,
                route=route,
                citations=[source_view(n, turn.passages[n - 1]) for n in sorted(cited)],
                trace=turn.trace.data,
            )
            exists = db.scalar(
                select(Conversation.id).where(Conversation.id == turn.conversation_id).with_for_update()
            )
            if exists is None:  # deleted while the answer was being written
                return {}
            db.add(message)
            db.execute(
                update(Conversation)
                .where(Conversation.id == turn.conversation_id)
                .values(updated_at=func.now())
            )
            db.flush()
            db.refresh(message)
            return message_view(message)
