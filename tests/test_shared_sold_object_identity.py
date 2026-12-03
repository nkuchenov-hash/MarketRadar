import pytest

from server import mobile_cloud as m, semantic_identity as nli


# Deliberately strong positive NLI scores cannot override a structural conflict.
MATCH_SCORES = (.95, .02, .03, .94, .03, .03)


@pytest.mark.parametrize(("query", "title"), [
    ("Яндекс Станция Мини 3 Про", "Зарядка для Яндекс Станции Мини 3 Про YNDX-00059"),
    ("Acme AX1", "Док-станция для Acme AX1"),
    ("Canon EOS R50", "Ремень для Canon EOS R50"),
    ("Bosch GSR 12", "Кейс для Bosch GSR 12"),
    ("Sony WH 1000XM5", "Амбушюры для Sony WH 1000XM5"),
    ("Brother HL 1223", "Toner for Brother HL 1223"),
])
def test_shared_rejection(query, title):
    assert m.sold_object_relation_conflict(query, title)
    assert not m.exact_product(query, title)
    assert m.retail_identity_evidence(query, title) == "conflict"
    assert nli._decide(query, {"title": title}, MATCH_SCORES) == "reject"


@pytest.mark.parametrize(("query", "title"), [
    ("Canon EOS R50", "Камера Canon EOS R50 с ремнем"),
    ("Acme AX1", "Acme AX1 для дома"),
    ("Ремень для Canon EOS R50", "Ремень для Canon EOS R50"),
    ("Фильтр для Acme AX1", "Фильтр для Acme AX1"),
    ("Sony WH 1000XM5", "Sony WH 1000XM5 с чехлом"),
])
def test_requested_object_is_not_rejected_by_relation(query, title):
    assert not m.sold_object_relation_conflict(query, title)


def test_user_requests_accessory():
    query = "Зарядка для Яндекс Станции Мини 3 Про"
    assert m.exact_product(query, query)
    assert nli._decide(query, {"title": query}, MATCH_SCORES) == "match"
