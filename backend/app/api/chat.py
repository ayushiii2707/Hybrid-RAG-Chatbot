"""Conversations and streamed answers."""

import json
import uuid
from collections.abc import AsyncIterator, Generator
from functools import lru_cache
from typing import Any

import anyio
from anyio import to_thread
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, func, select, update

from app.api.deps import CurrentUser, Db, limit_chat
from app.api.schemas import (
    ConversationDetailOut,
    ConversationOut,
    FeedbackIn,
    MessageIn,
    RegenerateIn,
    RenameIn,
)
from app.chat.orchestrator import ChatOrchestrator, message_view
from app.config import get_settings
from app.db.models import Conversation, Message, User
from app.errors import AppError, not_found

router = APIRouter(prefix="/api", tags=["chat"])

Events = Generator[dict[str, Any], None, None]


@lru_cache
def get_orchestrator() -> ChatOrchestrator:
    return ChatOrchestrator()


def _own_conversation(db: Db, user: User, conversation_id: uuid.UUID) -> Conversation:
    """Another person's conversation is reported as missing, so ids cannot be probed."""
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise not_found("Conversation")
    return conversation


async def _server_sent_events(events: Events) -> AsyncIterator[str]:
    """Runs the blocking generator in worker threads, and closes it promptly if the reader leaves."""
    try:
        while (event := await to_thread.run_sync(next, events, None)) is not None:
            yield f"data: {json.dumps(event)}\n\n"
    finally:
        with anyio.CancelScope(shield=True):
            await to_thread.run_sync(events.close)


def _stream(events: Events) -> StreamingResponse:
    return StreamingResponse(
        _server_sent_events(events),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/chat", dependencies=[Depends(limit_chat)])
def send_message(body: MessageIn, user: CurrentUser, db: Db) -> StreamingResponse:
    """Streams server-sent events: start, status, sources, delta, then done (after error, if one occurs)."""
    limit = get_settings().max_message_chars
    if len(body.content) > limit:
        raise AppError(413, "message_too_long", f"Messages can have at most {limit:,} characters.")
    if body.conversation_id:
        conversation = _own_conversation(db, user, body.conversation_id)
    else:
        title = " ".join(body.content.split())
        conversation = Conversation(user_id=user.id, title=title[:57] + "…" if len(title) > 58 else title)
        db.add(conversation)
        db.flush()
    message = Message(conversation_id=conversation.id, role="user", content=body.content)
    db.add(message)
    db.execute(update(Conversation).where(Conversation.id == conversation.id).values(updated_at=func.now()))
    db.commit()
    db.refresh(message)
    return _stream(get_orchestrator().answer(conversation.id, message, user.id, body.mode))


@router.post("/conversations/{conversation_id}/regenerate", dependencies=[Depends(limit_chat)])
def regenerate(
    conversation_id: uuid.UUID, body: RegenerateIn, user: CurrentUser, db: Db
) -> StreamingResponse:
    """Replaces the last answer."""
    conversation = _own_conversation(db, user, conversation_id)
    question = db.scalar(
        select(Message)
        .where(Message.conversation_id == conversation.id, Message.role == "user")
        .order_by(Message.seq.desc())
        .limit(1)
    )
    if question is None:
        raise not_found("Message")
    db.execute(delete(Message).where(Message.conversation_id == conversation.id, Message.seq > question.seq))
    db.commit()
    return _stream(get_orchestrator().answer(conversation.id, question, user.id, body.mode))


@router.get("/conversations")
def list_conversations(
    user: CurrentUser,
    db: Db,
    search: str = Query("", max_length=200),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> list[ConversationOut]:
    query = select(Conversation).where(Conversation.user_id == user.id)
    if term := search.strip():
        query = query.where(Conversation.title.icontains(term, autoescape=True))
    rows = db.scalars(query.order_by(Conversation.updated_at.desc()).limit(limit).offset(offset))
    return [ConversationOut.model_validate(row) for row in rows]


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: uuid.UUID, user: CurrentUser, db: Db) -> ConversationDetailOut:
    conversation = _own_conversation(db, user, conversation_id)
    messages = db.scalars(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.seq)
    )
    return ConversationDetailOut(
        id=conversation.id,
        title=conversation.title,
        updated_at=conversation.updated_at,
        messages=[message_view(message) for message in messages],
    )


@router.patch("/conversations/{conversation_id}")
def rename_conversation(
    conversation_id: uuid.UUID, body: RenameIn, user: CurrentUser, db: Db
) -> ConversationOut:
    conversation = _own_conversation(db, user, conversation_id)
    conversation.title = body.title
    db.commit()
    return ConversationOut.model_validate(conversation)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    db.delete(_own_conversation(db, user, conversation_id))
    db.commit()


@router.put("/messages/{message_id}/feedback", status_code=204)
def give_feedback(message_id: uuid.UUID, body: FeedbackIn, user: CurrentUser, db: Db) -> None:
    mine = select(Conversation.id).where(Conversation.user_id == user.id)
    changed = db.execute(
        update(Message)
        .where(Message.id == message_id, Message.role == "assistant", Message.conversation_id.in_(mine))
        .values(feedback=body.feedback)
        .returning(Message.id)
    ).first()
    if changed is None:
        raise not_found("Message")
    db.commit()
