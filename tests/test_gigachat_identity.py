import asyncio
import json
import httpx
import pytest
from server import gigachat_identity as gi


def response(request, verdicts=None):
    body=json.loads(request.content)
    assert request.url==httpx.URL(gi.URL)
    assert body["model"]==gi.MODELS[0]
    assert body["max_tokens"]==gi.OUTPUT_CAP
    data=json.loads(body["messages"][1]["content"])
    assert all(set(row)=={"id","query","title","context"} for row in data)
    assert "secret" not in body["messages"][1]["content"]
    if verdicts is None:
        verdicts=[{"id":i,"verdict":"match"} for i in reversed(range(len(data)))]
    return httpx.Response(200,json={"model":gi.MODELS[0],"usage":{"total_tokens":100},
         "choices":[{"finish_reason":"stop","message":{"content":json.dumps({"decisions":verdicts})}}]})


def test_batches_cache_and_evidence_changes():
    requests=[]
    def handler(req):
        requests.append(req)
        return response(req)
    async def run():
        model=gi.PersonalIdentity("secret",transport=httpx.MockTransport(handler))
        cards=[{"title":"Test "+str(i),"context":"public","cookie":"secret"} for i in range(10)]
        assert await model.assess("test",cards)==["match"]*10
        assert len(requests)==2
        assert await model.assess("test",cards)==["match"]*10
        assert len(requests)==2
        cards[0]["context"]="changed"
        assert await model.assess("test",cards)==["match"]*10
        assert len(requests)==3
        assert model.usage()["reported_tokens"]==300
    asyncio.run(run())


@pytest.mark.parametrize("bad",[
    [],
    [{"id":0,"verdict":"match"},{"id":0,"verdict":"reject"}],
    [{"id":0,"verdict":"match"},{"id":2,"verdict":"reject"}],
    [{"id":0,"verdict":"match"},{"id":1,"verdict":"unknown"}],
])
def test_bad_decisions_not_promoted(bad):
    async def run():
        model=gi.PersonalIdentity("secret",transport=httpx.MockTransport(lambda req:response(req,bad)))
        with pytest.raises(gi.IdentityUnavailable):
            await model.assess("test",[{"title":"a"},{"title":"b"}])
    asyncio.run(run())


def test_throttling_no_paid_fallback_and_no_retry(monkeypatch):
    calls=[]
    def handler(req):
        calls.append(req)
        return httpx.Response(429)
    async def run():
        model=gi.PersonalIdentity("secret",transport=httpx.MockTransport(handler))
        with pytest.raises(gi.IdentityUnavailable,match="429"):
            await model.assess("test",[{"title":"a"}])
        assert len(calls)==1
        monkeypatch.setattr(gi,"DAILY_CALLS",1)
        with pytest.raises(gi.IdentityUnavailable,match="budget"):
            await model.assess("test",[{"title":"b"}])
        assert len(calls)==1
    asyncio.run(run())


def test_identity_opt_in_dispatches_without_local_model(monkeypatch):
    from server import semantic_identity
    monkeypatch.setenv("MARKETRADAR_GIGACHAT_PERSONAL_TEST","true")
    async def cloud(q,cards):return ["reject","unclear"]
    monkeypatch.setattr(gi,"assess",cloud)
    monkeypatch.setattr(semantic_identity,"_scores",lambda *a:pytest.fail("Local fallback used"))
    async def run():
        token=gi.PERSONAL_JOB.set(True)
        try:
            assert await semantic_identity.assess("test",[{},{}])==["reject","unclear"]
        finally:
            gi.PERSONAL_JOB.reset(token)
    asyncio.run(run())


@pytest.mark.parametrize("returned,accepted",[
    ("GigaChat-4-37B-A4B:4.0.20.11",True),
    ("GigaChat-4-708B-A41B:4.0.20.11",False),
    ("GigaChat-4-37B-A4B:unverified",False),
])
def test_versioned_model_identity(returned,accepted):
    def handler(req):
        body=response(req).json()
        body["model"]=returned
        return httpx.Response(200,json=body)
    async def run():
        model=gi.PersonalIdentity("secret",transport=httpx.MockTransport(handler))
        if accepted:
            assert await model.assess("test",[{"title":"a"}])==["match"]
        else:
            with pytest.raises(gi.IdentityUnavailable,match="Unexpected response model"):
                await model.assess("test",[{"title":"a"}])
    asyncio.run(run())


def test_public_requests_cannot_activate_personal_key(monkeypatch):
    from server import semantic_identity
    monkeypatch.setenv("MARKETRADAR_GIGACHAT_PERSONAL_TEST","true")
    async def cloud(*args):pytest.fail("Personal key used for public request")
    monkeypatch.setattr(gi,"assess",cloud)
    monkeypatch.setattr(semantic_identity,"_scores",lambda q,cards:[(0,0,0,0,0,0)]*len(cards))
    monkeypatch.setattr(semantic_identity,"_decide",lambda *a:"unclear")
    assert asyncio.run(semantic_identity.assess("test",[{}]))==["unclear"]

def test_personal_context_isolated_from_other_tasks(monkeypatch):
    monkeypatch.setenv("MARKETRADAR_GIGACHAT_PERSONAL_TEST","true")
    async def run():
        async def private():
            token=gi.PERSONAL_JOB.set(True)
            try:
                await asyncio.sleep(0)
                return gi.active()
            finally:
                gi.PERSONAL_JOB.reset(token)
        async def public():
            await asyncio.sleep(0)
            return gi.active()
        assert await asyncio.gather(private(),public())==[True,False]
        assert not gi.active()
    asyncio.run(run())


def test_file_credentials_read_without_environment_secret(tmp_path,monkeypatch):
    monkeypatch.delenv("GIGACHAT_CREDENTIALS",raising=False)
    path=tmp_path/"credentials"
    monkeypatch.setenv("MARKETRADAR_GIGACHAT_KEY_FILE",str(path))
    assert not gi.key_ready()
    path.write_text("")
    assert not gi.key_ready()
    path.write_text("test-only-value")
    assert gi.key_ready()
    assert gi._credential()=="test-only-value"
    path.write_text("bad\nvalue")
    assert not gi.key_ready()
