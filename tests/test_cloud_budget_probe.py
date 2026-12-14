from decimal import Decimal
import httpx
import pytest
from research.cloud_budget_probe import test_model as run_probe

def test_budget_blocks_before_http():
    def handler(request):
        pytest.fail("HTTP request must not be sent")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError,match="budget"):
            run_probe(client,"fake","openai/gpt-oss-120b",
                      Decimal("10"),Decimal("40"),Decimal("0.001"))

def test_api_error_does_not_retry():
    calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(429)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError,match="429"):
            run_probe(client,"fake","openai/gpt-oss-120b",
                      Decimal("10"),Decimal("40"),Decimal("2"))
    assert len(calls)==1

def test_missing_usage_stops_immediately():
    calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(200,json={"model":"openai/gpt-oss-120b"})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError,match="usage"):
            run_probe(client,"fake","openai/gpt-oss-120b",
                      Decimal("10"),Decimal("40"),Decimal("2"))
    assert len(calls)==1

def test_model_switch_stops_immediately():
    calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(200,json={"model":"unexpected"})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError,match="model"):
            run_probe(client,"fake","openai/gpt-oss-120b",
                      Decimal("10"),Decimal("40"),Decimal("2"))
    assert len(calls)==1

def test_all_batches_are_charged_and_bounded():
    import json
    calls=[]
    def handler(request):
        body=json.loads(request.content)
        assert body["max_tokens"]==512
        assert body["model"]=="openai/gpt-oss-120b"
        assert not body.get("tools")
        calls.append(request)
        n=len(json.loads(body["messages"][1]["content"]))
        return httpx.Response(200,json={"model":body["model"],
               "usage":{"prompt_tokens":1000,"completion_tokens":100,"total_tokens":1100},
               "choices":[{"message":{"content":json.dumps({"matches":[True]*n})}}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        spent,reserved=run_probe(client,"fake","openai/gpt-oss-120b",
                      Decimal("10"),Decimal("40"),Decimal("2"))
    assert len(calls)==5
    assert spent==Decimal("0.07")
    assert spent<=reserved<=2
