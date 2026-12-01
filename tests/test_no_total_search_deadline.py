import asyncio
from server import mobile_cloud as m

def test_obsolete_time_budget_cannot_suppress_observed_model_lookup(monkeypatch):
    async def scenario():
        job={"query":"Настольное устройство","comparison_kind":"selection","state":"running",
             "shops":["ozon","ym"],"offers":[],"errors":[],
             "markets":{"ozon":{},"ym":{}},
             "policy":{"max_days":3,"search_mode":"auto"},
             "timings":{"automatic_budget_seconds":0}}
        calls=[]
        async def initial(shop):
            job["markets"][shop].update(state="partial",audit={"deep":{"scanned":20}} if shop=="ozon" else {})
            if shop=="ym":
                job["offers"].append({"market_id":"ym","title":"Настольное устройство ABC-12345","price":1500,"delivery_days":1})
        async def compare(job,targets):
            calls.extend(targets)
        monkeypatch.setattr(m,"compare_discovered_model",compare)
        await m.coordinate_market_searches(job,initial)
        assert calls==[("ozon","ABC-12345","ABC-12345")]
    asyncio.run(scenario())

def test_automatic_job_does_not_wrap_coordinator_in_total_deadline():
    import ast,inspect
    tree=ast.parse(inspect.getsource(m.run_job))
    for node in ast.walk(tree):
        if not isinstance(node,ast.Call):continue
        if isinstance(node.func,ast.Attribute) and node.func.attr=="wait_for":
            assert not any(isinstance(c,ast.Call) and isinstance(c.func,ast.Name)
                and c.func.id=="coordinate_market_searches" for c in ast.walk(node))
