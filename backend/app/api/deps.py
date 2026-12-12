"""Shared request dependencies."""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth import service
from app.auth.rate_limit import enforce
from app.config import get_settings
from app.db.models import User
from app.db.session import get_db
from app.errors import AppError

Db = Annotated[Session, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False)


def client_ip(request: Request) -> str:
    """Behind a proxy, uvicorn's --proxy-headers and --forwarded-allow-ips settings fill this in safely."""
    return request.client.host if request.client else "unknown"


def current_user(db: Db, token: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> User:
    if token is None:
        raise AppError(401, "not_signed_in", "Please sign in.", {"WWW-Authenticate": "Bearer"})
    return service.user_from_access_token(db, token.credentials)


CurrentUser = Annotated[User, Depends(current_user)]


def admin_user(user: CurrentUser) -> User:
    if user.role != "admin":
        raise AppError(403, "forbidden", "Administrator access is required.")
    return user


AdminUser = Annotated[User, Depends(admin_user)]


def limit_auth(request: Request, db: Db) -> None:
    enforce(db, f"auth:{client_ip(request)}", get_settings().auth_requests_per_minute)


def limit_chat(user: CurrentUser, db: Db) -> None:
    enforce(db, f"chat:{user.id}", get_settings().chat_requests_per_minute)


def limit_uploads(user: CurrentUser, db: Db) -> None:
    enforce(db, f"upload:{user.id}", get_settings().uploads_per_hour, 3600)
