"""Request and response shapes."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Code = Annotated[str, StringConstraints(pattern=r"^\d{6}$")]
Password = Annotated[str, Field(max_length=256)]
Mode = Literal["auto", "documents", "general"]


class Strict(BaseModel):
    """Unknown fields are refused, so a client cannot smuggle in something like `role`."""

    model_config = ConfigDict(extra="forbid")


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RegisterIn(Strict):
    email: EmailStr
    password: Password
    display_name: Name


class LoginIn(Strict):
    email: EmailStr
    password: Password


class EmailIn(Strict):
    email: EmailStr


class VerifyIn(Strict):
    email: EmailStr
    code: Code


class ResetIn(VerifyIn):
    password: Password


class PasswordChangeIn(Strict):
    current_password: Password
    new_password: Password


class DeleteAccountIn(Strict):
    password: Password


class UserOut(Out):
    id: uuid.UUID
    email: str
    display_name: str
    role: str
    email_verified: bool


class TokenOut(BaseModel):
    access_token: str
    expires_in: int
    user: UserOut


class NoticeOut(BaseModel):
    message: str


class RegisterOut(BaseModel):
    verification_required: bool
    session: TokenOut | None


class ConversationOut(Out):
    id: uuid.UUID
    title: str
    updated_at: datetime


class RenameIn(Strict):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class ConversationDetailOut(ConversationOut):
    messages: list[dict[str, Any]]


class MessageIn(Strict):
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    conversation_id: uuid.UUID | None = None
    mode: Mode = "auto"


class RegenerateIn(Strict):
    mode: Mode = "auto"


class FeedbackIn(Strict):
    feedback: Literal[-1, 1] | None


class CollectionIn(Strict):
    name: Name


class CollectionOut(Out):
    id: uuid.UUID
    name: str
    is_shared: bool
    is_mine: bool


class SharingIn(Strict):
    is_shared: bool


class DocumentOut(Out):
    id: uuid.UUID
    collection_id: uuid.UUID
    filename: str
    media_type: str
    size_bytes: int
    status: str
    error: str | None
    page_count: int
    chunk_count: int
    created_at: datetime


class UserAdminOut(UserOut):
    is_active: bool
    created_at: datetime


class UserAdminIn(Strict):
    role: Literal["user", "admin"] | None = None
    is_active: bool | None = None
