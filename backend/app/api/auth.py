"""Registration, sign-in, sessions and password recovery."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Request, Response

from app.api.deps import CurrentUser, Db, client_ip, limit_auth
from app.api.schemas import (
    DeleteAccountIn,
    EmailIn,
    LoginIn,
    NoticeOut,
    PasswordChangeIn,
    RegisterIn,
    RegisterOut,
    ResetIn,
    TokenOut,
    UserOut,
    VerifyIn,
)
from app.auth import passwords, service
from app.auth.mailer import send_email
from app.auth.rate_limit import enforce
from app.config import get_settings
from app.db.models import User
from app.errors import AppError

router = APIRouter(prefix="/api/auth", tags=["auth"])

COOKIE = "refresh_token"
COOKIE_PATH = "/api/auth"
RefreshCookie = Annotated[str | None, Cookie(alias=COOKIE)]


def _respond(response: Response, user: User, session: service.LoginSession) -> TokenOut:
    """The long-lived token goes into a cookie scripts cannot read and other sites cannot send."""
    settings = get_settings()
    response.set_cookie(
        COOKIE,
        session.refresh_token,
        max_age=settings.refresh_token_days * 86400,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
    )
    return TokenOut(
        access_token=session.access_token,
        expires_in=session.expires_in,
        user=UserOut.model_validate(user),
    )


def _send_code(tasks: BackgroundTasks, db: Db, user: User, purpose: str, subject: str) -> None:
    code = service.issue_code(db, user, purpose)
    minutes = get_settings().code_ttl_minutes
    body = (
        f"Your code is {code}. It expires in {minutes} minutes.\n\n"
        "If you did not ask for it, ignore this email."
    )
    tasks.add_task(send_email, user.email, f"{get_settings().app_name}: {subject}", body)


@router.post("/register", status_code=201, dependencies=[Depends(limit_auth)])
def register(
    body: RegisterIn, request: Request, response: Response, db: Db, tasks: BackgroundTasks
) -> RegisterOut:
    user = service.create_user(db, body.email, body.password, body.display_name)
    service.audit(db, "account.created", user.id, client_ip(request))
    needs_code = get_settings().require_email_verification
    session = None
    if needs_code:
        _send_code(tasks, db, user, "verify", "confirm your email")
    else:
        session = _respond(response, user, service.start_session(db, user))
    db.commit()
    return RegisterOut(verification_required=needs_code, session=session)


@router.post("/verify-email", dependencies=[Depends(limit_auth)])
def verify_email(body: VerifyIn, request: Request, response: Response, db: Db) -> TokenOut:
    user = service.consume_code(db, body.email, "verify", body.code)
    user.email_verified = True
    service.audit(db, "account.verified", user.id, client_ip(request))
    result = _respond(response, user, service.start_session(db, user))
    db.commit()
    return result


@router.post("/login", dependencies=[Depends(limit_auth)])
def login(body: LoginIn, request: Request, response: Response, db: Db) -> TokenOut:
    # Also limited per account, so guessing one password from many addresses is slow too.
    enforce(db, f"login:{body.email.lower()}", 10, 900)
    try:
        user = service.authenticate(db, body.email, body.password)
    except AppError as exc:
        known = service.find_user(db, body.email)
        service.audit(db, "login.failed", known.id if known else None, client_ip(request), reason=exc.code)
        db.commit()
        raise
    service.audit(db, "login.succeeded", user.id, client_ip(request))
    result = _respond(response, user, service.start_session(db, user))
    db.commit()
    return result


@router.post("/refresh")
def refresh(response: Response, db: Db, refresh_token: RefreshCookie = None) -> TokenOut:
    if not refresh_token:
        raise AppError(401, "not_signed_in", "Please sign in.")
    user, session = service.rotate_session(db, refresh_token)
    result = _respond(response, user, session)
    db.commit()
    return result


@router.post("/logout", status_code=204)
def logout(response: Response, db: Db, refresh_token: RefreshCookie = None) -> None:
    if refresh_token:
        service.end_session(db, refresh_token)
        db.commit()
    response.delete_cookie(COOKIE, path=COOKIE_PATH)


@router.post("/resend-code", status_code=202, dependencies=[Depends(limit_auth)])
def resend_code(body: EmailIn, db: Db, tasks: BackgroundTasks) -> NoticeOut:
    enforce(db, f"code:{body.email.lower()}", 5, 3600)
    user = service.find_user(db, body.email)
    if user and user.is_active and not user.email_verified:
        _send_code(tasks, db, user, "verify", "confirm your email")
        db.commit()
    return NoticeOut(message="If that account needs confirming, a new code is on its way.")


@router.post("/forgot-password", status_code=202, dependencies=[Depends(limit_auth)])
def forgot_password(body: EmailIn, request: Request, db: Db, tasks: BackgroundTasks) -> NoticeOut:
    """The reply is the same whether or not the account exists."""
    if not get_settings().can_send_codes:
        raise AppError(503, "no_email", "This site cannot send emails, so passwords cannot be reset here.")
    enforce(db, f"code:{body.email.lower()}", 5, 3600)
    user = service.find_user(db, body.email)
    if user and user.is_active:
        _send_code(tasks, db, user, "reset", "reset your password")
        service.audit(db, "password.reset_requested", user.id, client_ip(request))
        db.commit()
    return NoticeOut(message="If that email has an account, a code is on its way.")


@router.post("/reset-password", dependencies=[Depends(limit_auth)])
def reset_password(body: ResetIn, request: Request, db: Db) -> NoticeOut:
    passwords.check_password_policy(body.password, body.email)
    user = service.consume_code(db, body.email, "reset", body.code)
    user.password_hash = passwords.hash_password(body.password)
    user.email_verified = True  # they just proved they can read this mailbox
    service.revoke_all_sessions(db, user)
    service.audit(db, "password.reset", user.id, client_ip(request))
    db.commit()
    return NoticeOut(message="Your password was changed. Please sign in.")


@router.get("/me")
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/change-password", dependencies=[Depends(limit_auth)])
def change_password(
    body: PasswordChangeIn, user: CurrentUser, request: Request, response: Response, db: Db
) -> TokenOut:
    if not passwords.verify_password(body.current_password, user.password_hash):
        raise AppError(400, "invalid_login", "Your current password is incorrect.")
    passwords.check_password_policy(body.new_password, user.email)
    user.password_hash = passwords.hash_password(body.new_password)
    service.revoke_all_sessions(db, user)
    service.audit(db, "password.changed", user.id, client_ip(request))
    result = _respond(response, user, service.start_session(db, user))
    db.commit()
    return result


@router.post("/delete-account", status_code=204, dependencies=[Depends(limit_auth)])
def delete_account(
    body: DeleteAccountIn, user: CurrentUser, request: Request, response: Response, db: Db
) -> None:
    """Removes the account with its conversations and documents."""
    if not passwords.verify_password(body.password, user.password_hash):
        raise AppError(400, "invalid_login", "Your password is incorrect.")
    service.audit(db, "account.deleted", None, client_ip(request))
    db.delete(user)
    db.commit()
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
