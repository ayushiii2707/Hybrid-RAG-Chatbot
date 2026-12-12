"""One person must never reach another person's data, by any route."""

import re
import uuid

import pytest
from fastapi.testclient import TestClient


def test_everything_needs_a_sign_in(app):
    client = TestClient(app)
    open_auth = {"register", "login", "refresh", "logout", "verify-email", "resend-code"}
    open_auth |= {"forgot-password", "reset-password"}
    checked = 0
    for path, operations in app.openapi()["paths"].items():
        if not path.startswith("/api/") or (
            path.startswith("/api/auth/") and path.split("/")[-1] in open_auth
        ):
            continue
        url = re.sub(r"\{\w+\}", str(uuid.uuid4()), path)
        for method in operations:
            assert client.request(method, url).status_code == 401, f"{method} {path}"
            checked += 1
    assert checked >= 18


def test_admin_routes_refuse_users(alice):
    for path in ("overview", "users", "audit"):
        assert alice.client.get(f"/api/admin/{path}").status_code == 403
    target = f"/api/admin/users/{alice.id}"
    assert alice.client.patch(target, json={"role": "admin"}).status_code == 403


def test_conversations_are_private(alice, bob):
    answer = alice.ask("my private question")
    url = f"/api/conversations/{answer.conversation_id}"
    assert bob.client.get(url).status_code == 404
    assert bob.client.patch(url, json={"title": "mine now"}).status_code == 404
    assert bob.client.delete(url).status_code == 404
    assert bob.client.post(f"{url}/regenerate", json={}).status_code == 404
    body = {"content": "hi", "conversation_id": answer.conversation_id}
    assert bob.client.post("/api/chat", json=body).status_code == 404
    feedback = f"/api/messages/{answer.message['id']}/feedback"
    assert bob.client.put(feedback, json={"feedback": 1}).status_code == 404
    assert bob.client.get("/api/conversations").json() == []
    assert alice.client.get(url).status_code == 200


def test_documents_are_private(alice, bob):
    document = alice.learn("salary.txt", "Alice earns 90,000 euros at Contoso.")
    assert document["status"] == "ready"
    assert bob.client.get("/api/documents").json() == []
    assert bob.client.delete(f"/api/documents/{document['id']}").status_code == 404
    assert bob.client.post(f"/api/documents/{document['id']}/retry").status_code == 404
    assert bob.upload("x.txt", "hello", collection_id=document["collection_id"]).status_code == 404

    question = "How many euros does Alice earn at Contoso?"
    assert alice.ask(question).message["route"] == "documents"
    for mode in ("auto", "documents"):
        answer = bob.ask(question, mode=mode)
        assert answer.sources == []
        assert "90,000" not in str(answer.events)


def test_shared_collections_are_readable_but_not_editable(admin, alice):
    shared = admin.client.post("/api/collections", json={"name": "Handbook"}).json()
    document = admin.learn(
        "policy.txt", "Employees get 28 vacation days each year.", collection_id=shared["id"]
    )
    question = "How many vacation days do employees get each year?"
    assert alice.ask(question).sources == []

    url = f"/api/collections/{shared['id']}"
    assert admin.client.put(f"{url}/sharing", json={"is_shared": True}).status_code == 200
    assert alice.ask(question).message["route"] == "documents"
    assert alice.client.delete(f"/api/documents/{document['id']}").status_code == 404
    assert alice.client.delete(url).status_code == 404

    admin.client.put(f"{url}/sharing", json={"is_shared": False})
    assert alice.ask(question).sources == []


def test_users_cannot_share(alice):
    mine = alice.client.get("/api/collections").json()[0]
    response = alice.client.put(f"/api/collections/{mine['id']}/sharing", json={"is_shared": True})
    assert response.status_code == 403


def test_deactivation_applies_immediately(admin, alice):
    url = f"/api/admin/users/{alice.id}"
    assert admin.client.patch(url, json={"is_active": False}).status_code == 200
    assert alice.client.get("/api/auth/me").status_code == 401
    assert alice.client.post("/api/auth/refresh").status_code == 401


def test_admin_cannot_lock_themselves_out(admin):
    response = admin.client.patch(f"/api/admin/users/{admin.id}", json={"is_active": False})
    assert response.status_code == 409


def test_admin_sees_audit_trail_and_overview(admin, alice):
    alice.ask("hello")
    events = [row["event"] for row in admin.client.get("/api/admin/audit").json()]
    assert "login.succeeded" in events
    overview = admin.client.get("/api/admin/overview").json()
    assert overview["answers"] == 1 and overview["first_token_p50_ms"] is not None


def test_metrics_are_hidden_without_a_token(app, monkeypatch):
    from app.config import get_settings

    client = TestClient(app)
    assert client.get("/metrics").status_code == 404
    monkeypatch.setattr(get_settings(), "metrics_token", type(get_settings().metrics_token)("scrape-me"))
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 404
    assert "chat_answers_total" in client.get("/metrics", headers={"Authorization": "Bearer scrape-me"}).text


def test_requests_are_counted_by_route_not_by_address(app, alice):
    from prometheus_client import REGISTRY

    alice.client.get(f"/api/conversations/{uuid.uuid4()}")
    labels = {"method": "GET", "route": "/api/conversations/{conversation_id}", "status": "404"}
    assert REGISTRY.get_sample_value("http_requests_total", labels) >= 1


def test_security_headers_and_health(app):
    response = TestClient(app).get("/health/ready")
    assert response.json()["status"] == "ok"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Request-ID"]


@pytest.mark.parametrize("path", ["/api/conversations/not-a-uuid", "/api/conversations?limit=100000"])
def test_bad_input_is_a_client_error(alice, path):
    assert alice.client.get(path).status_code == 422


def test_oversized_requests_are_refused(alice):
    assert alice.client.post("/api/chat", json={"content": "x" * 9000}).status_code == 413
    assert alice.client.post("/api/chat", json={"content": "x" * 300_000}).status_code == 413
