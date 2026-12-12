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
DAY = 24 * 3600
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
    settings = get_settings()
    enforce(db, f"chat:{user.id}", settings.chat_requests_per_minute)
    if settings.site_questions_per_day:
        try:
            enforce(db, "site:questions", settings.site_questions_per_day, DAY)
        except AppError as exc:
            message = "This site has answered as many questions as it can today. Please come back tomorrow."
            raise AppError(429, "site_limit", message, exc.headers) from exc


def limit_uploads(user: CurrentUser, db: Db) -> None:
    enforce(db, f"upload:{user.id}", get_settings().uploads_per_hour, 3600)
