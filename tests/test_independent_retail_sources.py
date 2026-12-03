import asyncio

from server import mobile_cloud as m, retail_fast as r


def test_public_catalog_survives_failed_specialist_and_browser(monkeypatch):
    attempted = set()
    offer = {
        "market_id": "ym", "title": "Acme AX1", "price": 1200,
        "url": "https://market.yandex.ru/card/acme-ax1/123456789",
        "delivery_days": 1, "verified_detail": False,
    }

    async def specialist(job, state, shop, exact_product, endpoint):
        attempted.add("specialist")
        state.update(state="error", failure_type="HTTPStatusError")
        state["audit"] = {"source": "specialist"}

    async def public(job, state, shop, exact_product):
        attempted.add("public")
        job["offers"].append(dict(offer))
        state.update(state="partial", candidates=1, audit={"source": "public_catalog"})

    async def browser(job, shop):
        attempted.add("browser")
        job["markets"][shop].update(state="blocked")

    monkeypatch.setattr(r, "run_specialist", specialist)
    monkeypatch.setattr(r, "run_public_catalog", public)
    monkeypatch.setattr(m, "run_deep_market", browser)
    monkeypatch.setattr(m, "selection_search", lambda job: False)
    job = {"query": "Acme AX1", "state": "running", "offers": [], "errors": [],
           "policy": {"max_days": 3, "search_mode": "auto"},
           "markets": {"ym": {"state": "pending"}}}
    asyncio.run(m.run_parallel_retail(job, "ym", "http://example.invalid"))
    assert attempted == {"specialist", "public", "browser"}
    assert len(job["offers"]) == 1
    assert job["offers"][0]["price"] == 1200
    assert not job["offers"][0]["verified_detail"]
    state = job["markets"]["ym"]
    assert state["state"] == "partial"
    assert state["audit"]["engine_states"] == {
        "fast": "error", "deep": "blocked", "public": "partial",
    }
    assert state["audit"]["public"]["source"] == "public_catalog"
    assert not state["coverage_complete"]
