"""The thin layers around email, the command line and the real models, tested without the network."""

import json
import smtplib
import threading
from types import SimpleNamespace

import httpx
import numpy as np
import pytest

from app import cli
from app.auth import mailer, service
from app.config import Settings, get_settings
from app.db.session import session_scope
from app.errors import ModelUnavailable
from app.ingestion import worker
from app.retrieval.embedder import HttpEmbedder
from app.retrieval.reranker import OnnxReranker


class FakeSmtp:
    log: list = []

    def __init__(self, host, port, timeout):
        self.log.append(("connect", host, port))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def starttls(self):
        self.log.append(("starttls",))

    def login(self, user, _):
        self.log.append(("login", user))

    def send_message(self, message):
        self.log.append(("send", message["To"], message.get_content().strip()))


def test_email_is_encrypted_before_login(monkeypatch):
    settings = Settings(smtp_host="mail.test", smtp_username="robot")
    monkeypatch.setattr(mailer, "get_settings", lambda: settings)
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    monkeypatch.setattr(FakeSmtp, "log", [])
    mailer.send_email("a@example.com", "Your code", "123456")
    assert [entry[0] for entry in FakeSmtp.log] == ["connect", "starttls", "login", "send"]
    assert FakeSmtp.log[-1] == ("send", "a@example.com", "123456")


def test_unreachable_mail_server_does_not_break_the_request(monkeypatch):
    def refuse(*_, **__):
        raise ConnectionRefusedError

    monkeypatch.setattr(mailer, "get_settings", lambda: Settings(smtp_host="mail.test"))
    monkeypatch.setattr(smtplib, "SMTP", refuse)
    mailer.send_email("a@example.com", "Your code", "123456")


def test_cli_creates_and_promotes_administrators(monkeypatch, capsys):
    monkeypatch.setattr("getpass.getpass", lambda _: "correct horse battery")
    cli.create_admin("new-admin@example.com", "New")
    with session_scope() as db:
        service.create_user(db, "member@example.com", "correct horse battery", "Member")
    cli.create_admin("member@example.com", "ignored")
    with session_scope() as db:
        for email in ("new-admin@example.com", "member@example.com"):
            assert service.find_user(db, email).role == "admin"
    assert "is now an administrator" in capsys.readouterr().out


def test_cli_reports_mismatched_passwords(monkeypatch):
    answers = iter(["correct horse battery", "something else entirely"])
    monkeypatch.setattr("getpass.getpass", lambda _: next(answers))
    monkeypatch.setattr("sys.argv", ["app.cli", "create-admin", "--email", "x@example.com"])
    with pytest.raises(SystemExit, match="do not match"):
        cli.main()


def embedder(provider: str, reply) -> HttpEmbedder:
    made = HttpEmbedder(Settings(embedding_provider=provider, embedding_dimensions=2))
    made.client = httpx.Client(base_url="http://model.test", transport=httpx.MockTransport(reply))
    return made


@pytest.mark.parametrize("provider", ["ollama", "openai"])
def test_embeddings_are_normalised_and_in_order(provider):
    def reply(request):
        texts = json.loads(request.content)["input"]
        vectors = [[3.0 * len(text), 4.0 * len(text)] if text else [0.0, 0.0] for text in texts]
        if provider == "ollama":
            return httpx.Response(200, json={"embeddings": vectors})
        # OpenAI-compatible servers may answer out of order.
        data = [{"index": i, "embedding": v} for i, v in enumerate(vectors)]
        return httpx.Response(200, json={"data": data[::-1]})

    texts = ["x" * n for n in range(40)]  # more than one batch, and one empty text
    vectors = embedder(provider, reply).embed_documents(texts)
    assert len(vectors) == 40
    assert vectors[0] == [0.0, 0.0]
    assert np.allclose(vectors[1:], [0.6, 0.8])


def test_wrong_embedding_size_is_explained():
    wrong = embedder("ollama", lambda _: httpx.Response(200, json={"embeddings": [[1.0, 2.0, 3.0]]}))
    with pytest.raises(ModelUnavailable, match="EMBEDDING_DIMENSIONS"):
        wrong.embed_query("hello")


def test_embedder_health():
    assert embedder("ollama", lambda _: httpx.Response(200)).healthy()
    assert not embedder("openai", lambda _: httpx.Response(503)).healthy()


def test_reranker_returns_scores_in_the_order_given():
    """It sorts by length to save work, so the scores must be put back in place."""
    reranker = object.__new__(OnnxReranker)
    reranker.tokenizer = SimpleNamespace(
        encode_batch=lambda pairs: [
            SimpleNamespace(ids=[len(passage)], attention_mask=[1], type_ids=[0]) for _, passage in pairs
        ]
    )
    reranker.session = SimpleNamespace(run=lambda _, feed: [feed["input_ids"] / 10.0])
    reranker.inputs = {"input_ids", "attention_mask"}
    lengths = [30, 1, 12, 7, 25, 3, 18, 9, 2, 40]
    scores = reranker.score("question", ["x" * n for n in lengths])
    assert np.allclose(scores, 1 / (1 + np.exp(-np.array(lengths) / 10)))
    assert reranker.score("question", []) == []


def test_worker_loop_survives_errors_and_stops(monkeypatch):
    stop, rounds = threading.Event(), []

    def run_once():
        rounds.append(1)
        if len(rounds) == 1:
            raise RuntimeError("database went away")
        stop.set()
        return False

    monkeypatch.setattr(get_settings(), "worker_poll_seconds", 0.01)
    monkeypatch.setattr(worker, "run_once", run_once)
    thread = threading.Thread(target=worker.run, args=(stop,))
    thread.start()
    thread.join(timeout=20)
    assert not thread.is_alive()
    assert len(rounds) == 2
