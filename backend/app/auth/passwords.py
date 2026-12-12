"""Password hashing with Argon2id."""

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import get_settings
from app.errors import AppError

_hasher = PasswordHasher()
# Checked when the account does not exist, so both cases take the same time.
_DUMMY = _hasher.hash(secrets.token_urlsafe(16))

_COMMON = {"password", "qwerty", "letmein", "welcome", "iloveyou", "admin", "changeme", "abc", ""}


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, stored: str | None) -> bool:
    try:
        return _hasher.verify(stored or _DUMMY, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def check_password_policy(password: str, email: str) -> None:
    """Length plus a check for obvious choices (NIST 800-63B advises against composition rules)."""
    minimum = get_settings().password_min_length
    lowered = password.lower()
    if len(password) < minimum:
        raise AppError(422, "weak_password", f"Use at least {minimum} characters.")
    if len(password) > 128:
        raise AppError(422, "weak_password", "Use at most 128 characters.")
    core = lowered.strip("0123456789!@#$%^&*.?_- ")
    if core in _COMMON or len(set(lowered)) < 4 or lowered == email.lower():
        raise AppError(422, "weak_password", "That password is too easy to guess.")


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def keyed_hash(value: str) -> str:
    """For short codes: a plain hash of six digits could be reversed by trying them all."""
    key = get_settings().jwt_secret.get_secret_value().encode()
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()
