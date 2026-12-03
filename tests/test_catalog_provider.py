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


def test_offer_lookup_requires_explicit_budget_and_region(monkeypatch):
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_OFFERS", "true")
    monkeypatch.delenv("MARKETRADAR_PARSERDATA_REGION", raising=False)
    monkeypatch.delenv("MARKETRADAR_PARSERDATA_MAX_OFFER_LINKS", raising=False)
    assert provider.delivery_lookup_config() is None
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_REGION", "213")
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_MAX_OFFER_LINKS", "12")
    assert provider.delivery_lookup_config() == (213, 12)
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_OFFERS", "false")
    assert provider.delivery_lookup_config() is None


def test_regional_offer_price_and_date_remain_paired():
    original = provider.normalize_card("wb", {
        "link": "https://www.wildberries.ru/catalog/123456/detail.aspx",
        "title": "Acme AX1", "price": 60})
    group = {"domain": "wildberries.ru", "region": 213,
             "link": original["url"], "status": "OK", "data": {"title": "Acme AX1"},
             "offers": [{"shop": "A", "price": 49, "card_price": 39, "delivery_date": "2026-12-10"},
                        {"shop": "B", "price": 89, "delivery_date": "2026-12-05"},
                        {"shop": "C", "price": 29}]}
    rows = provider.normalize_offer_group("wb", group, 213, original, date(2026, 12, 3))
    assert [(r["seller"], r["price"], r["delivery_days"]) for r in rows] == [
        ("A", 49, 7), ("B", 89, 2)]
    assert rows[0]["card_price"] == 39
    assert rows[0]["listing_price"] == 60
    assert provider.normalize_offer_group("wb", group, 2, original) == []
    assert provider.normalize_offer_group("wb", {**group, "data": {"out_of_stock": True}},
                                          213, original) == []


def test_offer_api_pages_and_one_submission():
    original = provider.normalize_card("wb", {
        "link": "https://www.wildberries.ru/catalog/123456/detail.aspx",
        "title": "Acme AX1", "price": 49})
    calls = []
    def handler(request):
        calls.append((request.method, request.url.path, request.url.params.get("page")))
        if request.method == "POST":
            import json
            assert json.loads(request.content) == {
                "products": [{"link": original["url"]}], "regions": [213]}
            return httpx.Response(200, json={"task_id": 8})
        page = request.url.params.get("page")
        return httpx.Response(200, json={"status": "OK", "next": "page2" if page == "1" else None,
            "results": [{"domain": "wildberries.ru", "region": 213, "link": original["url"],
                         "status": "OK", "data": {"title": "Acme AX1"},
                         "offers": [{"price": 49 if page == "1" else 45, "delivery_date": "завтра"}]}]})
    async def run():
        audit = {}
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            rows = await provider.provider_delivery_rows(client, {"state": "running"}, "wb",
                                                         [original], 213, audit)
        assert [x["price"] for x in rows] == [49, 45]
        assert audit["offer_pages"] == 2
    asyncio.run(run())
    assert calls == [("POST", "/api/v2/offers/", None), ("GET", "/api/v2/offers/8", "1"),
                     ("GET", "/api/v2/offers/8", "2")]


def test_merge_keeps_regional_timely_offer_when_late_seller_cheaper():
    from server.mobile_cloud import merge_market_offers
    common = {"market_id": "wb", "url": "https://www.wildberries.ru/catalog/123456/detail.aspx",
              "provider_region": 213, "source": "catalog_provider", "verified_detail": False}
    timely = {**common, "seller": "A", "price": 89, "delivery_days": 2}
    other = {**common, "seller": "B", "price": 100, "delivery_days": 1}
    late = {**common, "seller": "C", "price": 49, "delivery_days": 7}
    job = {"offers": [timely, other, late], "policy": {"max_days": 3}}
    merge_market_offers(job, "wb")
    assert {(x["seller"], x["price"], x["delivery_days"]) for x in job["offers"]} == {
        ("A", 89, 2), ("C", 49, 7)}


def test_merge_does_not_replace_regional_evidence_with_unscoped_listing():
    from server.mobile_cloud import merge_market_offers
    common = {"market_id": "ym", "url": "https://market.yandex.ru/product--a/123456",
              "price": 100, "delivery_days": 2}
    job = {"offers": [{**common, "provider_region": 213, "seller": "A"},
                      {**common, "verified_detail": True}],
           "policy": {"max_days": 3}}
    merge_market_offers(job, "ym")
    assert len(job["offers"]) == 2
    assert any(o.get("provider_region") == 213 for o in job["offers"])


def test_first_regional_offer_survives_later_page_failure(monkeypatch):
    monkeypatch.setenv("MARKETRADAR_CATALOG_PROVIDER", "parserdata")
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_TOKEN", "test-only")
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_OFFERS", "true")
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_REGION", "213")
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_MAX_OFFER_LINKS", "3")
    url = "https://www.wildberries.ru/catalog/123456/detail.aspx"
    published = []
    job = {"state": "running", "query": "Acme AX1", "offers": [], "_observed_catalog": {},
           "policy": {"max_days": 3}}
    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"task_id": 8})
        if "/cards/" in request.url.path:
            return httpx.Response(200, json={"status": "OK", "results": [
                {"domain": "wildberries.ru", "status": "OK", "cards": [
                    {"link": url, "title": "Acme AX1", "price": 60}]}]})
        if request.url.params.get("page") == "1":
            return httpx.Response(200, json={"status": "OK", "next": "page2", "results": [
                {"domain": "wildberries.ru", "region": 213, "link": url,
                 "status": "OK", "data": {"title": "Acme AX1"},
                 "offers": [{"price": 49, "delivery_date": "завтра", "quantity": 1},
                            {"price": 1, "delivery_date": "завтра", "quantity": 0}]}]})
        published.extend(job["offers"])
        return httpx.Response(500)
    client = httpx.AsyncClient
    monkeypatch.setattr(provider.httpx, "AsyncClient",
                        lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs))
    state = {}
    asyncio.run(provider.run_catalog_provider(job, state, "wb"))
    assert len(published) == 1
    assert published[0]["price"] == 49
    assert job["offers"] == published
    assert state["state"] == "partial"
    assert state["failure_type"] == "HTTPStatusError"


def test_parallel_provider_survives_blocked_browser_and_public_catalog(monkeypatch):
    from server import mobile_cloud as m, retail_fast as r
    monkeypatch.setenv("MARKETRADAR_CATALOG_PROVIDER", "parserdata")
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_TOKEN", "test-only")
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_OFFERS", "true")
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_REGION", "213")
    monkeypatch.setenv("MARKETRADAR_PARSERDATA_MAX_OFFER_LINKS", "3")
    attempted = set()
    url = "https://www.wildberries.ru/catalog/123456/detail.aspx"
    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"task_id": 8})
        if "/cards/" in request.url.path:
            attempted.add("provider_cards")
            return httpx.Response(200, json={"status": "OK", "results": [
                {"domain": "wildberries.ru", "status": "OK", "cards": [
                    {"link": url, "title": "Acme AX1", "price": 60}]}]})
        attempted.add("provider_offers")
        return httpx.Response(200, json={"status": "OK", "results": [
            {"domain": "wildberries.ru", "region": 213, "link": url,
             "status": "OK", "data": {"title": "Acme AX1"},
             "offers": [{"shop": "A", "price": 89, "delivery_date": "завтра"},
                        {"shop": "B", "price": 49, "delivery_date": "через 7 дней"}]}]})
    client = httpx.AsyncClient
    monkeypatch.setattr(provider.httpx, "AsyncClient",
                        lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs))
    async def public(job, state, shop, exact_product):
        attempted.add("public")
        state.update(state="blocked")
    async def browser(job, shop):
        attempted.add("browser")
        job["markets"][shop].update(state="blocked")
    monkeypatch.setattr(r, "run_public_catalog", public)
    monkeypatch.setattr(m, "run_deep_market", browser)
    monkeypatch.setattr(m, "selection_search", lambda job: False)
    job = {"state": "running", "query": "Acme AX1", "offers": [], "errors": [],
           "markets": {"wb": {"state": "pending"}}, "_observed_catalog": {},
           "policy": {"max_days": 3, "allow_late": True, "discount_percent": 20}}
    asyncio.run(m.run_parallel_retail(job, "wb", None))
    assert attempted == {"provider_cards", "provider_offers", "public", "browser"}
    assert {(o["price"], o["delivery_days"]) for o in job["offers"]} == {(89, 1), (49, 7)}
    assert all(not o["verified_detail"] for o in job["offers"])
    state = job["markets"]["wb"]
    assert state["state"] == "partial"
    assert state["audit"]["engine_states"] == {
        "fast": "blocked", "deep": "blocked", "provider": "partial"}
    assert not state["coverage_complete"]
