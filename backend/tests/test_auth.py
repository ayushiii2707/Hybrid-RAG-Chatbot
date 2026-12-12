import re
from datetime import timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.auth import mailer, service
from app.config import Settings, get_settings
from app.db.models import AuditEvent, User
from app.db.session import session_scope
from tests.conftest import PASSWORD


@pytest.fixture
def client(app):
    return TestClient(app, raise_server_exceptions=False)


def register(client, **extra):
    body = {"email": "new@example.com", "password": PASSWORD, "display_name": "New"} | extra
    return client.post("/api/auth/register", json=body)


def test_register_gives_an_ordinary_account(client):
    response = register(client)
    assert response.status_code == 201
    assert response.json()["session"]["user"]["role"] == "user"


def test_nobody_can_choose_their_own_role(client):
    assert register(client, role="admin").status_code == 422


def test_no_accounts_exist_by_default():
    with session_scope() as db:
        assert db.scalars(select(User)).all() == []


@pytest.mark.parametrize(
    "password", ["short", "password123456", "aaaaaaaaaaaa", "new@example.com", "1234567890"]
)
def test_weak_passwords_are_refused(client, password):
    response = register(client, password=password)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "weak_password"


def test_validation_errors_do_not_repeat_the_password(client):
    response = register(client, email="not-an-email", password="my private phrase")
    assert response.status_code == 422
    assert "my private phrase" not in response.text


def test_duplicate_email_ignores_case(client):
    register(client)
    assert register(client, email="NEW@example.com").status_code == 409


def test_unknown_email_and_wrong_password_look_the_same(alice, client):
    wrong = client.post("/api/auth/login", json={"email": alice.email, "password": "wrong password"})
    unknown = client.post(
        "/api/auth/login", json={"email": "ghost@example.com", "password": "wrong password"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_refresh_cookie_is_protected(client):
    cookie = register(client).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/auth" in cookie


def test_a_lost_refresh_reply_does_not_sign_the_user_out(client):
    register(client)
    cookie = {"Cookie": f"refresh_token={client.cookies['refresh_token']}"}
    client.cookies.clear()
    assert client.post("/api/auth/refresh", headers=cookie).status_code == 200
    client.cookies.clear()
    assert client.post("/api/auth/refresh", headers=cookie).status_code == 200


def test_refresh_rotates_and_reuse_revokes_everything(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "refresh_reuse_grace_seconds", 0)
    register(client)
    stolen = client.cookies["refresh_token"]
    assert client.post("/api/auth/refresh").status_code == 200
    latest = client.cookies["refresh_token"]
    assert latest != stolen

    client.cookies.clear()
    thief = client.post("/api/auth/refresh", headers={"Cookie": f"refresh_token={stolen}"})
    assert thief.status_code == 401
    victim = client.post("/api/auth/refresh", headers={"Cookie": f"refresh_token={latest}"})
    assert victim.status_code == 401
    with session_scope() as db:
        assert db.scalar(select(AuditEvent).where(AuditEvent.event == "session.reuse_detected"))


def test_logout_ends_the_session(client):
    register(client)
    token = client.cookies["refresh_token"]
    assert client.post("/api/auth/logout").status_code == 204
    client.cookies.clear()
    again = client.post("/api/auth/refresh", headers={"Cookie": f"refresh_token={token}"})
    assert again.status_code == 401


def forge(alice, key=None, algorithm="HS256", **changes):
    claims = {
        "sub": str(alice.id),
        "ver": 0,
        "iss": service.ISSUER,
        "exp": service.now() + timedelta(minutes=5),
    } | changes
    key = get_settings().jwt_secret.get_secret_value() if key is None else key
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm=algorithm)


def test_tampered_tokens_are_refused(alice):
    forgeries = {
        "wrong key": forge(alice, key="x" * 40),
        "unsigned": forge(alice, key="", algorithm="none"),
        "expired": forge(alice, exp=service.now() - timedelta(minutes=1)),
        "no expiry": forge(alice, exp=None),
        "other issuer": forge(alice, iss="elsewhere"),
        "old version": forge(alice, ver=-1),
        "bad subject": forge(alice, sub="not-a-uuid"),
        "deleted user": forge(alice, sub="00000000-0000-0000-0000-000000000000"),
        "garbage": "abc.def.ghi",
    }
    for name, token in forgeries.items():
        response = alice.client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, name
    good = alice.client.get("/api/auth/me", headers={"Authorization": f"Bearer {forge(alice)}"})
    assert good.status_code == 200


def test_role_claim_in_a_token_is_ignored(alice):
    token = forge(alice, role="admin")
    response = alice.client.get("/api/admin/users", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403


def test_password_reset(alice, client, outbox):
    response = client.post("/api/auth/forgot-password", json={"email": alice.email})
    assert response.status_code == 202
    to, body = outbox[0]
    code = re.search(r"\d{6}", body)[0]
    assert to == alice.email
    assert code not in response.text

    reset = {"email": alice.email, "code": code, "password": "a whole new phrase"}
    assert client.post("/api/auth/reset-password", json=reset).status_code == 200
    assert alice.client.get("/api/auth/me").status_code == 401, "existing sessions must end"
    assert client.post("/api/auth/reset-password", json=reset).status_code == 400, "codes work once"
    login = {"email": alice.email, "password": "a whole new phrase"}
    assert client.post("/api/auth/login", json=login).status_code == 200


def test_reset_request_does_not_reveal_accounts(alice, client, outbox):
    known = client.post("/api/auth/forgot-password", json={"email": alice.email})
    unknown = client.post("/api/auth/forgot-password", json={"email": "ghost@example.com"})
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert len(outbox) == 1


def test_reset_code_locks_after_too_many_guesses(alice, client, outbox):
    client.post("/api/auth/forgot-password", json={"email": alice.email})
    code = re.search(r"\d{6}", outbox[0][1])[0]
    wrong = "000000" if code != "000000" else "111111"
    body = {"email": alice.email, "password": "a whole new phrase"}
    for _ in range(get_settings().code_max_attempts):
        assert client.post("/api/auth/reset-password", json=body | {"code": wrong}).status_code == 400
    assert client.post("/api/auth/reset-password", json=body | {"code": code}).status_code == 400


def test_email_verification(client, outbox, monkeypatch):
    monkeypatch.setattr(get_settings(), "require_email_verification", True)
    response = register(client)
    assert response.json() == {"verification_required": True, "session": None}
    login = {"email": "new@example.com", "password": PASSWORD}
    assert client.post("/api/auth/login", json=login).json()["error"]["code"] == "email_unverified"
    code = re.search(r"\d{6}", outbox[0][1])[0]
    verified = client.post("/api/auth/verify-email", json={"email": "new@example.com", "code": code})
    assert verified.status_code == 200
    assert client.post("/api/auth/login", json=login).status_code == 200


def test_change_password_signs_out_other_sessions(alice):
    body = {"current_password": PASSWORD, "new_password": "a whole new phrase"}
    response = alice.client.post("/api/auth/change-password", json=body)
    assert response.status_code == 200
    assert alice.client.get("/api/auth/me").status_code == 401
    fresh = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert alice.client.get("/api/auth/me", headers=fresh).status_code == 200


def test_delete_account_removes_everything(alice):
    alice.learn("notes.txt", "The launch code name is Bluebird.")
    alice.ask("hello")
    assert alice.client.post("/api/auth/delete-account", json={"password": "nope"}).status_code == 400
    assert alice.client.post("/api/auth/delete-account", json={"password": PASSWORD}).status_code == 204
    with session_scope() as db:
        for table in ("users", "documents", "chunks", "conversations", "messages"):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_sign_in_is_rate_limited(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_requests_per_minute", 3)
    body = {"email": "someone@example.com", "password": "guess guess"}
    codes = [client.post("/api/auth/login", json=body).status_code for _ in range(8)]
    assert codes[0] == 401
    assert 429 in codes


def test_guessing_one_account_is_limited_across_addresses(alice, client):
    body = {"email": alice.email, "password": "guess guess"}
    codes = [client.post("/api/auth/login", json=body).status_code for _ in range(21)]
    assert 429 in codes


def test_production_refuses_unsafe_settings():
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(environment="production", smtp_host="mail", _env_file=None)
    with pytest.raises(ValueError, match="SMTP_HOST"):
        Settings(environment="production", jwt_secret="x" * 40, _env_file=None)
    with pytest.raises(ValueError, match="tests only"):
        Settings(environment="production", jwt_secret="x" * 40, smtp_host="mail", _env_file=None)
    with pytest.raises(ValueError, match="REQUIRE_EMAIL_VERIFICATION"):
        Settings(
            environment="production",
            jwt_secret="x" * 40,
            allow_no_email=True,
            require_email_verification=True,
            _env_file=None,
        )


def test_a_site_without_email_says_so_and_never_logs_codes(alice, client, monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), "environment", "production")
    response = client.post("/api/auth/forgot-password", json={"email": alice.email})
    assert response.status_code == 503 and "cannot send emails" in response.json()["error"]["message"]
    mailer.send_email("a@example.com", "Your code", "Your code is 123456")
    assert "123456" not in caplog.text


def test_development_key_is_random():
    first, second = Settings(_env_file=None), Settings(_env_file=None)
    assert first.jwt_secret != second.jwt_secret
