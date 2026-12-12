"""Accounts, sessions and one-time codes."""

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import passwords
from app.config import get_settings
from app.db.models import AuditEvent, OneTimeCode, RefreshToken, User
from app.errors import AppError

ISSUER = "hybrid-rag-chatbot"


def now() -> datetime:
    return datetime.now(UTC)


def audit(
    db: Session, event: str, user_id: uuid.UUID | None = None, ip: str | None = None, **detail: Any
) -> None:
    db.add(AuditEvent(event=event, user_id=user_id, ip=ip, detail=detail))


def find_user(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def create_user(db: Session, email: str, password: str, display_name: str, role: str = "user") -> User:
    """`role` is set by trusted callers only (the admin CLI); the public API never passes it."""
    passwords.check_password_policy(password, email)
    user = User(
        email=email.strip().lower(),
        display_name=display_name.strip(),
        password_hash=passwords.hash_password(password),
        role=role,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "email_taken", "An account with this email already exists.") from exc
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = find_user(db, email)
    valid = passwords.verify_password(password, user.password_hash if user else None)
    if not user or not valid or not user.is_active:
        raise AppError(401, "invalid_login", "Email or password is incorrect.")
    if get_settings().require_email_verification and not user.email_verified:
        raise AppError(403, "email_unverified", "Confirm your email address before signing in.")
    return user


# --- Sessions -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LoginSession:
    access_token: str
    refresh_token: str
    expires_in: int


def _access_token(user: User) -> tuple[str, int]:
    settings = get_settings()
    lifetime = settings.access_token_minutes * 60
    claims = {
        "sub": str(user.id),
        "ver": user.token_version,
        "iss": ISSUER,
        "iat": now(),
        "exp": now() + timedelta(seconds=lifetime),
    }
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm="HS256"), lifetime


def start_session(db: Session, user: User, family: uuid.UUID | None = None) -> LoginSession:
    refresh = secrets.token_urlsafe(48)
    db.add(
        RefreshToken(
            user_id=user.id,
            family_id=family or uuid.uuid4(),
            token_hash=passwords.sha256(refresh),
            expires_at=now() + timedelta(days=get_settings().refresh_token_days),
        )
    )
    access, lifetime = _access_token(user)
    return LoginSession(access, refresh, lifetime)


def user_from_access_token(db: Session, token: str) -> User:
    """The account is re-read on every request, so role changes and deactivation apply at once."""
    invalid = AppError(401, "invalid_token", "Please sign in again.")
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer=ISSUER,
            options={"require": ["sub", "ver", "exp", "iss"]},
        )
        user = db.get(User, uuid.UUID(claims["sub"]))
    except (jwt.PyJWTError, ValueError) as exc:
        raise invalid from exc
    if not user or not user.is_active or user.token_version != claims["ver"]:
        raise invalid
    return user


def rotate_session(db: Session, refresh_token: str) -> tuple[User, LoginSession]:
    """Each refresh token works once. Reuse means it was copied, so the whole family is revoked.

    Within a few seconds reuse is accepted: reloading a page can lose the reply that carried the new token.
    """
    invalid = AppError(401, "invalid_token", "Please sign in again.")
    stored = db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == passwords.sha256(refresh_token))
        .with_for_update()
    )
    if not stored or stored.revoked_at or stored.expires_at < now():
        raise invalid
    grace = timedelta(seconds=get_settings().refresh_reuse_grace_seconds)
    if stored.used_at and stored.used_at < now() - grace:
        db.execute(
            update(RefreshToken).where(RefreshToken.family_id == stored.family_id).values(revoked_at=now())
        )
        audit(db, "session.reuse_detected", stored.user_id)
        db.commit()
        raise invalid
    user = db.get(User, stored.user_id)
    if not user or not user.is_active:
        raise invalid
    stored.used_at = now()
    return user, start_session(db, user, stored.family_id)


def end_session(db: Session, refresh_token: str) -> None:
    family = (
        select(RefreshToken.family_id)
        .where(RefreshToken.token_hash == passwords.sha256(refresh_token))
        .scalar_subquery()
    )
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family)
        .values(revoked_at=now())
        .execution_options(synchronize_session=False)
    )


def revoke_all_sessions(db: Session, user: User) -> None:
    user.token_version += 1
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now())
    )


# --- One-time codes -------------------------------------------------------------------------------


def issue_code(db: Session, user: User, purpose: str) -> str:
    db.execute(
        update(OneTimeCode)
        .where(OneTimeCode.user_id == user.id, OneTimeCode.purpose == purpose, OneTimeCode.used_at.is_(None))
        .values(used_at=now())
    )
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.add(
        OneTimeCode(
            user_id=user.id,
            purpose=purpose,
            code_hash=passwords.keyed_hash(f"{user.id}:{purpose}:{code}"),
            expires_at=now() + timedelta(minutes=get_settings().code_ttl_minutes),
        )
    )
    return code


def consume_code(db: Session, email: str, purpose: str, code: str) -> User:
    """Checks a code. Failed attempts are committed so they count even though the request fails."""
    invalid = AppError(400, "invalid_code", "That code is wrong or has expired.")
    user = find_user(db, email)
    if not user or not user.is_active:
        raise invalid
    stored = db.scalar(
        select(OneTimeCode)
        .where(OneTimeCode.user_id == user.id, OneTimeCode.purpose == purpose, OneTimeCode.used_at.is_(None))
        .order_by(OneTimeCode.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if not stored or stored.expires_at < now() or stored.attempts >= get_settings().code_max_attempts:
        raise invalid
    expected = passwords.keyed_hash(f"{user.id}:{purpose}:{code}")
    if not secrets.compare_digest(expected, stored.code_hash):
        stored.attempts += 1
        db.commit()
        raise invalid
    stored.used_at = now()
    return user
