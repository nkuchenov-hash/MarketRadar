import asyncio
from server import mobile_cloud as m, retail_fast as r

def test_explicit_detail_conflict_cannot_be_restored_by_parallel_listing(monkeypatch):
    url="https://www.wildberries.ru/catalog/123456789/detail.aspx"
    query="Acme Delta 45 Pro"
    async def fast(job,state,shop,match):
        job["offers"].append({"market_id":shop,"url":url,"price":300,"delivery_days":1,"title":query})
        state.update(state="partial",audit={})
    async def deep(job,shop):
        job["_identity_rejected_urls"][shop].add(url)
        job["markets"][shop].update(state="partial",audit={})
    monkeypatch.setattr(r,"run_public_catalog",fast)
    monkeypatch.setattr(m,"run_deep_market",deep)
    job={"state":"running","query":query,"offers":[],"markets":{"wb":{}},"policy":{"max_days":3},"errors":[]}
    asyncio.run(m.run_parallel_retail(job,"wb",None))
    assert not job["offers"]
    assert job["markets"]["wb"]["best_found"]==0

def test_deploy_payload_matches_existing_restricted_command_limits():
    import json
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    files={}
    for folder,names in (("server",("retail_fast.py","web_cloud.py","public_html.py","cloud_browser.py","mobile_cloud.py","agent.py","main.py")),("web",("index.html","app.js","style.css"))):
        for name in names:
            value=(root/folder/name).read_text(encoding="utf-8")
            assert 0<len(value.encode("utf-8"))<=150000,name
            files[name]=value
    assert len(json.dumps({"revision":"0"*40,"files":files},ensure_ascii=False).encode("utf-8"))<=524288
