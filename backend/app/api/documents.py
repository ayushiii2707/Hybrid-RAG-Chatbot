"""Collections and document uploads."""

import hashlib
import re
import unicodedata
import uuid
from pathlib import PurePath
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import AdminUser, CurrentUser, Db, client_ip, limit_uploads
from app.api.schemas import CollectionIn, CollectionOut, DocumentOut, SharingIn
from app.auth.service import audit
from app.config import get_settings
from app.db.models import Collection, Document, User
from app.errors import AppError, not_found
from app.ingestion import worker
from app.ingestion.parsers import detect_type
from app.retrieval.hybrid import accessible_collections

router = APIRouter(prefix="/api", tags=["documents"])

DEFAULT_COLLECTION = "My documents"


def _view(collection: Collection, user: User) -> CollectionOut:
    return CollectionOut(
        id=collection.id,
        name=collection.name,
        is_shared=collection.is_shared,
        is_mine=collection.owner_id == user.id,
    )


def _own_collection(db: Db, user: User, collection_id: uuid.UUID) -> Collection:
    collection = db.get(Collection, collection_id)
    if collection is None or collection.owner_id != user.id:
        raise not_found("Collection")
    return collection


def _default_collection(db: Db, user: User) -> Collection:
    mine = select(Collection).where(Collection.owner_id == user.id, Collection.name == DEFAULT_COLLECTION)
    if found := db.scalar(mine):
        return found
    try:
        with db.begin_nested():
            collection = Collection(owner_id=user.id, name=DEFAULT_COLLECTION)
            db.add(collection)
    except IntegrityError:  # two first uploads at the same moment
        return db.scalars(mine).one()
    return collection


def _own_document(db: Db, user: User, document_id: uuid.UUID) -> Document:
    document = db.get(Document, document_id)
    if document is None or db.get_one(Collection, document.collection_id).owner_id != user.id:
        raise not_found("Document")
    return document


def _queue(db: Db, document: Document) -> DocumentOut:
    """Hands the saved file to the worker, or reads it now where no worker can run."""
    db.commit()
    if get_settings().ingest_during_upload:
        worker.run_pending()
    db.refresh(document)
    return DocumentOut.model_validate(document)


def _safe_name(filename: str | None) -> str:
    name = PurePath((filename or "").replace("\\", "/")).name
    name = "".join(c for c in unicodedata.normalize("NFC", name) if unicodedata.category(c)[0] != "C")
    name = re.sub(r"\s+", " ", name).strip(" .") or "document"
    stem, suffix = PurePath(name).stem, PurePath(name).suffix[:20]
    return stem[:200] + suffix


@router.get("/collections")
def list_collections(user: CurrentUser, db: Db) -> list[CollectionOut]:
    _default_collection(db, user)
    db.commit()
    rows = db.scalars(
        select(Collection)
        .where(Collection.id.in_(accessible_collections(db, user.id)))
        .order_by(Collection.created_at)
    )
    return [_view(row, user) for row in rows]


@router.post("/collections", status_code=201)
def create_collection(body: CollectionIn, user: CurrentUser, db: Db) -> CollectionOut:
    collection = Collection(owner_id=user.id, name=body.name)
    db.add(collection)
    try:
        db.commit()
    except IntegrityError as exc:
        raise AppError(409, "name_taken", "You already have a collection with this name.") from exc
    return _view(collection, user)


@router.delete("/collections/{collection_id}", status_code=204)
def delete_collection(collection_id: uuid.UUID, user: CurrentUser, request: Request, db: Db) -> None:
    collection = _own_collection(db, user, collection_id)
    audit(db, "collection.deleted", user.id, client_ip(request), collection=str(collection_id))
    db.delete(collection)
    db.commit()


@router.put("/collections/{collection_id}/sharing")
def set_sharing(
    collection_id: uuid.UUID, body: SharingIn, admin: AdminUser, request: Request, db: Db
) -> CollectionOut:
    """Makes a collection readable by every user. Only administrators can do this, with their own."""
    collection = _own_collection(db, admin, collection_id)
    collection.is_shared = body.is_shared
    detail = {"collection": str(collection_id), "is_shared": body.is_shared}
    audit(db, "collection.sharing_changed", admin.id, client_ip(request), **detail)
    db.commit()
    return _view(collection, admin)


@router.get("/documents")
def list_documents(user: CurrentUser, db: Db) -> list[DocumentOut]:
    rows = db.scalars(
        select(Document)
        .where(Document.collection_id.in_(accessible_collections(db, user.id)))
        .order_by(Document.created_at.desc())
    )
    return [DocumentOut.model_validate(row) for row in rows]


def _read_upload(file: UploadFile) -> tuple[str, str, bytes]:
    megabytes = get_settings().max_upload_mb
    data = file.file.read(megabytes * 1024 * 1024 + 1)
    if len(data) > megabytes * 1024 * 1024:
        raise AppError(413, "file_too_large", f"Files can be at most {megabytes} MB.")
    if not data:
        raise AppError(422, "empty_file", "This file is empty.")
    filename = _safe_name(file.filename)
    media_type = detect_type(filename, data)
    if media_type is None:
        raise AppError(
            415,
            "unsupported_type",
            "This file type is not supported. Use PDF, Word (.docx), text, Markdown, HTML, CSV, PNG or JPEG.",
        )
    return filename, media_type, data


@router.post("/documents", status_code=202, dependencies=[Depends(limit_uploads)])
def upload_document(
    user: CurrentUser,
    request: Request,
    db: Db,
    file: Annotated[UploadFile, File()],
    collection_id: Annotated[uuid.UUID | None, Form()] = None,
) -> DocumentOut:
    """Queues the file. Poll the document until its status is `ready` or `failed`."""
    filename, media_type, data = _read_upload(file)
    collection = _own_collection(db, user, collection_id) if collection_id else _default_collection(db, user)
    owned = select(Collection.id).where(Collection.owner_id == user.id)
    count = db.scalar(select(func.count()).select_from(Document).where(Document.collection_id.in_(owned)))
    if (count or 0) >= get_settings().max_documents_per_user:
        raise AppError(409, "too_many_documents", "You have reached the document limit. Delete some first.")
    document = Document(
        collection_id=collection.id,
        filename=filename,
        media_type=media_type,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        content=data,
    )
    db.add(document)
    try:
        db.flush()
    except IntegrityError as exc:
        raise AppError(409, "duplicate", "This file is already in the collection.") from exc
    audit(db, "document.uploaded", user.id, client_ip(request), document=str(document.id))
    return _queue(db, document)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: uuid.UUID, user: CurrentUser, request: Request, db: Db) -> None:
    document = _own_document(db, user, document_id)
    audit(db, "document.deleted", user.id, client_ip(request), document=str(document_id))
    db.delete(document)
    db.commit()


@router.post("/documents/{document_id}/retry", status_code=202)
def retry_document(document_id: uuid.UUID, user: CurrentUser, db: Db) -> DocumentOut:
    document = _own_document(db, user, document_id)
    if document.status != "failed":
        raise AppError(409, "not_failed", "Only failed documents can be retried.")
    document.status, document.error, document.attempts = "queued", None, 0
    return _queue(db, document)
