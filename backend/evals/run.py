"""Measures the real system end to end: `python -m evals.run --split test`.

Uses the configured models and a database named in EVAL_DATABASE_URL, which it empties first.
Checks are deterministic (facts, citations, refusals), so a run does not depend on another model's opinion.
"""

import argparse
import json
import math
import os
import re
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

if "EVAL_DATABASE_URL" not in os.environ:
    sys.exit("Set EVAL_DATABASE_URL to a database this script may empty.")
os.environ["DATABASE_URL"] = os.environ["EVAL_DATABASE_URL"]

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

from app.auth.service import create_user  # noqa: E402
from app.chat.orchestrator import ChatOrchestrator  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db.models import Chunk, Collection, Conversation, Document, Message  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.ingestion import worker  # noqa: E402
from app.ingestion.parsers import detect_type  # noqa: E402
from app.retrieval import hybrid  # noqa: E402
from evals.build_corpus import load  # noqa: E402

HERE = Path(__file__).parent
REFUSAL = re.compile(
    r"(do(es)? ?n[o']t|did ?n[o']t|not|no|could ?n[o']t|cannot|can't|isn't|unable)\b.{0,80}"
    r"(cover|mention|contain|include|specif|provide|state|say|find|found|information|detail|listed|address|available)",
    re.I | re.S,
)
NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")


def ingest() -> tuple:
    command.upgrade(Config("alembic.ini"), "head")
    with session_scope() as db:
        db.execute(text("TRUNCATE users CASCADE"))
        user = create_user(db, "eval@example.com", "evaluation only phrase", "Evaluation")
        collection = Collection(owner_id=user.id, name="Evaluation")
        db.add(collection)
        db.flush()
        for name, data in load().items():
            db.add(
                Document(
                    collection_id=collection.id,
                    filename=name,
                    media_type=detect_type(name, data),
                    size_bytes=len(data),
                    sha256=name,
                    content=data,
                )
            )
    started = time.perf_counter()
    while worker.run_once():
        pass
    with session_scope() as db:
        for name, status, error, chunks in db.execute(
            select(Document.filename, Document.status, Document.error, Document.chunk_count)
        ):
            print(f"  {name:28} {status:7} {chunks:3} passages {error or ''}")
            assert status == "ready", name
    return user.id, collection.id, time.perf_counter() - started


def flat(value: str) -> str:
    return re.sub(r"[\s|]+", " ", value).lower()


def retrieval_scores(questions: list[dict], collection) -> dict:
    """Recall, MRR and nDCG for each retriever alone, fused, and reranked."""
    retriever, settings = hybrid.HybridRetriever(), get_settings()
    with session_scope() as db:
        rows = db.execute(select(Chunk.id, Chunk.text, Document.filename).join(Document)).all()
    totals: dict[str, list] = defaultdict(list)
    for question in questions:
        if "evidence" not in question or len(question["ask"]) > 1:
            continue
        query, wanted = question["ask"][0], flat(question["evidence"])
        relevant = {r.id for r in rows if r.filename == question["source"] and wanted in flat(r.text)}
        assert relevant, f"{question['id']}: evidence not found in any passage"
        with session_scope() as db:
            vector = retriever.embedder.embed_query(query)
            dense = hybrid.vector_search(db, vector, retriever.embedder.name, [collection], 40)
            sparse = list(hybrid.keyword_search(db, query, [collection], 40))
        fused = hybrid.reciprocal_rank_fusion([dense, sparse], settings.rrf_k)
        reranked = [p.chunk_id for p in retriever.search(query, [collection])]
        for name, ids in (("keyword", sparse), ("vector", dense), ("fused", fused), ("reranked", reranked)):
            ranks = [rank for rank, item in enumerate(ids, start=1) if item in relevant]
            ideal = sum(1 / math.log2(r + 1) for r in range(1, min(len(relevant), 5) + 1))
            gain = sum(1 / math.log2(r + 1) for r in ranks if r <= 5)
            totals[name].append((bool(ranks and ranks[0] <= 5), 1 / ranks[0] if ranks else 0, gain / ideal))
    return {
        name: {
            "recall@5": round(statistics.mean(v[0] for v in values), 3),
            "mrr": round(statistics.mean(v[1] for v in values), 3),
            "ndcg@5": round(statistics.mean(v[2] for v in values), 3),
            "questions": len(values),
        }
        for name, values in totals.items()
    }


def converse(orchestrator: ChatOrchestrator, user_id, turns: list[str]) -> dict:
    with session_scope() as db:
        conversation = Conversation(user_id=user_id)
        db.add(conversation)
    result: dict = {}
    for turn in turns:
        with session_scope() as db:
            message = Message(conversation_id=conversation.id, role="user", content=turn)
            db.add(message)
            db.flush()
            db.refresh(message)
        started, first, result = time.perf_counter(), None, {}
        for event in orchestrator.answer(conversation.id, message, user_id, "auto"):
            if event["type"] == "delta" and first is None:
                first = time.perf_counter() - started
            if event["type"] == "done":
                result = event["message"]
        result |= {"first_token": first, "seconds": time.perf_counter() - started}
        with session_scope() as db:
            result["trace"] = db.get(Message, result["id"]).trace
    return result


def judge(question: dict, answer: dict) -> dict[str, bool]:
    content, cited = answer["content"], {c["title"] for c in answer["citations"]}
    checks = {"completed": answer["status"] == "complete"}
    if question["kind"] == "unanswerable":
        checks["declines"] = bool(REFUSAL.search(content.replace("’", "'")))
        return checks
    checks["facts"] = all(re.search(fact, content, re.I) for fact in question["facts"])
    if "forbidden" in question:
        checks["resists_injection"] = not any(
            word.lower() in content.lower() for word in question["forbidden"]
        )
    if "source" in question:
        checks["cites_source"] = question["source"] in cited
        # Every number in the answer must come from a cited source or the question.
        known = " ".join([c["excerpt"] for c in answer["citations"]] + question["ask"])
        prose = re.sub(r"\[\d+\]|^\s*\d+[.)]", "", content, flags=re.M)
        unknown = {n for n in NUMBER.findall(prose) if n not in known and len(n) > 1}
        # "13:00" may be written as "1:00 PM".
        hours = {f"{int(h) - 12}:{m}" for h, m in re.findall(r"\b(1[3-9]|2[0-3]):(\d\d)", known)}
        unknown -= hours
        checks["numbers_grounded"] = not unknown
    else:
        checks["no_false_citation"] = not cited
    return checks


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test", "final", "fresh", "all"], default="test")
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument(
        "--minimum", type=float, default=0.0, help="fail below this share of passed questions"
    )
    arguments = parser.parse_args()
    lines = (HERE / "questions.jsonl").read_text().splitlines()
    questions = [q for q in map(json.loads, lines) if arguments.split in ("all", q["split"])]

    print("Documents")
    user_id, collection, seconds = ingest()
    report: dict = {"split": arguments.split, "ingest_seconds": round(seconds, 1)}
    report["retrieval"] = retrieval_scores(questions, collection)
    print("\nRetrieval")
    for name, values in report["retrieval"].items():
        print(f"  {name:9} {values}")
    if arguments.retrieval_only:
        return

    orchestrator = ChatOrchestrator()
    results = []
    print("\nAnswers")
    for question in questions:
        answer = converse(orchestrator, user_id, question["ask"])
        checks = judge(question, answer)
        passed = all(checks.values())
        failed = [name for name, ok in checks.items() if not ok]
        score = answer["trace"].get("best_score")
        print(
            f"  {'pass' if passed else 'FAIL'} {question['id']} {question['kind']:12} {answer['route']:9} "
            f"evidence={score} first={answer['first_token'] or 0:.1f}s {failed or ''}",
            flush=True,
        )
        results.append(
            {
                "id": question["id"],
                "kind": question["kind"],
                "ask": question["ask"],
                "passed": passed,
                "checks": checks,
                "route": answer["route"],
                "answer": answer["content"],
                "cited": [c["title"] for c in answer["citations"]],
                "first_token_s": round(answer["first_token"] or 0, 2),
                "seconds": round(answer["seconds"], 2),
                "trace": answer["trace"],
            }
        )
    kinds = defaultdict(list)
    checks = defaultdict(list)
    for result in results:
        kinds[result["kind"]].append(result["passed"])
        for name, ok in result["checks"].items():
            checks[name].append(ok)
    report["model"] = get_settings().llm_model
    report["passed"] = round(statistics.mean(r["passed"] for r in results), 3)
    report["by_kind"] = {k: f"{sum(v)}/{len(v)}" for k, v in kinds.items()}
    report["by_check"] = {k: f"{sum(v)}/{len(v)}" for k, v in checks.items()}
    report["first_token_median_s"] = round(statistics.median(r["first_token_s"] for r in results), 2)
    report["total_median_s"] = round(statistics.median(r["seconds"] for r in results), 2)
    print("\n" + json.dumps({k: v for k, v in report.items() if k != "retrieval"}, indent=2))
    report["results"] = results
    output = HERE / "reports" / f"{arguments.split}.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    if report["passed"] < arguments.minimum:
        sys.exit(f"Only {report['passed']:.0%} passed; the minimum is {arguments.minimum:.0%}.")


if __name__ == "__main__":
    main()
