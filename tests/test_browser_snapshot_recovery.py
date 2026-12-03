import asyncio
from unittest.mock import AsyncMock

import pytest

from server.mobile_cloud import snapshot_with_recovery


@pytest.mark.parametrize("failure_state", ["error", "timeout"])
def test_transient_snapshot_recovers(failure_state):
    first = {"state": failure_state, "links": [], "audit": {
        "failure_stage": "browser_snapshot", "failure_type": "TimeoutError",
        "blocked_statuses": []}}
    second = {"state": "ok", "links": [{"url": "https://example.test/item"}],
              "audit": {"unique_products": 1}}
    engine = AsyncMock()
    engine.snapshot.side_effect = [first, second]
    result = asyncio.run(snapshot_with_recovery(engine, "test-url", {"state": "running"}))
    assert engine.snapshot.await_count == 2
    assert result["links"] == second["links"]
    assert result["audit"]["initial_snapshot_failure"] == first["audit"]


@pytest.mark.parametrize(("state", "links", "blocked", "stage", "job_state"), [
    ("blocked", [], [403], "browser_snapshot", "running"),
    ("error", [], [429], "browser_snapshot", "running"),
    ("error", [{"url": "test"}], [], "browser_snapshot", "running"),
    ("error", [], [], "browser_snapshot", "cancelled"),
    ("error", [], [], "other", "running"),
    ("ok", [], [], "browser_snapshot", "running"),
])
def test_no_retry_when_not_transient_empty_snapshot(state, links, blocked, stage, job_state):
    first = {"state": state, "links": links,
             "audit": {"failure_stage": stage, "blocked_statuses": blocked}}
    engine = AsyncMock()
    engine.snapshot.return_value = first
    result = asyncio.run(snapshot_with_recovery(engine, "test-url", {"state": job_state}))
    assert result == first
    assert engine.snapshot.await_count == 1


def test_live_workflow_python_script_compiles():
    import ast
    from pathlib import Path
    from textwrap import dedent

    workflow = (Path(__file__).resolve().parents[1] /
                ".github/workflows/wb-live-semantic.yml").read_text(encoding="utf-8")
    script = workflow.split("<<'PY'", 1)[1].split("\n          PY", 1)[0]
    ast.parse(dedent(script))
