"""What the model remembers of a conversation: recent messages in full, older ones as a summary."""

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.chat.prompts import summary_messages
from app.config import get_settings
from app.db.models import Conversation, Message
from app.db.session import session_scope
from app.errors import AppError
from app.ingestion.blocks import estimate_tokens
from app.llm.chat_models import ChatMessage, ChatModel, complete

logger = logging.getLogger(__name__)

KEEP_RECENT = 4


@dataclass
class Memory:
    summary: str
    recent: list[ChatMessage]


def _unsummarised(db: Session, conversation_id: uuid.UUID, after: int) -> list[Message]:
    query = (
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.seq > after, Message.content != "")
        .order_by(Message.seq)
    )
    return list(db.scalars(query))


def as_chat(message: Message) -> ChatMessage:
    return {"role": "user" if message.role == "user" else "assistant", "content": message.content}


def load(db: Session, conversation: Conversation, before_seq: int) -> Memory:
    budget = get_settings().history_tokens
    recent: list[ChatMessage] = []
    for message in reversed(_unsummarised(db, conversation.id, conversation.summarized_through)):
        if message.seq >= before_seq:
            continue
        budget -= estimate_tokens(message.content)
        if budget < 0 and recent:
            break
        entry = as_chat(message)
        if budget < 0:  # a single very long message: keep its beginning
            entry["content"] = entry["content"][: get_settings().history_tokens * 4] + " …"
        recent.insert(0, entry)
    return Memory(conversation.summary, recent)


def summarise_if_needed(conversation_id: uuid.UUID, model: ChatModel) -> None:
    """Runs after the answer was delivered, so the user never waits for it."""
    with session_scope() as db:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            return
        messages = _unsummarised(db, conversation_id, conversation.summarized_through)
        previous, start = conversation.summary, conversation.summarized_through
    if len(messages) <= get_settings().summarize_after_messages:
        return
    older = messages[:-KEEP_RECENT]
    try:
        prompt = summary_messages(previous, [as_chat(m) for m in older])
        summary = complete(model, prompt, max_tokens=300)
    except AppError:
        logger.warning(
            "Could not summarise conversation %s; will try after the next message", conversation_id
        )
        return
    if not summary:
        return
    with session_scope() as db:
        # The condition skips this if another request already moved the marker.
        db.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id, Conversation.summarized_through == start)
            .values(summary=summary, summarized_through=older[-1].seq)
        )
