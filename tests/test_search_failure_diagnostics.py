import asyncio
import logging

from server import mobile_cloud as m


def test_browser_start_failure_is_diagnostic(monkeypatch, caplog):
    async def fail(job, market):
        raise RuntimeError("controlled startup failure")

    monkeypatch.setattr(m, "acquire_retail_browser", fail)
    job = {"id": "test", "query": "Acme AX1", "state": "running",
           "policy": {"search_mode": "deep"}, "markets": {"wb": {}},
           "offers": [], "errors": []}
    with caplog.at_level(logging.ERROR, logger=m.__name__):
        asyncio.run(m.run_deep_market(job, "wb"))
    state = job["markets"]["wb"]
    assert state["state"] == "error"
    assert state["failure_type"] == "RuntimeError"
    assert state["failure_stage"] == "browser_start"
    assert state["coverage_complete"] is False
    assert "controlled startup failure" in caplog.text
    assert "controlled startup failure" not in str(state)
