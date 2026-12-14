"""Cross-category tests of the semantic evidence gate, without model/network I/O."""
import pytest
from server import mobile_cloud, semantic_identity


@pytest.mark.parametrize("query", [
    "Acme R37 500 мл",
    "Northline M14 дрель",
    "Optima Z7 картридж",
    "Atlas A19 фильтр",
])
def test_literal_title_cannot_override_conflicting_context(monkeypatch, query):
    monkeypatch.setattr(mobile_cloud, "exact_product", lambda q, t: True)
    card = {"title": query, "context": "Продается другой товар"}
    assert semantic_identity._decide(
        query, card, (.80, .05, .05, .10, .80, .05)
    ) == "unclear"


@pytest.mark.parametrize("query", ["Acme R37", "Northline M14", "Optima Z7"])
def test_explicit_exclusion_rejects_even_positive_scores(monkeypatch, query):
    monkeypatch.setattr(mobile_cloud, "exact_product", lambda q, t: True)
    card = {"title": query, "context": f"{query} не входит в комплект"}
    assert semantic_identity._decide(
        query, card, (.80, .05, .05, .80, .05, .05)
    ) == "reject"


@pytest.mark.parametrize("query", ["Acme R37", "Northline M14", "Optima Z7"])
def test_consistent_evidence_accepts_unknown_model(monkeypatch, query):
    monkeypatch.setattr(mobile_cloud, "exact_product", lambda q, t: True)
    card = {"title": query, "context": "Полная комплектация"}
    assert semantic_identity._decide(
        query, card, (.80, .05, .05, .75, .05, .05)
    ) == "match"


def test_ambiguous_evidence_is_not_confirmed(monkeypatch):
    monkeypatch.setattr(mobile_cloud, "exact_product", lambda q, t: True)
    assert semantic_identity._decide(
        "Atlas A19", {"title": "Atlas A19"}, (.10, .10, .10, .10, .10, .10)
    ) == "unclear"


def test_structural_model_mismatch_cannot_be_overridden(monkeypatch):
    monkeypatch.setattr(mobile_cloud, "exact_product", lambda q, t: False)
    assert semantic_identity._decide(
        "Atlas A19", {"title": "Atlas A20"}, (.80, .05, .05, .80, .05, .05)
    ) == "reject"
