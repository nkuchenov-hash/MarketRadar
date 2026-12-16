import asyncio
from server import publication_identity as gate

class FakeModel:
    def __init__(self):
        self.rows=[]
    async def classify(self,rows):
        self.rows.extend(rows)
        return ["reject" if "contradiction" in c["context"] else
                "unclear" if "unknown" in c["title"] else "match" for _,c in rows]

def sample():
    offers=[{"market_id":s,"url":s,"title":"Test "+s,"price":i+1,"verified_detail":True}
            for i,s in enumerate(("ozon","wb","ym"))]
    return {"query":"corrected query","original_query":"original query","offers":offers,
            "markets":{o["market_id"]:{"state":"complete","coverage_complete":True} for o in offers},
            "_observed_catalog":{("wb","wb"):{"title":"Test wb","_identity_context":"contradiction"}},
            "state":"running"}

def test_every_market_checked_and_original_intent_preserved(monkeypatch):
    model=FakeModel()
    monkeypatch.setattr(gate.gigachat_identity,"_instance",lambda:model)
    job=sample()
    assert gate.visible(job)==[]
    assert asyncio.run(gate.refresh(job))
    assert {o["market_id"] for o in gate.visible(job)}=={"ozon","ym"}
    assert all(q=="original query" for q,_ in model.rows)
    assert all(set(c)=={"title","context"} for _,c in model.rows)
    assert gate.market_status(job,gate.visible(job))["wb"]["best_found"]==0
    assert gate.market_status(job,gate.visible(job))["wb"]["coverage_complete"] is False
    assert not asyncio.run(gate.refresh(job))

def test_changed_evidence_retracts_old_confirmation(monkeypatch):
    model=FakeModel()
    monkeypatch.setattr(gate.gigachat_identity,"_instance",lambda:model)
    job=sample()
    asyncio.run(gate.refresh(job))
    job["_observed_catalog"][("ozon","ozon")]={"title":"Test ozon","_identity_context":"contradiction"}
    assert {o["market_id"] for o in gate.visible(job)}=={"ym"}
    asyncio.run(gate.refresh(job))
    assert {o["market_id"] for o in gate.visible(job)}=={"ym"}

def test_provider_failure_never_promotes_raw_offers(monkeypatch):
    class Broken:
        async def classify(self,rows):
            raise RuntimeError("private provider response")
    monkeypatch.setattr(gate.gigachat_identity,"_instance",lambda:Broken())
    job=sample()
    assert not asyncio.run(gate.refresh(job))
    assert not gate.visible(job)
    assert job["_publication_identity_error"]=="RuntimeError"
    assert not asyncio.run(gate.refresh(job))
    assert all(not s["coverage_complete"] for s in gate.market_status(job,[]).values())

def test_drain_finishes_even_when_discovery_finished(monkeypatch):
    model=FakeModel()
    monkeypatch.setattr(gate.gigachat_identity,"_instance",lambda:model)
    job=sample()
    async def run():
        done=asyncio.Event()
        done.set()
        await gate.run(job,done)
    asyncio.run(run())
    assert len(model.rows)==3
    assert len(gate.visible(job))==2

def test_missing_details_never_marked_as_confirmed(monkeypatch):
    model=FakeModel()
    monkeypatch.setattr(gate.gigachat_identity,"_instance",lambda:model)
    job=sample()
    job["offers"][0]["title"]="unknown"
    asyncio.run(gate.refresh(job))
    assert {o["market_id"] for o in gate.visible(job)}=={"ym"}
    assert gate.market_status(job,gate.visible(job))["ozon"]["identity_publication"]["unclear"]==1
