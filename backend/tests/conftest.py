"""Tests run against a throwaway PostgreSQL, never against a configured database."""

import json
import os
import tempfile
import uuid

import pytest

os.environ.update(
    ENVIRONMENT="test",
    LLM_PROVIDER="fake",
    EMBEDDING_PROVIDER="fake",
    RERANKER_PROVIDER="fake",
    RUN_WORKER_IN_API="false",
    AUTH_REQUESTS_PER_MINUTE="10000",
    CHAT_REQUESTS_PER_MINUTE="10000",
    UPLOADS_PER_HOUR="10000",
    RELEVANCE_STRONG="0.6",
    RELEVANCE_WEAK="0.3",
    SIMILARITY_WEAK="0.5",
)

# DATABASE_URL is ignored on purpose: only a variable that says "test" can point the tests somewhere.
_url = os.environ.get("TEST_DATABASE_URL")
if not _url:
    import logging

    import pgserver

    logging.getLogger("pgserver").disabled = True  # it logs while the interpreter shuts down
    logging.getLogger("pgserver.postgres_server").disabled = True
    logging.getLogger("pgserver._commands").disabled = True
    _server = pgserver.get_server(tempfile.mkdtemp(prefix="pg"), cleanup_mode="delete")
    _url = _server.get_uri()
os.environ["DATABASE_URL"] = _url

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.api.chat import get_orchestrator  # noqa: E402
from app.auth import service  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.ingestion import worker  # noqa: E402
from app.llm.chat_models import get_chat_model  # noqa: E402
from app.main import create_app  # noqa: E402

PASSWORD = "correct horse battery"


@pytest.fixture(scope="session", autouse=True)
def database():
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture(autouse=True)
def clean(database):
    with session_scope() as db:
        db.execute(text("TRUNCATE users, rate_limits, audit_events CASCADE"))
    model = get_chat_model()
    model.calls, model.reply, model.fail_after = [], None, None
    get_orchestrator.cache_clear()
    yield


@pytest.fixture(scope="session")
def app():
    return create_app()


@pytest.fixture
def model():
    return get_chat_model()


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr("app.api.auth.send_email", lambda to, subject, body: sent.append((to, body)))
    return sent


class Person:
    """A signed-in client."""

    def __init__(self, app, role="user"):
        self.email = f"{uuid.uuid4().hex[:8]}@example.com"
        self.client = TestClient(app, raise_server_exceptions=False)
        with session_scope() as db:
            self.id = service.create_user(db, self.email, PASSWORD, "Test", role=role).id
        response = self.client.post("/api/auth/login", json={"email": self.email, "password": PASSWORD})
        assert response.status_code == 200, response.text
        self.token = response.json()["access_token"]
        self.client.headers["Authorization"] = f"Bearer {self.token}"

    def upload(self, name, data, **form):
        data = data.encode() if isinstance(data, str) else data
        return self.client.post("/api/documents", files={"file": (name, data)}, data=form)

    def learn(self, name, data, **form):
        response = self.upload(name, data, **form)
        assert response.status_code == 202, response.text
        while worker.run_once():
            pass
        found = {d["id"]: d for d in self.client.get("/api/documents").json()}
        return found[response.json()["id"]]

    def ask(self, content, conversation_id=None, mode="auto"):
        body = {"content": content, "mode": mode}
        if conversation_id:
            body["conversation_id"] = conversation_id
        return Answer(self.client.post("/api/chat", json=body))


class Answer:
    def __init__(self, response):
        assert response.status_code == 200, response.text
        lines = [line for line in response.text.splitlines() if line.startswith("data: ")]
        self.events = [json.loads(line[6:]) for line in lines]
        self.types = [event["type"] for event in self.events]
        self.message = self.one("done")["message"]
        self.sources = (self.one("sources") or {}).get("sources", [])
        self.conversation_id = self.one("start")["conversation_id"]

    def one(self, kind):
        return next((event for event in self.events if event["type"] == kind), None)


@pytest.fixture
def person(app):
    return lambda role="user": Person(app, role)


@pytest.fixture
def alice(person):
    return person()


@pytest.fixture
def bob(person):
    return person()


@pytest.fixture
def admin(person):
    return person("admin")
