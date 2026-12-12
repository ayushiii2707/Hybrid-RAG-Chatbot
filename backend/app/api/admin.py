"""Administration. Aggregates are computed by the database, never by loading rows."""

import uuid
from typing import Any

from fastapi import APIRouter, Query, Request
from sqlalchemy import select, text

from app.api.deps import AdminUser, Db, client_ip
from app.api.schemas import UserAdminIn, UserAdminOut
from app.auth.service import audit, revoke_all_sessions
from app.db.models import AuditEvent, User
from app.errors import AppError, not_found

router = APIRouter(prefix="/api/admin", tags=["admin"])

_OVERVIEW = text(
    """
    SELECT
      (SELECT count(*) FROM users) AS users,
      (SELECT count(*) FROM conversations) AS conversations,
      (SELECT count(*) FROM documents WHERE status = 'ready') AS documents_ready,
      (SELECT count(*) FROM documents WHERE status IN ('queued', 'processing')) AS documents_waiting,
      (SELECT count(*) FROM documents WHERE status = 'failed') AS documents_failed,
      count(*) AS answers,
      count(*) FILTER (WHERE route = 'documents') AS from_documents,
      count(*) FILTER (WHERE status = 'failed') AS failed,
      count(*) FILTER (WHERE feedback = 1) AS liked,
      count(*) FILTER (WHERE feedback = -1) AS disliked,
      percentile_cont(0.5) WITHIN GROUP (ORDER BY (trace->'ms'->>'first_token')::float) AS first_token_p50_ms,
      percentile_cont(0.95) WITHIN GROUP (ORDER BY (trace->'ms'->>'first_token')::float) AS first_token_p95_ms
    FROM messages WHERE role = 'assistant' AND created_at > now() - make_interval(days => :days)
    """
)


@router.get("/overview")
def overview(_: AdminUser, db: Db, days: int = Query(7, ge=1, le=365)) -> dict[str, Any]:
    return dict(db.execute(_OVERVIEW, {"days": days}).mappings().one())


@router.get("/users")
def list_users(
    _: AdminUser, db: Db, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)
) -> list[UserAdminOut]:
    rows = db.scalars(select(User).order_by(User.created_at.desc()).limit(limit).offset(offset))
    return [UserAdminOut.model_validate(row) for row in rows]


@router.patch("/users/{user_id}")
def update_user(
    user_id: uuid.UUID, body: UserAdminIn, admin: AdminUser, request: Request, db: Db
) -> UserAdminOut:
    user = db.get(User, user_id)
    if user is None:
        raise not_found("User")
    if user.id == admin.id:
        raise AppError(409, "own_account", "You cannot change your own role or status.")
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    revoke_all_sessions(db, user)
    changes = body.model_dump(exclude_none=True)
    audit(db, "account.updated", admin.id, client_ip(request), target=str(user_id), **changes)
    db.commit()
    return UserAdminOut.model_validate(user)


@router.get("/audit")
def audit_log(
    _: AdminUser, db: Db, limit: int = Query(100, ge=1, le=500), before: int | None = None
) -> list[dict[str, Any]]:
    query = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
    if before is not None:
        query = query.where(AuditEvent.id < before)
    return [
        {
            "id": row.id,
            "event": row.event,
            "user_id": row.user_id,
            "ip": row.ip,
            "detail": row.detail,
            "created_at": row.created_at,
        }
        for row in db.scalars(query)
    ]
