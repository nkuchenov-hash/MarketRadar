import asyncio
from server import retail_fast as r,mobile_cloud as m,semantic_identity as si

def test_native_relevance_retains_unknowns_not_conflicts():
    q="Расходники Rapidline"
    row={"title":"Сменный элемент Novex","native_rank":3,"source":"dom"}
    assert m.retail_identity_evidence(q,row["title"])=="unknown"
    assert r.eligible_for_inspection(q,row)
    assert not m.retail_card_match(q,row)
    assert not r.eligible_for_inspection(q,{**row,"native_rank":None})
    assert not r.eligible_for_inspection(q,{**row,"title":"Прибор для Расходники Rapidline"})
    assert not r.eligible_for_inspection(q,{**row,"title":"Расходники Rapidline Max"})

def test_native_candidate_without_lexical_overlap_can_be_resolved_on_own_page(monkeypatch):
    q="Расходники Rapidline"
    url="https://market.yandex.ru/card/example/12345678"
    item={"url":url,"title":"Сменный элемент Novex","native_rank":1,"price":80,"delivery_hint":"завтра","source":"dom"}
    checked=[]
    class Browser:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,u):
            if "search" in u:return {"state":"ok","links":[item],"audit":{}}
            checked.append(u)
            return {"state":"ok","heading":"Сменный блок Novex Rapidline","brand":"Novex",
                    "manufacturer_model":"Rapidline","category":"Расходники","identity_metadata_source":"product_record",
                    "primary_price":79,"detail_price_source":"ym_visible_buybox","detail_delivery":"завтра"}
    monkeypatch.setattr(m,"CloudBrowser",Browser)
    monkeypatch.setattr(si,"enabled",lambda s:False)
    job={"state":"running","query":q,"comparison_kind":"selection","offers":[],"errors":[],
         "markets":{"ym":{"checked":0}},"policy":{"search_mode":"deep","max_days":3}}
    asyncio.run(m.run_deep_market(job,"ym"))
    assert checked==[url]
    assert [o["price"] for o in job["offers"]]==[79]
    assert job["offers"][0]["verified_detail"]

def test_optional_classifier_failure_does_not_abort_verified_purchase(monkeypatch):
    q="Устройство Northwind ABX-4172"
    url="https://market.yandex.ru/card/example/12345678"
    row={"url":url,"title":q,"price":1200,"source":"dom","delivery_hint":"завтра"}
    class Browser:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,u):
            if "search" in u:return {"state":"ok","links":[row],"audit":{}}
            return {"state":"ok","heading":q,"primary_price":1100,"detail_price_source":"ym_visible_buybox","detail_delivery":"завтра"}
    async def unavailable(*a):raise RuntimeError("model missing")
    monkeypatch.setattr(m,"CloudBrowser",Browser)
    monkeypatch.setattr(si,"enabled",lambda s:True)
    monkeypatch.setattr(si,"assess",unavailable)
    job={"state":"running","query":q,"comparison_kind":"model","offers":[],"errors":[],
         "markets":{"ym":{"checked":0}},"policy":{"search_mode":"deep","max_days":3}}
    asyncio.run(m.run_deep_market(job,"ym"))
    assert [o["price"] for o in job["offers"]]==[1100]
    assert job["offers"][0]["verified_detail"] and not job["offers"][0]["identity_verified_ai"]
    assert job["markets"]["ym"]["identity_ai_state"]=="unavailable"
    assert not job["markets"]["ym"]["coverage_complete"]
