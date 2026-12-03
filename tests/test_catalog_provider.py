import asyncio
from datetime import date
import httpx

from server import catalog_provider as provider


def test_paid_provider_is_explicitly_enabled(monkeypatch):
    monkeypatch.delenv("MARKETRADAR_CATALOG_PROVIDER", raising=False)
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_TOKEN", "test-only")
    assert not provider.enabled("wb")
    monkeypatch.setenv("MARKETRADAR_CATALOG_PROVIDER", "parserdata")
    assert provider.enabled("wb")
    assert provider.enabled("ym")
    assert not provider.enabled("ozon")
    monkeypatch.delenv("MARKETRADAR_PARSERDATA_TOKEN")
    assert not provider.enabled("wb")


def test_provider_card_preserves_unknown_delivery_and_regular_price():
    raw = {"link": "https://www.wildberries.ru/catalog/123456/detail.aspx",
           "title": "Acme AX1", "price": 49, "card_price": 29}
    card = provider.normalize_card("wb", raw, date(2026, 12, 3))
    assert card["price"] == 49
    assert card["delivery_days"] is None
    assert card["source"] == "catalog_provider"
    assert provider.normalize_card("ym", raw) is None
    assert provider.normalize_card("wb", {**raw, "price": -49}) is None
    assert provider.normalize_card("wb", {**raw, "delivery_date": "2026-12-05"},
                                   date(2026, 12, 3))["delivery_days"] == 2
    assert provider.normalize_card("wb", {**raw, "delivery_date": "2026-12-02"},
                                   date(2026, 12, 3))["delivery_days"] is None


def test_provider_results_do_not_invent_delivery_or_detail_confirmation(monkeypatch):
    monkeypatch.setenv("MARKETRADAR_CATALOG_PROVIDER", "parserdata")
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_TOKEN", "test-only")
    calls = []
    def handler(request):
        calls.append(request.method)
        assert request.headers["Authorization"] == "Token test-only"
        if request.method == "POST":
            return httpx.Response(200, json={"task_id": 7})
        return httpx.Response(200, json={"status": "OK", "next": None, "results": [
            {"domain": "wildberries.ru", "status": "OK", "cards": [
                {"link": "https://www.wildberries.ru/catalog/123456/detail.aspx",
                 "title": "Acme AX1", "price": 49, "delivery_date": "завтра"},
                {"link": "https://www.wildberries.ru/catalog/123457/detail.aspx",
                 "title": "Acme AX1", "price": 29},
                {"link": "https://www.wildberries.ru/catalog/123458/detail.aspx",
                 "title": "Чехол для Acme AX1", "price": 10, "delivery_date": "завтра"}
            ]}]})
    client = httpx.AsyncClient
    monkeypatch.setattr(provider.httpx, "AsyncClient",
                        lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs))
    job = {"state": "running", "query": "Acme AX1", "offers": [], "_observed_catalog": {},
           "policy": {"max_days": 3}}
    state = {}
    asyncio.run(provider.run_catalog_provider(job, state, "wb"))
    assert calls == ["POST", "GET"]
    assert state["candidates"] == 3
    assert state["coverage_complete"] is False
    assert len(job["_observed_catalog"]) == 3
    assert len(job["offers"]) == 1
    assert job["offers"][0]["price"] == 49
    assert job["offers"][0]["verified_detail"] is False
    assert job["offers"][0]["identity_verified_ai"] is False
