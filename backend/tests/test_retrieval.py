import math
import uuid

import pytest

from app.db.session import session_scope
from app.retrieval.hybrid import (
    HybridRetriever,
    _join_overlap,
    accessible_collections,
    keyword_search,
    load_passages,
    reciprocal_rank_fusion,
    shares_code,
)


@pytest.fixture
def library(alice):
    alice.learn("cats.md", "# Cats\n\nCats sleep a lot. Cats purr. Cats like fish.")
    alice.learn(
        "dogs.md", "# Dogs\n\nDogs bark and like walks. One cat lives with them, in a house with a garden."
    )
    alice.learn("codes.md", "# Errors\n\nError E-4012 means the paper tray is empty. Refill the tray.")
    return alice


def collections(person):
    with session_scope() as db:
        return accessible_collections(db, person.id)


def keyword_titles(person, query):
    with session_scope() as db:
        return [p.title for p in load_passages(db, list(keyword_search(db, query, collections(person), 10)))]


def test_fusion_matches_the_published_formula():
    a, b, c = (uuid.UUID(int=n) for n in (1, 2, 3))
    assert reciprocal_rank_fusion([[a, b], [b, c]], k=60) == [b, a, c]
    assert math.isclose(1 / 61 + 1 / 62, 0.0325, abs_tol=1e-4)


def test_keyword_search_finds_any_term_and_ranks_by_frequency(library):
    """The original required every word to match, so longer questions found nothing."""
    assert keyword_titles(library, "Why do cats purr so loudly at midnight?") == ["cats.md", "dogs.md"]


def test_rare_terms_outweigh_common_ones(library):
    assert keyword_titles(library, "like E-4012")[0] == "codes.md"


@pytest.mark.parametrize(
    "query", ["", "the of and", "'; DROP TABLE chunks; --", "a\\b 'c' & | ! ( :*", "\x01"]
)
def test_odd_queries_are_harmless(library, query):
    keyword_titles(library, query)
    assert HybridRetriever().search(query or " ", collections(library)) is not None


def test_bm25_agrees_with_a_direct_calculation(library):
    """Checks the SQL against the textbook formula for a one-word query."""
    from sqlalchemy import select

    from app.db.models import Chunk
    from app.retrieval.hybrid import _BM25

    with session_scope() as db:
        rows = db.scalars(select(Chunk)).all()
        params = {"config": "english", "query": "cats", "collections": collections(library)}
        got = {r.id: r.score for r in db.execute(_BM25, params | {"k1": 1.2, "b": 0.75, "limit": 10})}
        average = sum(r.token_count for r in rows) / len(rows)
        idf = math.log(1 + (len(rows) - 2 + 0.5) / (2 + 0.5))
        for row in rows:
            tf = sum(word.strip(".,#").lower() in ("cat", "cats") for word in row.search_text.split())
            if tf:
                norm = 1.2 * (1 - 0.75 + 0.75 * row.token_count / average)
                assert got[row.id] == pytest.approx(idf * tf * 2.2 / (tf + norm), rel=1e-6)
        assert len(got) == 2


def test_both_retrievers_contribute(library):
    found = HybridRetriever().search("What does error E-4012 mean?", collections(library))
    assert found[0].title == "codes.md"
    assert found[0].score > found[-1].score


def test_no_collections_means_no_results(library):
    assert HybridRetriever().search("cats", []) == []


def test_neighbours_join_without_repeating():
    assert _join_overlap("1\n2\n3", "3\n4") == "1\n2\n3\n4"
    assert _join_overlap("1\n2", "3") == "1\n2\n3"


def test_coverage_counts_rare_words_and_ignores_bare_numbers(library):
    def coverage(query):
        with session_scope() as db:
            return max(keyword_search(db, query, collections(library), 10).values(), default=0.0)

    assert coverage("What is E-4012?") == pytest.approx(1)
    assert coverage("Does the tray contain plutonium, uranium or caesium?") < 0.5
    assert coverage("4012 + 4012") == 0


@pytest.mark.parametrize(
    ("query", "expected"),
    [("screen says e-4012", True), ("What about E-401?", False), ("open at 3pm on the 25th?", False)],
)
def test_shared_codes(library, query, expected):
    with session_scope() as db:
        found = load_passages(db, list(keyword_search(db, "E-4012", collections(library), 1)))
    assert shares_code(query, found[0]) is expected
