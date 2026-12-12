"""Request limits stored in PostgreSQL, so they hold across several API processes."""

from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.errors import AppError

_HIT = text(
    """
    INSERT INTO rate_limits (key, window_start, hits) VALUES (:key, :window, :amount)
    ON CONFLICT (key, window_start) DO UPDATE SET hits = rate_limits.hits + :amount
    RETURNING hits
    """
)


def enforce(db: Session, key: str, limit: int, window_seconds: int = 60, amount: int = 1) -> None:
    """Counts the amount and refuses when over the limit. Database errors propagate: it never fails open."""
    moment = int(datetime.now(UTC).timestamp())
    start = moment - moment % window_seconds
    values = {"key": key[:200], "window": datetime.fromtimestamp(start, UTC), "amount": amount}
    hits = db.execute(_HIT, values).scalar_one()
    db.commit()
    if hits > limit:
        wait = start + window_seconds - moment
        raise AppError(
            429,
            "rate_limited",
            f"Too many requests. Try again in {wait} seconds.",
            {"Retry-After": str(wait)},
        )
