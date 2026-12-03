"""Regression tests for completion by exhaustion rather than elapsed time."""
import asyncio

from server import mobile_cloud as m


def test_auto_model_followups_ignore_previous_global_budget(monkeypatch):
    attempted = []

    async def initial(shop):
        job["markets"][shop].update(state="complete", audit={"deep": {"scanned": 2}})

    async def compare(job, targets):
        attempted.extend(targets)

    targets = [("ozon", "Acme AX1", "ax1"), ("ozon", "Acme AX2", "ax2")]
    monkeypatch.setattr(m, "selection_search", lambda job: True)
    monkeypatch.setattr(m, "selection_model_targets", lambda job: targets)
    monkeypatch.setattr(m, "compare_discovered_model", compare)
    job = {
        "query": "Acme", "shops": ["ozon"], "state": "running",
        "policy": {"search_mode": "auto"}, "markets": {"ozon": {}},
        "offers": [], "errors": [], "timings": {"automatic_budget_seconds": 0},
    }

    asyncio.run(m.coordinate_market_searches(job, initial))
    assert attempted == targets
    assert job["timings"]["model_lookups_scheduled"] == 2
    assert job["timings"]["model_lookups_deferred"] == 0


def test_auto_job_does_not_wrap_coordinator_in_global_timeout(monkeypatch):
    called = []

    async def interpret(query):
        return query, "test"

    async def coordinate(job, initial_search, corrected_search=None):
        called.append(job["query"])

    async def resource_sample(resources):
        await asyncio.Event().wait()

    original_wait_for = asyncio.wait_for

    async def reject_global_timeout(awaitable, timeout):
        if getattr(awaitable, "__name__", "") == "coordinate":
            awaitable.close()
            raise AssertionError("Coordinator must not have a global timeout")
        return await original_wait_for(awaitable, timeout)

    monkeypatch.setattr(m, "interpret_query", interpret)
    monkeypatch.setattr(m, "coordinate_market_searches", coordinate)
    monkeypatch.setattr(m, "resource_snapshot", lambda: {})
    monkeypatch.setattr(m, "update_resource_audit", lambda *args: None)
    monkeypatch.setattr(m, "sample_job_resources", resource_sample)
    monkeypatch.setattr(m.asyncio, "wait_for", reject_global_timeout)
    job = {"id": "no-deadline-test", "query": "Acme AX1", "state": "running",
           "policy": {"search_mode": "auto"}, "shops": [], "markets": {},
           "offers": [], "errors": []}

    async def run():
        monkeypatch.setattr(m, "JOB_LIMIT", asyncio.Semaphore(1))
        await m.run_job(job)

    asyncio.run(run())
    assert called == ["Acme AX1"]
    assert job["state"] == "finished"
    assert not job["errors"]
    assert "automatic_budget_seconds" not in job["timings"]
