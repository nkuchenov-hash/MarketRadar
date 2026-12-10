import asyncio
from datetime import date

import pytest

from server import retail_fast as r
from server.mobile_cloud import exact_product
from server.web_cloud import web_snapshot

Q="Яндекс Станция Мини 3 Про"
M="Wildberries"
def row(n,p,d,title=Q):
    return {"url":f"https://www.wildberries.ru/catalog/{n}/detail.aspx","title":title,"price":p,"delivery_hint":d,"source":"dom"}

def test_delivery_and_low_price_guard():
    today=date(2026,11,25)
    assert r.days("28 ноя",today)==3
    assert r.days("9 декабря",today)==14
    assert r.days("с 26 ноября",today) is None
    assert r.days("26–28 ноября",today) is None
    assert r.days("24 ноября",today) is None
    rows=r.candidates([row(100001,3225,"завтра"),row(100002,11500,"завтра"),row(100003,11900,"сегодня"),row(100004,11000,"завтра","Чехол для "+Q)],Q,M,exact_product)
    assert len(rows)==3
    assert [x["price"] for x in r.publishable(rows)]==[11500,11900]
    assert any(x["price"]==3225 for x in r.shortlist(rows))
    assert r.offer("wb",rows[0])["verified_detail"] is False

def test_web_keeps_provenance():
    x=r.offer("wb",row(100001,11500,"завтра"))
    result=web_snapshot({"markets":{"wb":{"state":"partial","checked":1}},"offers":[x,{**x,"url":"https://example.org/a"}]})
    assert len(result["retail_offers"])==1
    assert result["retail_offers"][0]["verified_detail"] is False
    assert result["markets"][M]["cards"]==1

def test_fast_browser_retracts_bad_detail(monkeypatch):
    class Engine:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:
                return {"links":[row(100001,11500,"завтра"),row(100002,11900,"сегодня")],"audit":{}}
            if "100001" in url:
                return {"state":"ok","heading":"Чехол для "+Q,"primary_price":300}
            return {"state":"ok","heading":Q,"primary_price":11900,"detail_price_source":"wb_visible_buybox","detail_delivery":"сегодня"}
    monkeypatch.setattr(r,"CloudBrowser",Engine)
    job={"query":Q,"offers":[],"state":"running"}
    state={"checked":0}
    asyncio.run(r.run_fast(job,state,"wb",exact_product))
    assert len(job["offers"])==1
    assert job["offers"][0]["price"]==11900
    assert job["offers"][0]["verified_detail"] is True
    assert state["coverage_complete"] is False

def test_custom_deadline_and_opt_in_late_delivery():
    rows=[row(100001,10000,"сегодня"),row(100002,10500,"через 5 дней"),row(100003,7900,"через 8 дней")]
    assert [x["price"] for x in r.publishable(rows,max_days=1)]==[10000]
    assert [x["price"] for x in r.publishable(rows,max_days=5)]==[10000,10500]
    assert [x["price"] for x in r.publishable(rows,max_days=1,allow_late=True,discount_percent=20)]==[10000,7900]
    assert [x["price"] for x in r.publishable(rows,max_days=1,allow_late=True,discount_percent=25)]==[10000]
    assert not any(x["price"]==7900 for x in r.shortlist(rows,max_days=1,allow_late=False))

def test_waiting_profile_does_not_release_another_workers_lock(monkeypatch):
    from server import cloud_browser as cb
    async def check():
        lock=asyncio.Lock()
        await lock.acquire()
        slots=asyncio.Semaphore(1)
        monkeypatch.setattr(cb.CloudBrowser,"_profile_locks",{"wb":lock})
        monkeypatch.setattr(cb.CloudBrowser,"_slots",slots)
        monkeypatch.setattr(cb,"available",lambda:(True,""))
        monkeypatch.setattr(cb,"browser_cdp_url",lambda market:None)
        engine=cb.CloudBrowser("Wildberries");engine.persistent=True
        try:await asyncio.wait_for(engine.start(),timeout=.01)
        except asyncio.TimeoutError:pass
        else:raise AssertionError("Waiter unexpectedly acquired the locked profile")
        assert lock.locked()
        assert not slots.locked()
        lock.release()
    asyncio.run(check())

def test_yandex_browser_listing_is_not_skipped_after_html_success(monkeypatch):
    def card(n,p,d,source):
        return {"url":f"https://market.yandex.ru/card/thing/{n}","title":Q,
                "price":p,"delivery_hint":d,"source":source}
    old=card(12345678,12998,"послезавтра","public_ssr")
    cheap=card(12345679,12702,"завтра","dom")
    late=card(12345680,12570,"через 4 дня","dom")
    monkeypatch.setattr(r,"fetch_public_search_html",lambda *a,**kw:{"links":[old],"audit":{}})
    searched=[]
    class Engine:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:
                searched.append(url)
                return {"links":[cheap,late],"audit":{}}
            return {"state":"blocked"}
    monkeypatch.setattr(r,"CloudBrowser",Engine)
    job={"query":Q,"offers":[],"state":"running","policy":{"max_days":3}}
    state={"checked":0}
    asyncio.run(r.run_fast(job,state,"ym",exact_product))
    assert len(searched)==1
    assert "how=aprice" in searched[0]
    assert sorted(x["price"] for x in job["offers"])==[12702,12998]
    assert state["best_found"]==12702
    assert not state["coverage_complete"]

def test_units_are_not_interchangeable():
    assert not exact_product("Яндекс лампочка 1300 вт","Умная лампочка Яндекс E27 RGB 1300 Лм")
    assert exact_product("Яндекс лампочка 1300 лм","Умная лампа Яндекс E27 RGB 1300лм")
    assert not exact_product("Яндекс лампа 1300 лм","Яндекс лампа 800 лм")
    assert exact_product("обогреватель 2 квт","Обогреватель 2000 вт")

def test_bounded_retry_for_empty_market_listing(monkeypatch):
    searched=[]
    class Engine:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:
                searched.append(url)
                if len(searched)==1:return {"state":"blocked","links":[]}
                return {"state":"ok","links":[row(100001,11500,"завтра")]}
            return {"state":"blocked"}
    monkeypatch.setattr(r,"CloudBrowser",Engine)
    job={"query":Q,"offers":[],"state":"running"}
    state={"checked":0}
    asyncio.run(r.run_fast(job,state,"wb",exact_product))
    assert len(searched)==2
    assert "sort=priceup" in searched[0] and "sort=priceup" not in searched[1]
    assert state["retry_attempt"]==1
    assert state["detail_total"]==1
    assert job["offers"][0]["price"]==11500

def test_intent_does_not_hardcode_product_or_change_units(monkeypatch):
    from server.mobile_cloud import obvious_intent,interpret_query
    monkeypatch.delenv("MARKETRADAR_AI_PROVIDER",raising=False)
    for q in ("Яндекс Лампочка 1300 вт","Обогреватель 1300 Вт","Лезвия gilette proglide","Антистресс хинкаль"):
        assert obvious_intent(q)==q
        assert asyncio.run(interpret_query(q))==(q,"literal")


def test_model_intent_preserves_numeric_identity(monkeypatch):
    from server import mobile_cloud,agent
    monkeypatch.setenv("MARKETRADAR_AI_PROVIDER","api")
    monkeypatch.setenv("OPENAI_API_KEY","test-only")
    async def wrong(*args):return mobile_cloud.QueryIntent(search_query="iPhone 14 Pro",confident=True)
    monkeypatch.setattr(agent,"model_json",wrong)
    assert asyncio.run(mobile_cloud.interpret_query("iPhone 15 Pro"))==("iPhone 15 Pro","literal")
    async def good(*args):return mobile_cloud.QueryIntent(search_query="Samsung 990 PRO 1TB",confident=True)
    monkeypatch.setattr(agent,"model_json",good)
    assert asyncio.run(mobile_cloud.interpret_query("Самсунг 990 PRO 1TB"))==("Samsung 990 PRO 1TB","model")

def test_browser_start_failure_still_tries_public_listing(monkeypatch):
    class Engine:
        async def start(self):raise RuntimeError("browser launch failed")
        async def close(self):pass
    monkeypatch.setattr(r,"CloudBrowser",Engine)
    monkeypatch.setattr(r,"fetch_public_search_html",lambda *a,**kw:{"links":[row(100001,11500,"завтра")],"audit":{}})
    job={"query":Q,"offers":[],"state":"running"}
    state={"checked":0}
    asyncio.run(r.run_fast(job,state,"wb",exact_product))
    assert state["state"]=="partial"
    assert job["offers"][0]["price"]==11500
    assert "browser_start:RuntimeError" in state["audit"]["issues"]

def test_storage_capacity_transliteration_keeps_exact_model():
    from server.mobile_cloud import capacity_variant
    q="Samsung 990 PRO 1TB"
    assert capacity_variant(q)=="Samsung 990 PRO 1 ТБ"
    assert exact_product(q,"SSD Samsung 990 PRO 1 ТБ")
    assert not exact_product(q,"SSD Samsung 990 PRO 2 ТБ")
    assert not exact_product(q,"SSD Samsung 980 PRO 1 ТБ")

def test_ozon_retries_capacity_spelling_only_on_zero_candidates(monkeypatch):
    from server import mobile_cloud,ozon_mcp
    monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL","http://test")
    calls=[]
    async def search(job,state,match):
        calls.append(job["query"])
        state.update(state="partial",candidates=0,audit={"source":"ozon_mcp"})
        if len(calls)==2:
            assert match(job["query"],"SSD Samsung 990 PRO 1 ТБ")
            assert not match(job["query"],"SSD Samsung 990 PRO 2 ТБ")
            state["candidates"]=1
            job["offers"].append({"market_id":"ozon","price":10000,"url":"https://www.ozon.ru/product/ssd-123456/","verified_detail":True,"delivery_days":1})
    monkeypatch.setattr(ozon_mcp,"run_ozon_mcp",search)
    job={"query":"Samsung 990 PRO 1TB","state":"running","markets":{"ozon":{}},"offers":[],"errors":[]}
    asyncio.run(mobile_cloud.run_market(job,"ozon"))
    assert calls==["Samsung 990 PRO 1TB","Samsung 990 PRO 1 ТБ"]
    assert job["query"]=="Samsung 990 PRO 1TB"
    assert job["offers"][0]["price"]==10000

def test_unconfigured_auto_wb_uses_one_browser(monkeypatch):
    from server import mobile_cloud
    monkeypatch.setenv("MARKETRADAR_RETAIL_FAST","true")
    monkeypatch.delenv("MARKETRADAR_WB_SPECIALIST_URL",raising=False)
    calls=[]
    async def fast(*args):raise AssertionError("duplicate browser crawl")
    async def deep(job,shop):
        calls.append(shop)
        job["offers"].append({"market_id":shop,"url":"https://www.wildberries.ru/catalog/100001/detail.aspx","price":11500,"delivery":"завтра","verified_detail":True})
        job["markets"][shop].update(state="partial",checked=4,audit={"source":"chromium"})
    async def public(job,state,shop,match):
        calls.append("public")
        state.update(state="blocked",audit={"source":"public_catalog"})
    monkeypatch.setattr(r,"run_public_catalog",public)
    monkeypatch.setattr(r,"run_fast",fast)
    monkeypatch.setattr(mobile_cloud,"run_deep_market",deep)
    job={"query":Q,"state":"running","offers":[],"markets":{"wb":{}},"policy":{"max_days":3}}
    asyncio.run(mobile_cloud.run_market(job,"wb"))
    assert sorted(calls)==["public","wb"]
    assert job["offers"][0]["price"]==11500
    assert job["offers"][0]["delivery_days"]==1
    assert job["markets"]["wb"]["audit"]["browser_passes"]==1


def test_unconfigured_auto_market_parallel_html_and_one_browser(monkeypatch):
    from server import mobile_cloud
    monkeypatch.setenv("MARKETRADAR_RETAIL_FAST","true")
    monkeypatch.delenv("MARKETRADAR_YM_SPECIALIST_URL",raising=False)
    url="https://market.yandex.ru/card/example/12345678"
    calls=[]
    async def fast(*args):raise AssertionError("duplicate browser crawl")
    async def seed(job,state,shop,match):
        calls.append("html")
        job["offers"].append({"market_id":shop,"url":url,"price":12000,"delivery_days":2,"verified_detail":False})
        state.update(state="partial",checked=0,audit={"source":"public_catalog"})
    async def deep(job,shop):
        calls.append("deep")
        job["offers"].append({"market_id":shop,"url":url,"price":11500,"delivery_days":1,"verified_detail":True})
        job["markets"][shop].update(state="partial",checked=4,audit={"source":"chromium"})
    monkeypatch.setattr(r,"run_fast",fast)
    monkeypatch.setattr(r,"run_public_catalog",seed)
    monkeypatch.setattr(mobile_cloud,"run_deep_market",deep)
    job={"query":Q,"state":"running","offers":[],"markets":{"ym":{}},"policy":{"max_days":3}}
    asyncio.run(mobile_cloud.run_market(job,"ym"))
    assert sorted(calls)==["deep","html"]
    assert len(job["offers"])==1
    assert job["offers"][0]["price"]==11500
    assert job["markets"]["ym"]["audit"]["browser_passes"]==1


def test_private_display_lifecycle(monkeypatch):
    from server import cloud_browser
    class Output:
        async def readline(self):return b"142\n"
    class Process:
        returncode=None
        stdout=Output()
        def terminate(self):self.returncode=0
        async def wait(self):return self.returncode
    proc=Process()
    async def launch(*args,**kwargs):
        assert "-displayfd" in args and "-nolisten" in args
        return proc
    monkeypatch.setattr(cloud_browser.shutil,"which",lambda x:"/usr/bin/Xvfb")
    monkeypatch.setattr(asyncio,"create_subprocess_exec",launch)
    async def run():
        engine=cloud_browser.CloudBrowser()
        env=await engine.fresh_display()
        assert env["DISPLAY"]==":142"
        await engine.stop_display()
        assert proc.returncode==0 and engine.display_process is None
    asyncio.run(run())

def test_search_modes_are_independent(monkeypatch):
    from server import mobile_cloud
    monkeypatch.setenv("MARKETRADAR_RETAIL_FAST","true")
    calls=[]
    async def fast(job,state,shop,match):
        calls.append("fast")
        state.update(state="blocked",audit={"source":"retail_fast"},checked=0)
    async def deep(job,shop):
        calls.append("deep")
        job["markets"][shop].update(state="blocked",audit={"source":"chromium"},checked=0)
    monkeypatch.setattr(r,"run_fast",fast)
    monkeypatch.setattr(mobile_cloud,"run_deep_market",deep)
    monkeypatch.delenv("MARKETRADAR_WB_SPECIALIST_URL",raising=False)
    async def public(job,state,shop,match):
        calls.append("public")
        state.update(state="blocked",audit={"source":"public_catalog"})
    monkeypatch.setattr(r,"run_public_catalog",public)
    for mode,expected in [("fast",["public"]),("deep",["deep"]),("auto",["deep","public"])]:
        calls.clear()
        job={"query":Q,"state":"running","offers":[],"markets":{"wb":{}},"policy":{"search_mode":mode}}
        asyncio.run(mobile_cloud.run_market(job,"wb"))
        assert sorted(calls)==expected
        if mode=="fast":assert job["markets"]["wb"]["audit"]["source"]=="public_catalog"
    async def specialist(job,state,shop,match,endpoint):
        calls.append("specialist")
        state.update(state="partial",audit={"source":"specialist"})
    monkeypatch.setattr(r,"run_specialist",specialist)
    monkeypatch.setenv("MARKETRADAR_WB_SPECIALIST_URL","http://test")
    calls.clear()
    job={"query":Q,"state":"running","offers":[],"markets":{"wb":{}},"policy":{"search_mode":"fast"}}
    asyncio.run(mobile_cloud.run_market(job,"wb"))
    assert calls==["specialist"]

def test_pagination_uses_observed_next_same_query_link():
    from server.cloud_browser import next_listing_page,sorted_search_url
    base="https://www.wildberries.ru/catalog/0/search.aspx?page=1&search=test&sort=priceup"
    next_url=base.replace("page=1","page=2")
    controls=[{"url":base.replace("page=1","page=3")},{"url":next_url.replace("search=test","search=other")},{"url":next_url}]
    assert next_listing_page(base,controls,set())==sorted_search_url(next_url)
    assert not next_listing_page(base,controls,{sorted_search_url(next_url)})
    assert not next_listing_page(base,[{"url":base.replace("page=1","page=3")}],set())

def test_fast_can_confirm_ninth_candidate_without_fixed_card_ceiling(monkeypatch):
    products=[row(200001+n,11000+n*10,"завтра") for n in range(10)]
    class Engine:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:return {"links":products,"audit":{}}
            if "200009" in url:
                return {"state":"ok","heading":Q,"primary_price":11080,"detail_price_source":"wb_visible_buybox","detail_delivery":"завтра"}
            return {"state":"ok","heading":Q,"primary_price":0}
    monkeypatch.setattr(r,"CloudBrowser",Engine)
    job={"query":Q,"offers":[],"state":"running"}
    state={"checked":0}
    asyncio.run(r.run_fast(job,state,"wb",exact_product))
    assert state["checked"]>=9
    assert any(o["price"]==11080 and o["verified_detail"] for o in job["offers"])

def test_ozon_mcp_is_independent_of_wb_ym_mode(monkeypatch):
    from server import mobile_cloud,ozon_mcp
    monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL","http://test")
    calls=[]
    async def mcp(job,state,match):
        calls.append("mcp")
        state.update(state="error",audit={"source":"ozon_mcp"})
    async def deep(*args):
        raise AssertionError("WB/YM mode must never switch configured Ozon MCP to browser")
    monkeypatch.setattr(ozon_mcp,"run_ozon_mcp",mcp)
    monkeypatch.setattr(mobile_cloud,"run_deep_market",deep)
    for mode in ("auto","fast","deep"):
        calls.clear()
        job={"query":Q,"state":"running","offers":[],"markets":{"ozon":{}},"policy":{"search_mode":mode},"errors":[]}
        asyncio.run(mobile_cloud.run_market(job,"ozon"))
        assert calls==["mcp"]
        assert job["markets"]["ozon"]["audit"]["source"]=="ozon_mcp"

def test_manual_wb_bulb_case_model_expansion(monkeypatch):
    # User's Nov 26 screenshot: YNDX-00553, WB article 1117208352,
    # 1069 with wallet, 1103 regular. Fixture simulates discovery; not live evidence.
    query="Яндекс Лампочка 1300 лм"
    title="Умная лампочка YNDX-00553 E27 до 1300 лм, RGB, с Алисой"
    old=row(618121059,1600,"завтра","Умная лампочка Яндекс YNDX-00553 E27 1300 лм")
    cheap=row(1117208352,1069,"послезавтра",title)
    assert exact_product(query,title)
    assert r.model_query_variants(query,[old],exact_product)==["YNDX-00553"]
    class Engine:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:
                return {"state":"ok","links":[cheap] if "YNDX-00553" in url else [old],"audit":{}}
            return {"state":"blocked"}
    monkeypatch.setattr(r,"CloudBrowser",Engine)
    job={"query":query,"offers":[],"state":"running"}
    state={"checked":0}
    asyncio.run(r.run_fast(job,state,"wb",exact_product))
    assert min(x["price"] for x in job["offers"])==1069
    assert state["audit"]["model_query_variants"]==["YNDX-00553"]
    assert any(x["url"]==cheap["url"] for x in state["audit"]["cheapest_matching_listings"])

def test_deep_wb_preserves_exact_spec_listing_when_nli_uncertain(monkeypatch):
    from server import mobile_cloud,semantic_identity
    query="Яндекс Лампочка 1300 лм"
    title="Умная лампочка YNDX-00553 Е27 до 1300 лм, RGB, с Алисой Яндекс"
    cheap=row(1117208352,1069,"завтра",title)
    assert mobile_cloud.strong_retail_listing_identity(query,cheap)
    assert not mobile_cloud.strong_retail_listing_identity(query,{**cheap,"title":title.replace("1300","800")})
    assert not mobile_cloud.strong_retail_listing_identity(query,{**cheap,"title":"Упаковка "+title})
    class Engine:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:return {"state":"ok","links":[cheap],"audit":{}}
            return {"state":"blocked"}
    async def uncertain(query,cards):return ["unclear"]*len(cards)
    monkeypatch.setattr(mobile_cloud,"CloudBrowser",Engine)
    monkeypatch.setattr(semantic_identity,"enabled",lambda shop:shop=="wb")
    monkeypatch.setattr(semantic_identity,"assess",uncertain)
    job={"query":query,"offers":[],"errors":[],"state":"running","markets":{"wb":{"checked":0}},"policy":{"search_mode":"deep","max_days":3}}
    asyncio.run(mobile_cloud.run_deep_market(job,"wb"))
    assert len(job["offers"])==1
    assert job["offers"][0]["price"]==1069
    assert not job["offers"][0]["verified_detail"]
    assert not job["offers"][0]["identity_verified_ai"]
    assert job["markets"]["wb"]["audit"]["cheapest_matching_listings"][0]["semantic_verdict"]=="unclear"


def test_deep_delivery_priority_survives_identity_stage(monkeypatch):
    from server import mobile_cloud, semantic_identity
    monkeypatch.setattr(semantic_identity,"enabled",lambda shop:False)
    for shop in ("wb","ym"):
        prefix="https://www.wildberries.ru/catalog/" if shop=="wb" else "https://market.yandex.ru/card/example/"
        def make(n,price,label):
            return {"url":prefix+str(n)+("/detail.aspx" if shop=="wb" else ""),
                    "title":Q,"price":price,"delivery_hint":label,"source":"dom"}
        timely=make(12345678,12000,"через 5 дней")
        unknown=make(12345679,10000,"")
        ambiguous=make(12345680,9000,"с 28 ноября")
        late=make(12345681,8000,"через 9 дней")
        checked=[]
        class Engine:
            async def start(self):pass
            async def close(self):pass
            async def snapshot(self,url):
                if "search" in url:
                    return {"state":"ok","links":[late,ambiguous,unknown,timely],"audit":{}}
                checked.append(url)
                return {"state":"blocked"}
        monkeypatch.setattr(mobile_cloud,"CloudBrowser",Engine)
        job={"query":Q,"offers":[],"state":"running","errors":[],
             "markets":{shop:{"checked":0}},"policy":{"search_mode":"deep","max_days":5}}
        asyncio.run(mobile_cloud.run_deep_market(job,shop))
        assert checked==[timely["url"],ambiguous["url"],unknown["url"]]
        found={x["url"]:x for x in job["offers"]}
        assert found[timely["url"]]["delivery_days"]==5
        assert found[ambiguous["url"]]["delivery_days"] is None
        assert found[late["url"]]["delivery_days"]==9
        assert found[late["url"]]["verified_detail"] is False
        assert late["url"] not in checked
        assert not any(x["verified_detail"] for x in job["offers"])


def test_configured_auto_streams_specialist_and_browser_offers(monkeypatch):
    from server import mobile_cloud
    monkeypatch.setenv("MARKETRADAR_WB_SPECIALIST_URL","http://test")
    url="https://www.wildberries.ru/catalog/100001/detail.aspx"
    cheap="https://www.wildberries.ru/catalog/100002/detail.aspx"
    other={"market_id":"ozon","url":"https://www.ozon.ru/product/123456/","price":10000}
    async def check():
        started_fast=asyncio.Event()
        started_deep=asyncio.Event()
        release_deep=asyncio.Event()
        async def fast(job,state,shop,match,endpoint):
            started_fast.set()
            await started_deep.wait()
            assert not job["offers"]
            job["offers"].append({"market_id":shop,"url":url,"price":11000,"delivery_days":1,"verified_detail":False})
            state.update(state="partial",checked=1,audit={"source":"specialist"})
        async def deep(job,shop):
            started_deep.set()
            await started_fast.wait()
            assert not job["offers"]
            await release_deep.wait()
            job["offers"] += [
                {"market_id":shop,"url":url,"price":11500,"delivery_days":5,"verified_detail":True},
                {"market_id":shop,"url":cheap,"price":11700,"delivery_days":2,"verified_detail":True},
            ]
            job["markets"][shop].update(state="partial",checked=2,audit={"source":"chromium"})
        async def public(job,state,shop,match):
            state.update(state="empty", audit={"source":"public_html"})
        monkeypatch.setattr(r,"run_public_catalog",public)
        monkeypatch.setattr(r,"run_specialist",fast)
        monkeypatch.setattr(mobile_cloud,"run_deep_market",deep)
        job={"query":Q,"state":"running","offers":[other],"markets":{"wb":{}},"policy":{"search_mode":"auto","max_days":3},"errors":[]}
        task=asyncio.create_task(mobile_cloud.run_market(job,"wb"))
        try:
            for _ in range(30):
                if any(o.get("url")==url for o in job["offers"]):break
                await asyncio.sleep(.05)
            assert any(o.get("url")==url for o in job["offers"])
            assert not task.done()
            release_deep.set()
            await asyncio.wait_for(task,2)
            assert job["offers"]==[other,{"market_id":"wb","url":cheap,"price":11700,"delivery_days":2,"verified_detail":True},{"market_id":"wb","url":url,"price":11500,"delivery_days":5,"verified_detail":True}]
            assert job["markets"]["wb"]["checked"]==3
            assert job["markets"]["wb"]["audit"]["source"]=="parallel_retail"
            assert not job["markets"]["wb"]["coverage_complete"]
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
    asyncio.run(check())


def test_retail_identity_requires_brand_and_model():
    from server.mobile_cloud import retail_exact_product
    q="Яндекс лампочка 1300 лм"
    assert not retail_exact_product(q,"DEQST 243001 лампа светодиодная t20 w21w w3x16d 12-24v 5,5w 6000k 1300lm 2шт")
    assert retail_exact_product(q,"Умная лампа Яндекс E27 RGB 1300лм")
    assert not retail_exact_product("Philips Sonicare 3100","Электрическая щетка другого бренда Sonicare 3100")
    assert retail_exact_product("Samsung 990 PRO 2TB","SSD Samsung 990 PRO 2 ТБ")
    assert not retail_exact_product("Samsung 990 PRO 2TB","SSD Samsung 990 PRO 1 ТБ")


def test_deep_market_does_not_publish_wrong_brand(monkeypatch):
    from server import mobile_cloud,semantic_identity
    monkeypatch.setattr(semantic_identity,"enabled",lambda shop:False)
    good={"url":"https://market.yandex.ru/card/example/12345679","title":"Умная лампа Яндекс E27 1300 лм","price":1250,"delivery_hint":"завтра","source":"dom"}
    wrong={**good,"url":"https://market.yandex.ru/card/example/12345678","title":"DEQST лампа светодиодная 1300lm","price":995}
    class Engine:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:return {"state":"ok","links":[wrong,good],"audit":{}}
            return {"state":"blocked"}
    monkeypatch.setattr(mobile_cloud,"CloudBrowser",Engine)
    job={"query":"Яндекс лампочка 1300 лм","state":"running","offers":[],"errors":[],"markets":{"ym":{"checked":0}},"policy":{"max_days":3,"search_mode":"deep"}}
    asyncio.run(mobile_cloud.run_deep_market(job,"ym"))
    assert job["markets"]["ym"].get("state")!="error",job["markets"]["ym"]
    assert [o["url"] for o in job["offers"]]==[good["url"]]


def test_public_catalog_never_launches_browser(monkeypatch):
    q="Яндекс лампочка 1300 лм"
    good={"url":"https://market.yandex.ru/card/example/12345678","title":"Умная лампа Яндекс 1300 лм","price":1250,"delivery_hint":"завтра","source":"public_ssr"}
    wrong={**good,"url":"https://market.yandex.ru/card/example/12345679","title":"DEQST лампа светодиодная 1300lm","price":995}
    def unexpected(*args,**kwargs):raise AssertionError("browser launched")
    monkeypatch.setattr(r,"CloudBrowser",unexpected)
    monkeypatch.setattr(r,"fetch_public_search_html",lambda *a,**kw:{"links":[wrong,good],"audit":{}})
    from server.mobile_cloud import retail_exact_product
    job={"query":q,"offers":[],"policy":{"max_days":3}}
    state={}
    asyncio.run(r.run_public_catalog(job,state,"ym",retail_exact_product))
    assert state.get("state")!="error",state
    assert [o["url"] for o in job["offers"]]==[good["url"]]
    assert not job["offers"][0]["verified_detail"]
    assert state["audit"]["source"]=="public_catalog"


def test_shared_price_frontier_requires_verified_timely_evidence():
    from server.mobile_cloud import shared_verified_frontier
    rows=[
        {"market_id":"ozon","price":1000,"delivery_days":2,"verified_detail":True,"delivery_fee":50},
        {"market_id":"ozon","price":500,"delivery_days":7,"verified_detail":True},
        {"market_id":"wb","price":700,"delivery_days":1,"verified_detail":False},
        {"market_id":"wb","price":800,"delivery_days":1,"verified_detail":True},
        {"market_id":"ym","price":100,"delivery_days":1,"verified_detail":True},
    ]
    job={"offers":[],"_shared_offers":rows}
    assert shared_verified_frontier(job,"ym",3)==(1050,"ozon")
    rows.append({"market_id":"wb","price":900,"delivery_days":1,"verified_detail":True,"delivery_verified":True})
    assert shared_verified_frontier(job,"ym",3)==(900,"wb")
    assert shared_verified_frontier(job,"ym",0) is None
    assert shared_verified_frontier(job,"ozon",3) is None


def test_dynamic_cross_shop_pruning_preserves_local_and_late_offers(monkeypatch):
    from server import mobile_cloud,semantic_identity
    monkeypatch.setattr(semantic_identity,"enabled",lambda shop:False)
    for shop in ("wb","ym"):
        prefix="https://www.wildberries.ru/catalog/" if shop=="wb" else "https://market.yandex.ru/card/example/"
        def make(n,price,label):
            return {"url":prefix+str(n)+("/detail.aspx" if shop=="wb" else ""),
                    "title":Q,"price":price,"delivery_hint":label,"source":"dom"}
        # All local listings are more expensive than Ozon; keep the local best.
        first=make(12345678,1200,"завтра")
        near=make(12345679,1230,"завтра")
        expensive=[make(12345680+n,2000+n*100,"завтра") for n in range(6)]
        unknown=make(12345690,800,"")
        late=make(12345691,600,"через 9 дней")
        checked=[]
        shared=[]
        class Engine:
            async def start(self):pass
            async def close(self):pass
            async def snapshot(self,url):
                if "search" in url:
                    return {"state":"ok","links":[*expensive,near,first,unknown,late],"audit":{}}
                checked.append(url)
                # Ozon completes while the first WB/Market detail batch runs.
                if not shared:
                    shared.append({"market_id":"ozon","title":Q,"price":1000,"delivery_days":2,"verified_detail":True})
                return {"state":"blocked"}
        monkeypatch.setattr(mobile_cloud,"CloudBrowser",Engine)
        job={"query":Q,"offers":[],"_shared_offers":shared,"state":"running","errors":[],
             "markets":{shop:{"checked":0}},"policy":{"search_mode":"auto","max_days":3}}
        asyncio.run(mobile_cloud.run_deep_market(job,shop))
        assert set(checked)=={first["url"],near["url"],unknown["url"]}
        found={o["url"]:o for o in job["offers"]}
        assert found[first["url"]]["price"]==1200
        assert found[late["url"]]["price"]==600
        assert found[late["url"]]["delivery_days"]==9
        assert job["markets"][shop]["audit"]["shared_price_frontier"]["pruned_details"]==6
        assert job["markets"][shop]["audit"]["shared_price_frontier"]["source"]=="ozon"
        assert not job["markets"][shop]["coverage_complete"]


def test_short_numeric_query_preserves_corroborated_wb_listing(monkeypatch):
    from server import mobile_cloud,semantic_identity
    query="Яндекс Лампочка 1300"
    title="Умная лампочка YNDX-00553 Е27 до 1300 лм, RGB, с Алисой Яндекс"
    cheap=row(1117208352,1069,"завтра",title)
    assert mobile_cloud.strong_retail_listing_identity(query,cheap)
    assert not mobile_cloud.strong_retail_listing_identity(query,{**cheap,"title":title.replace("1300","800")})
    assert not mobile_cloud.strong_retail_listing_identity(query,{**cheap,"title":title.replace("Яндекс","DEQST")})
    assert not mobile_cloud.strong_retail_listing_identity(query,{**cheap,"title":title.replace("1300 лм","1300")})
    assert not mobile_cloud.strong_retail_listing_identity("Яндекс лампочка 1300 вт",cheap)
    class Engine:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:return {"state":"ok","links":[cheap],"audit":{}}
            return {"state":"blocked"}
    async def uncertain(query,cards):return ["unclear"]*len(cards)
    monkeypatch.setattr(mobile_cloud,"CloudBrowser",Engine)
    monkeypatch.setattr(semantic_identity,"enabled",lambda shop:shop=="wb")
    monkeypatch.setattr(semantic_identity,"assess",uncertain)
    job={"query":query,"offers":[],"errors":[],"state":"running","markets":{"wb":{"checked":0}},"policy":{"search_mode":"deep","max_days":3}}
    asyncio.run(mobile_cloud.run_deep_market(job,"wb"))
    assert len(job["offers"])==1
    assert job["offers"][0]["price"]==1069
    assert not job["offers"][0]["verified_detail"]
    assert not job["offers"][0]["identity_verified_ai"]


def test_retail_free_form_query_identity_across_categories():
    from server.mobile_cloud import retail_identity_evidence,retail_discovery_candidate,retail_query_phrase,strong_retail_listing_identity
    cases=[
        ("Хочу купить Samsung SSD 990 Pro 2TB недорого","Внутренний SSD Samsung 990PRO 2 ТБ", "SSD Samsung 990 PRO 1 ТБ"),
        ("Ищу айфон 15 про","Apple iPhone15 Pro 128GB", "Apple iPhone15 Pro Max 128GB"),
        ("Нужна электрическая щетка Philips Sonicare 3100","Электрическая щётка Philips Sonicare 3100", "Сменные насадки Philips Sonicare 3100"),
        ("Купить Яндекс лампочку 1300","Умная лампа Yandex YNDX-00553 1300 лм", "Лампа DEQST 1300 лм"),
        ("Хочу обогреватель 2 кВт","Обогреватель 2000 Вт", "Обогреватель 1000 Вт"),
    ]
    for query,good,bad in cases:
        assert retail_identity_evidence(query,good)=="match",(query,good)
        assert retail_identity_evidence(query,bad)!="match",(query,bad)
    assert retail_identity_evidence("Samsung SSD 990 Pro 2TB","SSD 990 PRO")=="unknown"
    assert retail_discovery_candidate("Samsung SSD 990 Pro 2TB","SSD 990 PRO")
    assert not retail_discovery_candidate("Samsung SSD 990 Pro 2TB","SSD Samsung 990 PRO 1 ТБ")
    assert retail_query_phrase("Хочу купить Samsung SSD 990 Pro 2TB недорого")=="Samsung SSD 990 Pro 2TB"
    assert strong_retail_listing_identity("Samsung SSD 990 Pro 2TB",{"title":"SSD Samsung 990PRO 2 ТБ"})
    assert not strong_retail_listing_identity("Samsung SSD 990 Pro 2TB",{"title":"SSD Kingston 990PRO 2 ТБ"})


def test_retail_incomplete_listing_recovered_from_detail(monkeypatch):
    from server import mobile_cloud,semantic_identity
    query="Хочу купить Samsung SSD 990 Pro 2TB"
    card={"url":"https://www.wildberries.ru/catalog/12345678/detail.aspx","title":"SSD 990 PRO","price":12000,"delivery_hint":"завтра","source":"dom"}
    class Engine:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:
                return {"state":"ok","links":[card],"audit":{}}
            return {"state":"ok","heading":"SSD Samsung 990PRO 2 ТБ","primary_price":12000,"detail_delivery":"завтра","detail_price_source":"wb_visible_buybox"}
    async def advisory(query,cards):return ["reject"]*len(cards)
    monkeypatch.setattr(mobile_cloud,"CloudBrowser",Engine)
    monkeypatch.setattr(semantic_identity,"enabled",lambda shop:shop=="wb")
    monkeypatch.setattr(semantic_identity,"assess",advisory)
    job={"query":query,"offers":[],"errors":[],"state":"running","markets":{"wb":{"checked":0}},"policy":{"search_mode":"deep","max_days":3}}
    asyncio.run(mobile_cloud.run_deep_market(job,"wb"))
    assert len(job["offers"])==1
    assert job["offers"][0]["verified_detail"]
    assert not job["offers"][0]["identity_verified_ai"]


def test_auto_listing_observer_streams_and_stops_with_reference(monkeypatch):
    from server import mobile_cloud
    query="Яндекс лампочка 1300 лм"
    title="Умная лампочка Яндекс YNDX-00553 1300 лм"
    timely=row(1117208352,1069,"завтра",title)
    late=row(1117208353,670,"через 14 дней",title)
    expensive=row(1117208354,1600,"завтра",title)
    offers=[]
    shared=[{"market_id":"ozon","title":title,"price":1116,"verified_detail":True,"delivery_days":3}]
    job={"state":"running","query":query,"offers":offers,"_shared_offers":shared,"policy":{"max_days":3}}
    state={}
    now=[0.0]
    monkeypatch.setattr(mobile_cloud.time,"monotonic",lambda:now[0])
    observer=mobile_cloud.retail_listing_observer(job,"wb",state,{})
    cards=[timely,late,expensive]
    assert not observer(cards,True)
    assert sorted(x["price"] for x in offers)==[670,1069]
    assert not any(x["verified_detail"] for x in offers)
    for i in range(1,4):
        now[0]=i*2
        assert not observer(cards,True)
    now[0]=8
    assert observer(cards,True)
    assert state["auto_listing_cutoff"]
    assert state["auto_listing_reference"]==1116
    assert not state["coverage_complete"]
    # A missing confirmed reference never triggers this shortcut.
    shared.clear()
    assert not observer(cards,True)
    assert not observer(cards,False)


def test_job_timings_distinguish_intent_and_independent_market_completion(monkeypatch):
    from server import mobile_cloud
    async def check():
        slow=asyncio.Event()
        async def interpret(query):
            return query,"fixture"
        async def run(job,shop):
            if shop=="wb":await slow.wait()
            else:
                job["offers"].append({"market_id":"ozon","price":1000,"title":"Fixture model","delivery_days":1})
            job["markets"][shop]["state"]="partial"
        monkeypatch.setattr(mobile_cloud,"interpret_query",interpret)
        monkeypatch.setattr(mobile_cloud,"run_market",run)
        started=mobile_cloud.start_job("Fixture model",["ozon","wb"])
        jid=started["id"]
        task=mobile_cloud.TASKS[jid]
        try:
            for _ in range(50):
                result=mobile_cloud.job_status(jid)
                if "finish_seconds" in result["timings"].get("markets",{}).get("ozon",{}):break
                await asyncio.sleep(.001)
            assert result["state"]=="running"
            assert result["offers"][0]["market_id"]=="ozon"
            timing=result["timings"]
            assert timing["queue_seconds"]>=0
            assert timing["intent_seconds"]>=0
            assert timing["markets"]["ozon"]["finish_seconds"]>=timing["markets"]["ozon"]["start_seconds"]
            assert "finish_seconds" not in timing["markets"]["wb"]
            slow.set()
            await task
            assert mobile_cloud.job_status(jid)["timings"]["finish_seconds"]>=timing["markets"]["ozon"]["finish_seconds"]
        finally:
            slow.set()
            if not task.done():await task
            mobile_cloud.JOBS.pop(jid,None)
    asyncio.run(check())


def test_ozon_progressive_offer_visible_before_final_event(monkeypatch):
    import json,httpx
    async def check():
        release=asyncio.Event()
        seen=asyncio.Event()
        o={"name":Q,"url":"https://www.ozon.ru/product/123456789/","price":1116,"regular":1200,
           "delivery":{"days":3,"fee":0,"date":"через 3 дня"}}
        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield (json.dumps({"event":"offer","offer":o})+"\n").encode()
                seen.set()
                await release.wait()
                yield (json.dumps({"event":"done","result":{"offers":[o],"audit":{"candidates":2,"checked":1}}})+"\n").encode()
        def handler(req):
            if req.url.path=="/health":return httpx.Response(200,json={"streaming":True})
            assert req.headers["accept"]=="application/x-ndjson"
            return httpx.Response(200,headers={"content-type":"application/x-ndjson"},stream=Body())
        original=httpx.AsyncClient
        monkeypatch.setattr(httpx,"AsyncClient",lambda **kw:original(transport=httpx.MockTransport(handler),**kw))
        monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL","http://worker")
        async def legacy(*args):raise AssertionError("duplicate legacy search")
        job={"query":Q,"state":"running","offers":[],"errors":[],"policy":{"max_days":3}}
        state={}
        task=asyncio.create_task(r.run_ozon_progressive(job,state,lambda q,t:q==t,legacy))
        try:
            await asyncio.wait_for(seen.wait(),2)
            assert job["offers"][0]["price"]==1116
            assert job["offers"][0]["verified_detail"]
            assert state["state"]=="searching"
            assert not task.done()
            release.set()
            await task
            assert len(job["offers"])==1
            assert state["state"]=="partial"
            assert state["checked"]==1
        finally:
            release.set()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(check())


@pytest.mark.parametrize("upstream_status", [None, 403])
def test_ozon_stream_failure_identifies_phase_without_leaking_worker_error(monkeypatch, upstream_status):
    import json
    import httpx
    from server import mobile_cloud

    monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL", "http://worker")
    monkeypatch.setattr(mobile_cloud, "query_model_available", lambda: False)
    original = httpx.AsyncClient
    attempts = []

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"streaming": True})
        attempts.append(request.url.path)
        events = [{"event": "progress", "phase": "location_confirm"}]
        if len(attempts) == 1:
            event = {"event": "error", "phase": "location_confirm", "error": "private upstream details"}
            if upstream_status is not None:
                event["upstream_status"] = upstream_status
            events.append(event)
        return httpx.Response(200, headers={"content-type": "application/x-ndjson"},
                              text="\n".join(json.dumps(event) for event in events))

    async def blocked_catalog(job, state, shop, match):
        state.update(state="blocked")

    async def check():
        job = {"id": "ozon-stream-retry", "query": Q, "state": "running",
               "shops": ["ozon"], "markets": {"ozon": {}}, "offers": [], "errors": [], "policy": {}}
        await mobile_cloud.run_job(job)
        result = job["markets"]["ozon"]
        assert job["state"] == "finished"
        assert "private upstream details" not in json.dumps(job)
        detail = result["audit"]["deep"]
        if upstream_status == 403:
            assert attempts == ["/search"]
            assert result["state"] == "blocked"
            assert result["audit"]["engine_states"] == {"fast": "blocked", "deep": "blocked"}
            assert detail["upstream_http_status"] == 403
            assert "first_attempt" not in detail
            return
        assert attempts == ["/search", "/search"]
        assert result["state"] == "error"
        assert result["audit"]["engine_states"] == {"fast": "blocked", "deep": "error"}
        assert result["audit"]["engine_failure_stages"] == {"deep": "ozon_location_confirm"}
        assert detail["stream_failure"] == "missing_completion"
        assert detail["first_attempt"]["audit"]["stream_failure"] == "worker_error"
        assert detail["first_attempt"]["sidecar_http_status"] == 200

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(r, "run_public_catalog", blocked_catalog)
    asyncio.run(check())


def test_equivalent_retail_title_preserves_identity_and_sold_object():
    from server.mobile_cloud import equivalent_retail_title

    cases = [
        ("Лезвия Gillette ProGlide", "Кассеты Gillette ProGlide", "Кассеты Gillette Fusion ProGlide, 2 шт", True),
        ("Лезвия Gillette ProGlide", "Кассеты Gillette ProGlide", "Станок Gillette Fusion ProGlide, в комплекте: кассеты", False),
        ("Лезвия Gillette ProGlide", "Кассеты Gillette", "Кассеты Gillette Fusion5, 2 шт", False),
        ("Лезвия Gillette ProGlide", "Gillette ProGlide", "Бритва Gillette ProGlide", False),
        ("Лезвия Gillette ProGlide 4 шт", "Кассеты Gillette ProGlide 4 шт", "Кассеты Gillette Fusion ProGlide, 8 шт", False),
        ("Чашка Villeroy NewWave 300 мл", "Кружка Villeroy NewWave 300 мл", "Кружка Villeroy NewWave 300 мл", True),
        ("Чашка Villeroy NewWave 300 мл", "Кружка Villeroy NewWave 300 мл", "Кружка Villeroy NewWave 250 мл", False),
        ("Картридж Epson T6641", "Кассета Epson T6641", "Принтер Epson T6641, в комплекте: кассета", False),
        ("Пины для кроксов", "Пины для обуви", "Пины для обуви", False),
    ]
    for query, equivalent, title, expected in cases:
        assert equivalent_retail_title(query, equivalent, title) == expected, (query, equivalent, title)


def test_ozon_model_rewrite_recovers_requested_item_in_product_offer(monkeypatch):
    import json
    import httpx
    from server import mobile_cloud

    query = "Лезвия Gillette ProGlide"
    equivalent = "Кассеты Gillette ProGlide"
    monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL", "http://worker")
    original = httpx.AsyncClient
    queries = []

    async def equivalent_phrases(original_query):
        assert original_query == query
        return [equivalent]

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"streaming": True, "comparisonKinds": ["selection"]})
        phrase = json.loads(request.content)["query"]
        queries.append(phrase)
        offers = []
        if phrase == equivalent:
            delivery = {"days": 1, "fee": 0, "date": "завтра"}
            offers = [
                {"name": "Cменные кассеты Gillette Fusion ProGlide для мужской бритвы, 2 шт, с 5 лезвиями, с точным триммером",
                 "url": "https://www.ozon.ru/product/760895055/",
                 "price": 1925, "delivery": delivery},
                {"name": "Бритва Gillette Fusion ProGlide, в комплекте: кассеты", "url": "https://www.ozon.ru/product/667138316/",
                 "price": 989, "delivery": delivery},
            ]
        events = [{"event": "offer", "offer": offer} for offer in offers]
        events.append({"event": "done", "result": {"offers": offers, "audit": {"comparisonKind": "selection"}}})
        return httpx.Response(200, headers={"content-type": "application/x-ndjson"},
                              text="\n".join(json.dumps(event) for event in events))

    monkeypatch.setattr(mobile_cloud, "alternate_search_phrases", equivalent_phrases)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    state = {}
    job = {"query": query, "state": "running", "markets": {"ozon": state}, "offers": [], "errors": [],
           "comparison_kind": "selection", "policy": {"max_days": 3}}
    asyncio.run(mobile_cloud.run_market(job, "ozon"))

    assert queries == [query, equivalent]
    assert [offer["price"] for offer in job["offers"]] == [1925]
    assert state["audit"]["identity_query"] == query
    assert state["audit"]["offer_rejections"] == {"identity": 1}


def test_product_category_required_before_global_price_cutoff():
    from server import mobile_cloud as m
    query="Чайник с Wifi Алиса"
    relay="Умное беспроводное WiFi реле для выключателей с Яндекс Алиса 10А с голосовым управлением"
    good="Умный электрочайник с Wi-Fi, работает с Алисой"
    assert not m.retail_exact_product(query,relay)
    assert not m.retail_exact_product(query,"WiFi реле для чайника с Алисой")
    assert m.retail_exact_product(query,good)
    assert m.strong_retail_listing_identity(query,{"title":good})
    assert not m.retail_exact_product(query,"Электрочайник обычный")
    job={"query":query,"offers":[{"market_id":"ozon","title":relay,"price":370,"delivery_days":1,"verified_detail":True}]}
    assert m.shared_verified_frontier(job,"wb",3) is None
    job["offers"].append({"market_id":"ozon","title":good,"price":3000,"delivery_days":1,"verified_detail":True})
    assert m.shared_verified_frontier(job,"wb",3)==(3000,"ozon")
    for query,good,bad in [
        ("Розетка WiFi Алиса","Умная розетка Wi-Fi с Алисой","WiFi выключатель Алиса"),
        ("Наушники Bluetooth","Беспроводные наушники Bluetooth","Bluetooth адаптер для наушников"),
        ("Пылесос робот","Робот пылесос","Щетка для робот пылесоса"),
        ("Samsung 990 Pro 2TB","SSD Samsung 990PRO 2 ТБ","SSD Samsung 990PRO 1 ТБ"),
    ]:
        assert m.retail_exact_product(query,good),query
        assert not m.retail_exact_product(query,bad),query


def test_selection_preserves_alternative_brands(monkeypatch):
    from server import mobile_cloud as m
    assert m.comparison_kind("Чайник с Wifi Алиса")=="selection"
    assert m.comparison_kind("Чайник 1.7 л")=="selection"
    assert m.comparison_kind("Яндекс Станция Мини 3 Про")=="model"
    assert m.comparison_kind("Samsung SSD 990 Pro 2TB")=="model"
    assert m.comparison_kind("YNDX-00553")=="model"
    q="Чайник с Wifi Алиса"
    title="Умный электрочайник с Wi-Fi, работает с Алисой"
    cheap=row(1117208352,2200,"завтра",title+" Redmond")
    costly=row(1117208353,7000,"завтра",title+" Polaris")
    cheap["brand"]="Redmond";costly["brand"]="Polaris"
    job={"state":"running","query":q,"comparison_kind":"selection","offers":[],
         "_shared_offers":[{"market_id":"ozon","title":title,"price":2200,"delivery_days":1,"verified_detail":True}],
         "policy":{"max_days":3}}
    assert m.shared_verified_frontier(job,"wb",3) is None
    state={}
    observer=m.retail_listing_observer(job,"wb",state,{})
    for _ in range(10):assert not observer([cheap,costly],True)
    assert {(x["brand"],x["price"]) for x in job["offers"]}=={("Redmond",2200),("Polaris",7000)}


def test_parallel_tab_jobs_queue_only_ozon(monkeypatch):
    from server import mobile_cloud as m
    async def check():
        monkeypatch.setattr(m,"JOB_LIMIT",asyncio.Semaphore(2))
        monkeypatch.setattr(m,"OZON_LIMIT",asyncio.Semaphore(1))
        monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL","http://worker")
        release=asyncio.Event()
        entered=asyncio.Event()
        second_wb=asyncio.Event()
        ozon_order=[]
        async def interpret(query):return query,"fixture"
        async def public(job,state,shop,match):
            state.update(state="blocked",phase="done",audit={"source":"fixture"})
        monkeypatch.setattr(r,"run_public_catalog",public)
        async def market(job,shop):
            query=job["query"]
            if shop=="ozon":
                ozon_order.append(query)
                if query=="First fixture":
                    entered.set()
                    await release.wait()
            url="https://www.ozon.ru/product/123456789/" if shop=="ozon" else "https://www.wildberries.ru/catalog/123456789/detail.aspx"
            job["offers"].append({"market_id":shop,"title":query,"price":1000,"url":url,"delivery_days":1})
            job["markets"][shop]["state"]="partial"
            if shop=="wb" and query=="Second fixture":second_wb.set()
        monkeypatch.setattr(m,"interpret_query",interpret)
        monkeypatch.setattr(m,"run_market",market)
        a=m.start_job("First fixture",["ozon","wb"])["id"]
        ta=m.TASKS[a]
        b=None
        try:
            await asyncio.wait_for(entered.wait(),2)
            b=m.start_job("Second fixture",["ozon","wb"])["id"]
            tb=m.TASKS[b]
            await asyncio.wait_for(second_wb.wait(),2)
            for _ in range(30):
                if m.job_status(b)["markets"]["ozon"]["state"]=="pending":break
                await asyncio.sleep(.02)
            assert m.job_status(b)["markets"]["ozon"]["state"]=="pending"
            assert ozon_order==["First fixture"]
            assert all(x["title"]=="Second fixture" for x in m.job_status(b)["offers"])
            release.set()
            await asyncio.wait_for(asyncio.gather(ta,tb),2)
            assert ozon_order==["First fixture","Second fixture"]
            assert m.job_status(a)["state"]==m.job_status(b)["state"]=="finished"
            assert {x["market_id"] for x in m.job_status(a)["offers"]}=={"ozon","wb"}
            assert {x["market_id"] for x in m.job_status(b)["offers"]}=={"ozon","wb"}
            assert all(x["title"]=="First fixture" for x in m.job_status(a)["offers"])
            assert all(x["title"]=="Second fixture" for x in m.job_status(b)["offers"])
        finally:
            release.set()
            for jid in (a,b):
                if jid is None:continue
                task=m.TASKS.get(jid)
                if task:await asyncio.gather(task,return_exceptions=True)
                m.JOBS.pop(jid,None)
    asyncio.run(check())

def test_selection_cross_shop_model_comparison():
    from server import mobile_cloud as m
    title="Чайник Polaris PWK 1725 CGLD Wi-Fi с Алисой"
    job={"query":"Чайник wifi Алиса","comparison_kind":"selection","shops":["ozon","wb","ym"],
         "offers":[{"market_id":"ym","title":title,"brand":"Polaris","price":4403,"delivery_days":1}],
         "policy":{"max_days":3}}
    assert m.comparison_kind("Polaris PWK 1725CGLD")=="model"
    assert m.selection_model_code(title)=="PWK 1725CGLD"
    assert m.selection_model_targets(job)==[("ozon","Polaris PWK 1725CGLD","PWK 1725CGLD"),("wb","Polaris PWK 1725CGLD","PWK 1725CGLD")]
    assert not m.selection_candidate_competitive(job,{"price":14003,"delivery_hint":"завтра"},4403)
    job["offers"].append({"market_id":"wb","title":"Polaris PWK 1725CGLD","price":3992,"delivery_days":2,"matched_selection_model":"PWK 1725CGLD"})
    assert m.selection_price_reference(job,3)==3992
    assert sorted(o["price"] for o in m.selection_visible_offers(job,job["offers"]))==[3992,4403]

def test_selection_retains_three_market_prices_for_winning_model():
    from server import mobile_cloud as m
    title="Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой"
    offers=[{"market_id":shop,"title":title,"price":price,"delivery_days":d} for shop,price,d in
            [("ozon",3509,0),("wb",4039,3),("ym",4403,1),("wb",14003,4),("ym",5500,2)]]
    offers[-1]["title"]="Чайник Polaris PWK 1841CGLD Wi-Fi с Алисой"
    job={"query":"Чайник wifi Алиса","comparison_kind":"selection","offers":offers,"policy":{"max_days":3}}
    assert sorted(o["price"] for o in m.selection_visible_offers(job,offers))==[3509,4039,4403,5500]

def test_selection_late_information_is_not_recommended_or_expensive():
    from server import mobile_cloud as m
    title="Чайник wifi Алиса"
    offers=[{"market_id":"wb","title":title,"price":p,"delivery_days":d} for p,d in [(3509,1),(2504,4),(2803,7),(3224,14),(14003,4)]]
    job={"query":title,"comparison_kind":"selection","offers":offers,"policy":{"max_days":3,"allow_late":False}}
    assert [o["price"] for o in m.selection_visible_offers(job,offers)]==[3509,2504,2803,3224]
    assert not m.selection_candidate_competitive(job,{"price":2504,"delivery_hint":"через 4 дня"},3509)
    job["policy"]["allow_late"]=True
    assert [o["price"] for o in m.selection_visible_offers(job,offers)]==[3509,2504,2803]

def test_selection_model_price_frontiers_are_independent():
    from server import mobile_cloud as m
    a="Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой"
    b="Чайник Polaris PWK 1841CGLD Wi-Fi с Алисой"
    offers=[{"market_id":"wb","title":t,"price":p,"delivery_days":d} for t,p,d in [(a,4000,2),(a,14000,2),(b,8200,1),(b,6000,7)]]
    job={"query":"Чайник wifi Алиса","comparison_kind":"selection","offers":offers,"policy":{"max_days":3,"allow_late":True,"discount_percent":20}}
    assert m.selection_model_reference(job,{"title":a},3,"wb")==4000
    assert m.selection_model_reference(job,{"title":b},3,"wb")==8200
    assert m.selection_model_reference(job,{"title":"unknown model"},3,"wb")==0
    assert sorted(o["price"] for o in m.selection_visible_offers(job,offers))==[4000,6000,8200]

def test_smart_bulb_brightness_and_model_followup():
    from server import mobile_cloud as m
    q="яндекс лампочка 1300 лм"
    assert m.obvious_intent("Яндекс лампочка YNDX-00553")=="Яндекс лампочка YNDX-00553"
    good="Умная лампочка Яндекс E27 RGB 1300 лм (YNDX-00553)"
    bad="Умная лампочка Яндекс E27 RGB 806 лм (YNDX-00558)"
    assert m.retail_exact_product(q,good)
    assert not m.retail_exact_product(q,bad)
    assert m.selection_model_code(good)=="YNDX-00553"
    assert m.selection_model_code(bad)=="YNDX-00558"
    job={"query":q,"comparison_kind":"selection","shops":["ozon","wb","ym"],
         "offers":[{"market_id":"ym","title":good,"brand":"Яндекс","price":1014,"delivery_days":3}],"policy":{"max_days":3}}
    assert m.selection_model_targets(job)==[("ozon","Яндекс YNDX-00553","YNDX-00553"),("wb","Яндекс YNDX-00553","YNDX-00553")]

def test_wb_detail_audit_preserves_listing_and_reports_reason(monkeypatch):
    from server import mobile_cloud as m
    class Browser:
        async def start(self): pass
        async def close(self): pass
        async def snapshot(self,url):
            if "/detail.aspx" not in url:
                return {"state":"ok","links":[row(1179910009,4039,"завтра","Polaris PWK 1725CGLD Wi-Fi")],"audit":{}}
            return {"state":"ok","heading":"Polaris PWK 1725CGLD Wi-Fi",
                    "primary_price":0,"detail_delivery":"завтра","purchase_evidence":{"roots":0,"blocks":0}}
    monkeypatch.setattr(m,"CloudBrowser",Browser)
    monkeypatch.setattr(m.semantic_identity,"enabled",lambda _:False)
    job={"query":"Polaris PWK 1725CGLD","state":"running","comparison_kind":"model",
         "markets":{"wb":{"state":"pending","checked":0}},"offers":[],"errors":[]}
    asyncio.run(m.run_deep_market(job,"wb"))
    assert job["offers"][0]["price"]==4039
    assert not job["offers"][0]["verified_detail"]
    assert job["markets"]["wb"]["audit"]["detail_evidence"][0]["purchase_evidence"]["roots"]==0

def test_exact_lamp_code_and_price_delivery_tradeoff():
    from server import mobile_cloud as m
    title="Умная лампочка Яндекс E27 RGB 1300 лм Matter over Wi-Fi (YNDX-00553)"
    assert m.selection_model_code(title)=="YNDX-00553"
    assert m.selection_model_code(title.replace("YNDX-","YNDX‑"))=="YNDX-00553"
    offers=[{"market_id":s,"title":title,"price":p,"delivery_days":d} for s,p,d in
            [("ym",1014,3),("wb",1069,3),("ozon",1154,3),("ym",1170,3),("ozon",1223,0),("ozon",1445,3)]]
    job={"query":"Яндекс лампочка 1300 лм","offers":offers,"policy":{"max_days":3},"comparison_kind":"selection"}
    assert sorted(o["price"] for o in m.selection_visible_offers(job,offers))==[1014,1069,1154,1223]

def test_wb_branded_exact_followup_keeps_real_product_and_rejects_parts():
    from server import mobile_cloud as m
    title="Polaris Чайник электрический стеклянный PWK 1725CGLD Wi-Fi IQ Home"
    assert m.selection_model_brand({"title":title},"PWK 1725CGLD",[])=="Polaris"
    assert m.exact_discovered_listing("Чайник Wifi Алиса","PWK 1725CGLD","Чайник PWK 1725CGLD WIFI IQ Home")
    assert not m.exact_discovered_listing("Чайник Wifi Алиса","PWK 1725CGLD","Арматура подсветки чайника PWK 1725CGLD")
    assert not m.exact_discovered_listing("Чайник Wifi Алиса","PWK 1725CGLD","Polaris PWK 1725CGLD-AP аппликация")

def test_model_comparison_starts_before_slowest_market_finishes(monkeypatch):
    from server import mobile_cloud as m
    async def scenario():
        started=asyncio.Event()
        title="Polaris Чайник PWK 1725CGLD Wi-Fi с Алисой"
        job={"query":"Чайник Wifi Алиса","comparison_kind":"selection","state":"running",
             "shops":["ozon","ym","wb"],"offers":[],"errors":[],
             "markets":{s:{} for s in ("ozon","ym","wb")},"policy":{"max_days":3}}
        async def initial(shop):
            if shop=="ym":
                job["offers"].append({"market_id":"ym","title":title,"price":4403,"delivery_days":1})
            if shop=="wb":
                await asyncio.wait_for(started.wait(),timeout=3)
                job["offers"].append({"market_id":"wb","title":title,"price":4039,"delivery_days":3})
        async def compare(job,targets=None):
            assert targets[0][0]=="ozon"
            job["offers"].append({"market_id":"ozon","title":title,"price":3509,"delivery_days":0})
            started.set()
        monkeypatch.setattr(m,"compare_discovered_model",compare)
        await m.coordinate_market_searches(job,initial)
        assert started.is_set()
    asyncio.run(scenario())

def test_wb_rating_is_not_product_identity():
    from server import mobile_cloud as m
    assert not m.meaningful_detail_heading("4,8")
    assert not m.meaningful_detail_heading("4.7")
    assert not m.meaningful_detail_heading("123456789")
    assert m.meaningful_detail_heading("Polaris PWK 1725CGLD")
    
def test_missing_wb_models_are_not_limited_to_cheapest():
    from server import mobile_cloud as m
    a="Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой"
    b="Чайник Polaris PWK 1841CGLD Wi-Fi с Алисой"
    job={"query":"Чайник Wifi Алиса","comparison_kind":"selection","shops":["ozon","ym","wb"],
         "offers":[{"market_id":"ozon","title":a,"price":3509,"delivery_days":0},
                   {"market_id":"ym","title":b,"price":4776,"delivery_days":1}],"policy":{"max_days":3}}
    targets=m.selection_model_targets(job)
    assert ("wb","Polaris PWK 1725CGLD","PWK 1725CGLD") in targets
    assert ("wb","Polaris PWK 1841CGLD","PWK 1841CGLD") in targets

def test_wb_discovered_model_survives_empty_final_snapshot(monkeypatch):
    from server import mobile_cloud as m
    card={"url":"https://www.wildberries.ru/catalog/1179910009/detail.aspx",
          "title":"Polaris Чайник PWK 1725CGLD Wi-Fi IQ Home",
          "price":4039,"source":"dom","delivery_hint":"завтра"}
    received=[]
    class Browser:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            self.listing_observer([card],True)
            assert received[-1][0]["price"]==4039
            return {"state":"partial","links":[],"audit":{}}
    branch={"query":"Polaris PWK 1725CGLD","markets":{"wb":{}},"offers":[],
            "policy":{"max_days":3},"_publish_model_offers":lambda offers:received.append(list(offers))}
    monkeypatch.setattr(m,"CloudBrowser",Browser)
    asyncio.run(m.wb_discovered_listing_search(branch,"PWK 1725CGLD","Чайник Wifi Алиса"))
    assert branch["offers"][0]["price"]==4039
    assert not branch["offers"][0]["verified_detail"]

def test_category_conflicts_do_not_spend_detail_requests_on_other_products():
    from server import mobile_cloud as m
    assert not m.retail_discovery_candidate("Чайник Wifi Алиса","Умная лампочка Яндекс YNDX-00553 с Алисой Wi-Fi")
    assert m.retail_discovery_candidate("Чайник Wifi Алиса","Polaris PWK 1725CGLD Wi-Fi")
    assert m.retail_discovery_candidate("Чайник Wifi Алиса","Электрочайник с Алисой")
    assert not m.retail_discovery_candidate("Яндекс лампочка 1300 лм","Чайник Яндекс Wi-Fi")
    
def test_detail_pruning_retains_faster_and_unknown_delivery_and_new_models():
    from server import mobile_cloud as m
    a="Polaris PWK 1725CGLD"
    b="Polaris PWK 1841CGLD"
    job={"offers":[{"market_id":"wb","title":a,"price":4039,"delivery_days":3,"url":"a"}]}
    assert m.selection_detail_dominated(job,{"title":a,"price":8000,"delivery_hint":"через 3 дня","url":"b"},"wb")
    assert not m.selection_detail_dominated(job,{"title":a,"price":5191,"delivery_hint":"завтра","url":"b"},"wb")
    assert not m.selection_detail_dominated(job,{"title":b,"price":8200,"delivery_hint":"через 3 дня","url":"b"},"wb")
    assert not m.selection_detail_dominated(job,{"title":a,"price":5000,"url":"b"},"wb")

def test_selection_rejects_globally_dominated_speed_upgrade():
    from server import mobile_cloud as m
    title="Умная лампочка Яндекс YNDX-00553 1300 лм"
    offers=[{"market_id":s,"title":title,"price":p,"delivery_days":d} for s,p,d in
            [("ym",1014,2),("wb",1069,3),("ozon",1154,2),("wb",2575,1),("ozon",1223,0)]]
    job={"query":"Яндекс лампочка 1300 лм","offers":offers,"policy":{"max_days":3},"comparison_kind":"selection"}
    assert sorted(o["price"] for o in m.selection_visible_offers(job,offers))==[1014,1069,1154,1223]

def test_equivalent_search_phrase_and_explicit_features():
    from server import mobile_cloud as m
    assert m.retail_transport_query("Чайник Wifi с Алисой")==m.retail_transport_query("Чайник Wi-Fi Алиса")
    query="Чайник Wi-Fi с Алисой"
    card={"title":"Polaris Чайник PWK 1725CGLD Wi-Fi IQ Home","context":"Работает с Алисой"}
    assert m.retail_card_match(query,card)
    assert m.strong_retail_listing_identity(query,card)
    assert not m.retail_card_match(query,{**card,"context":"Не работает с Алисой"})
    assert not m.retail_card_match(query,{"title":"Чайник Wi-Fi с Алисой","context":"Не работает с Алисой"})
    assert not m.retail_card_match(query,{**card,"context":"Цена 3992 рублей"})
    assert not m.retail_card_match(query,{"title":"Умная лампочка Wi-Fi","context":"Работает с Алисой"})
    assert not m.retail_card_match("Polaris PWK 1725CGLD",{"title":"Чайник Polaris PWK 1841CGLD","context":"PWK 1725CGLD"})
    assert m.exact_discovered_listing("Лампа Яндекс 1300 лм","YNDX-00553","Умная лампочка Яндекс YNDX-00553 E27 1300 лм")
    
def test_missing_models_are_compared_on_all_selected_shops():
    from server import mobile_cloud as m
    a="Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой"
    b="Чайник Polaris PWK 1841CGLD Wi-Fi с Алисой"
    job={"query":"Чайник Wi-Fi с Алисой","comparison_kind":"selection","shops":["ozon","ym","wb"],
         "offers":[{"market_id":"ozon","title":a,"price":3509,"delivery_days":0},
                   {"market_id":"ym","title":b,"price":4776,"delivery_days":1}],"policy":{"max_days":3}}
    targets=m.selection_model_targets(job)
    assert ("ozon","Polaris PWK 1841CGLD","PWK 1841CGLD") in targets
    assert ("ym","Polaris PWK 1725CGLD","PWK 1725CGLD") in targets
    assert targets[0][0]=="wb"

def test_model_batch_reuses_browser_context_and_compares_every_model(monkeypatch):
    from server import mobile_cloud as m
    starts=[];closes=[];queries=[]
    titles=["Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой","Чайник Polaris PWK 1841CGLD Wi-Fi с Алисой"]
    class Browser:
        async def start(self):starts.append(1)
        async def close(self):closes.append(1)
        async def snapshot(self,url):
            title=titles[0] if "1725" in url else titles[1]
            queries.append(url)
            card={"url":"https://www.wildberries.ru/catalog/"+str(123456+len(queries))+"/detail.aspx",
                  "title":title,"price":4000+len(queries),"source":"dom","delivery_hint":"завтра"}
            self.listing_observer([card],True)
            return {"state":"ok","links":[card],"audit":{}}
    monkeypatch.setattr(m,"CloudBrowser",Browser)
    job={"query":"Чайник Wifi Алиса","comparison_kind":"selection","state":"running","shops":["wb","ym"],
         "offers":[{"market_id":"ym","title":t,"url":"https://market.yandex.ru/card/example/"+str(i),"price":5000+i,"delivery_days":1} for i,t in enumerate(titles)],
         "markets":{"wb":{},"ym":{}},"policy":{"max_days":3},"errors":[]}
    asyncio.run(m.compare_discovered_model(job))
    assert len(starts)==len(closes)==1
    assert len(queries)==2
    assert len([o for o in job["offers"] if o["market_id"]=="wb"])==2
    assert len(job["markets"]["wb"]["audit"]["model_comparisons"])==2

def test_targeted_market_search_uses_cached_detail_and_no_full_pipeline(monkeypatch):
    from server import mobile_cloud as m
    title="Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой"
    url="https://market.yandex.ru/card/example/12345678"
    card={"url":url,"title":title,"price":4403,"source":"dom","delivery_hint":"завтра"}
    opened=[]
    class Browser:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,u):
            opened.append(u)
            assert "search" in u
            return {"state":"ok","links":[card],"audit":{}}
    monkeypatch.setattr(m,"CloudBrowser",Browser)
    branch={"query":"Polaris PWK 1725CGLD","markets":{"ym":{}},"offers":[],"policy":{"max_days":3},
            "_detail_cache":{"ym":{url:{"state":"ok","heading":title,"primary_price":4403,"detail_delivery":"завтра"}}}}
    asyncio.run(m.retail_discovered_listing_search(branch,"ym","PWK 1725CGLD","Чайник Wifi Алиса"))
    assert len(opened)==1
    assert branch["offers"][0]["verified_detail"]
    assert branch["markets"]["ym"]["audit"]["detail_reused"]==1
    branch["offers"].clear()
    branch["_detail_access_limited"]={"ym":True}
    asyncio.run(m.retail_discovered_listing_search(branch,"ym","PWK 1725CGLD","Чайник Wifi Алиса"))
    assert not branch["offers"][0]["verified_detail"]
    assert branch["markets"]["ym"]["audit"]["detail_checked"]==0

def test_suspicious_late_unqualified_tile_is_checked_against_real_price(monkeypatch):
    from server import mobile_cloud as m, semantic_identity
    q="Яндекс Станция Мини 3 Про"
    low=row(1581330974,3221,"через 14 дней",q)
    regular=row(1442561058,10470,"послезавтра",q)
    checked=[]
    class Browser:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:return {"state":"ok","links":[low,regular],"audit":{}}
            checked.append(url)
            return {"state":"ok","heading":q,"primary_price":12884 if "1581330974" in url else 10470,
                    "detail_price_source":"wb_visible_buybox","detail_delivery":"послезавтра"}
    monkeypatch.setattr(m,"CloudBrowser",Browser)
    monkeypatch.setattr(semantic_identity,"enabled",lambda s:False)
    job={"query":q,"comparison_kind":"model","state":"running","markets":{"wb":{"checked":0}},
         "offers":[],"errors":[],"policy":{"search_mode":"auto","max_days":3,"allow_late":False}}
    asyncio.run(m.run_deep_market(job,"wb"))
    assert len(checked)==2
    assert sorted(o["price"] for o in job["offers"])==[10470,12884]
    assert all(o["verified_detail"] for o in job["offers"])

def test_listing_observer_caches_identity_until_card_changes(monkeypatch):
    from server import mobile_cloud as m
    title="Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой"
    card=row(1117208352,4039,"завтра",title)
    calls=[]
    original=m.strong_retail_listing_identity
    def check(q,c):
        calls.append(c["price"])
        return original(q,c)
    monkeypatch.setattr(m,"strong_retail_listing_identity",check)
    job={"state":"running","query":"Чайник Wifi Алиса","comparison_kind":"selection","offers":[],"policy":{"max_days":3}}
    observe=m.retail_listing_observer(job,"wb",{}, {})
    observe([card],False)
    for _ in range(10):observe([card],False)
    assert calls==[4039]
    observe([{**card,"price":3992}],False)
    assert calls==[4039,3992]
    assert job["offers"][0]["price"]==3992

def test_model_reconciliation_uses_original_listing_without_duplicate_search():
    from server import mobile_cloud as m
    title="Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой"
    card=row(1179910009,3992,"завтра","Чайник Polaris PWK 1725CGLD Wi-Fi IQ Home")
    other=row(1179910010,1500,"завтра","Чайник Polaris PWK 1841CGLD Wi-Fi")
    seed={"market_id":"ym","title":title,"url":"https://market.yandex.ru/card/example/12345678","price":4403,"delivery_days":1}
    job={"query":"Чайник Wifi Алиса","comparison_kind":"selection","shops":["wb","ym"],
         "offers":[seed],"markets":{"wb":{},"ym":{}},"policy":{"max_days":3},
         "_listing_ledgers":{"wb":[card,other]}}
    assert len(m.selection_model_targets(job))==1
    m.reconcile_discovered_listings(job)
    assert m.selection_model_targets(job)==[]
    assert [o["price"] for o in job["offers"] if o["market_id"]=="wb"]==[3992]
    assert not job["offers"][-1]["verified_detail"]

def test_selection_does_not_run_nli_on_insufficient_listing_but_checks_detail(monkeypatch):
    from server import mobile_cloud as m, semantic_identity
    query="Чайник Wifi Алиса"
    title="Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой"
    card=row(1179910009,3992,"завтра","Чайник Polaris PWK 1725CGLD")
    called=[]
    detail=[]
    class Browser:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:return {"state":"ok","links":[card],"audit":{}}
            detail.append(url)
            return {"state":"ok","heading":title,"primary_price":3992,"detail_price_source":"wb_visible_buybox","detail_delivery":"завтра"}
    async def assess(q,rows):
        called.extend(rows)
        return ["match"]*len(rows)
    monkeypatch.setattr(m,"CloudBrowser",Browser)
    monkeypatch.setattr(semantic_identity,"enabled",lambda s:True)
    monkeypatch.setattr(semantic_identity,"assess",assess)
    job={"query":query,"comparison_kind":"selection","state":"running","markets":{"wb":{"checked":0}},
         "offers":[],"errors":[],"policy":{"search_mode":"auto","max_days":3}}
    asyncio.run(m.run_deep_market(job,"wb"))
    assert not called
    assert len(detail)==1
    assert job["offers"][0]["verified_detail"]
    assert job["markets"]["wb"]["identity_deferred_cards"]==1

def test_resource_audit_records_peaks_and_counter_deltas():
    from server.mobile_cloud import update_resource_audit
    audit={}
    update_resource_audit(audit,{"container_memory_bytes":100,"host_available_bytes":500,"cpu_usage_usec":200,"memory_event_oom_kill":2})
    update_resource_audit(audit,{"container_memory_bytes":250,"host_available_bytes":300,"cpu_usage_usec":350,"memory_event_oom_kill":3},17)
    update_resource_audit(audit,{"container_memory_bytes":110,"host_available_bytes":450,"cpu_usage_usec":400,"memory_event_oom_kill":3},2)
    assert audit["samples"]==3
    assert audit["container_memory_peak_bytes"]==250
    assert audit["host_available_min_bytes"]==300
    assert audit["event_loop_lag_max_ms"]==17
    assert audit["cpu_usage_usec_delta"]==200
    assert audit["memory_event_oom_kill_delta"]==1

def test_targeted_model_observer_avoids_rechecking_unchanged_cards(monkeypatch):
    from server import mobile_cloud as m
    title="Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой"
    card=row(1179910009,4039,"завтра",title)
    published=[]
    class Browser:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            for _ in range(10):self.listing_observer([card],True)
            updated={**card,"price":3992}
            self.listing_observer([updated],True)
            return {"state":"ok","links":[updated],"audit":{}}
    monkeypatch.setattr(m,"CloudBrowser",Browser)
    branch={"query":"Polaris PWK 1725CGLD","markets":{"wb":{}},"offers":[],"policy":{"max_days":3},
            "_publish_model_offers":lambda offers:published.append([o["price"] for o in offers])}
    asyncio.run(m.retail_discovered_listing_search(branch,"wb","PWK 1725CGLD","Чайник Wifi Алиса"))
    assert published==[[4039],[3992]]
    assert branch["markets"]["wb"]["audit"]["matching_cache_reuses"]>=9

def test_generic_sold_object_and_quantity_constraints():
    from server import mobile_cloud as m
    cases=[
        ("Пины для кроксов","Пины для кроксов 10 шт","Кроксы с пины для украшения"),
        ("Сменные кассеты Gillette ProGlide","Сменные кассеты Gillette ProGlide 4 шт","Бритва Gillette ProGlide"),
        ("Антистресс хинкаль","Игрушка антистресс хинкаль","Замороженные хинкали"),
        ("Кабель для принтера","Кабель для принтера","Принтер с кабель для подключения"),
    ]
    for q,good,bad in cases:
        assert m.retail_exact_product(q,good),q
        assert not m.retail_exact_product(q,bad),q
    assert not m.retail_exact_product("Кассеты Gillette ProGlide 4 шт","Кассеты Gillette ProGlide 4 лезвия 8 шт")
    assert not m.retail_exact_product("Набор карандашей 4 шт","Набор карандашей 4 цвета 8 шт")
    assert m.retail_exact_product("Набор карандашей 4 шт","Набор карандашей 4 шт")


def test_ozon_generic_retrieval_retry_keeps_identity_gate(monkeypatch):
    from server import mobile_cloud as m
    monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL","http://test")
    calls=[]
    async def variants(query):return ["Пины для обуви"]
    monkeypatch.setattr(m,"alternate_search_phrases",variants)
    async def progressive(job,state,match,legacy):
        calls.append(job["query"])
        state.update(state="partial",candidates=0,audit={"source":"ozon_mcp"})
        if len(calls)==2:
            assert match(job["query"],"Пины для кроксов 8 шт")
            assert not match(job["query"],"Кроксы с пины")
            job["offers"].append({"market_id":"ozon","price":1500})
    monkeypatch.setattr(r,"run_ozon_progressive",progressive)
    job={"query":"Пины для кроксов","state":"running","markets":{"ozon":{}},"offers":[]}
    asyncio.run(m.run_market(job,"ozon"))
    assert calls==["Пины для кроксов","Пины для обуви"]
    assert job["offers"][0]["price"]==1500

def test_ozon_known_delivery_survives_unknown_fee_and_reports_rejections(monkeypatch):
    import json,httpx
    async def check():
        good={"name":Q,"url":"https://www.ozon.ru/product/123456789/","price":1116,
              "delivery":{"days":2,"fee":None,"date":"послезавтра"}}
        unknown={**good,"url":"https://www.ozon.ru/product/123456790/","delivery":{"days":None,"fee":0}}
        wrong={**good,"url":"https://www.ozon.ru/product/123456791/","name":"wrong"}
        def handler(req):
            if req.url.path=="/health":return httpx.Response(200,json={"streaming":True})
            return httpx.Response(200,json={"offers":[good,unknown,wrong],"audit":{"candidates":3,"checked":3}})
        original=httpx.AsyncClient
        monkeypatch.setattr(httpx,"AsyncClient",lambda **kw:original(transport=httpx.MockTransport(handler),**kw))
        monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL","http://worker")
        async def legacy(*args):raise AssertionError("legacy")
        job={"query":Q,"state":"running","offers":[],"errors":[]}
        state={}
        await r.run_ozon_progressive(job,state,lambda q,t:q==t,legacy)
        assert len(job["offers"])==1
        assert job["offers"][0]["delivery_fee"] is None
        assert job["offers"][0]["total_price"] is None
        assert state["audit"]["offers_received"]==3
        assert state["audit"]["offer_rejections"]=={"unknown_delivery":1,"identity":1}
    asyncio.run(check())

def test_public_catalog_publishes_first_page_before_later_pages(monkeypatch):
    import threading
    from server import mobile_cloud as m
    async def check():
        release=threading.Event()
        first={"url":"https://www.ozon.ru/product/item-123456789/","title":Q,"price":12000,"delivery_hint":"завтра","source":"public_ssr"}
        cheap={**first,"url":"https://www.ozon.ru/product/item-123456790/","price":11500}
        def fetch(url,**kw):
            assert "ozon.ru" in url
            kw["on_page"]([first])
            assert release.wait(5)
            kw["on_page"]([cheap])
            return {"links":[first,cheap],"audit":{}}
        monkeypatch.setattr(r,"fetch_public_search_html",fetch)
        job={"query":Q,"state":"running","offers":[],"policy":{"max_days":3}}
        state={}
        task=asyncio.create_task(r.run_public_catalog(job,state,"ozon",m.retail_exact_product))
        try:
            for _ in range(50):
                if job["offers"]:break
                await asyncio.sleep(.02)
            assert job["offers"][0]["price"]==12000
            assert not job["offers"][0]["verified_detail"]
            assert not task.done()
            release.set()
            await asyncio.wait_for(task,2)
            assert min(o["price"] for o in job["offers"])==11500
            assert state["audit"]["first_offer_seconds"]<state["audit"]["seconds"]
        finally:
            release.set()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(check())


def test_independent_ozon_catalog_publishes_while_worker_pending(monkeypatch):
    from server import mobile_cloud as m
    async def check():
        release=asyncio.Event()
        url="https://www.ozon.ru/product/item-123456789/"
        async def html(job,state,shop,match):
            job["offers"].append({"market_id":shop,"url":url,"price":12000,"delivery_days":2,"verified_detail":False})
            state.update(state="partial",audit={"source":"public_catalog"})
        async def worker(job):
            await release.wait()
            job["offers"].append({"market_id":"ozon","url":url.rstrip("/"),"price":11700,"delivery_days":1,"verified_detail":True})
            job["markets"]["ozon"].update(state="partial",audit={"source":"ozon_mcp"})
        monkeypatch.setattr(r,"run_public_catalog",html)
        job={"query":Q,"state":"running","offers":[],"markets":{"ozon":{}},"policy":{"max_days":3},"errors":[]}
        task=asyncio.create_task(m.run_parallel_retail(job,"ozon",None,deep_runner=worker))
        try:
            for _ in range(50):
                if job["offers"]:break
                await asyncio.sleep(.02)
            assert job["offers"][0]["price"]==12000
            assert not task.done()
            release.set()
            await asyncio.wait_for(task,2)
            assert len(job["offers"])==1
            assert job["offers"][0]["price"]==11700
            assert job["offers"][0]["verified_detail"]
        finally:
            release.set()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(check())

def test_storefront_spelling_repair_preserves_numbers_and_other_terms():
    from server import mobile_cloud as m
    from urllib.parse import quote
    base="https://market.yandex.ru/search?text="
    assert m.spelling_from_store_url("Лезвия gilette proglide","ym",base+quote("Лезвия gillette proglide"))=="Лезвия gillette proglide"
    assert not m.spelling_from_store_url("Лезвия gilette proglide 4 шт","ym",base+quote("Лезвия gillette proglide 8 шт"))
    assert not m.spelling_from_store_url("Пины для кроксов","ym",base+quote("Кроксы"))
    assert not m.spelling_from_store_url("Лезвия gilette proglide","ym","https://example.com/search?text="+quote("Лезвия gillette proglide"))


def test_catalog_spelling_uses_evidence_without_brand_dictionary():
    from server import mobile_cloud as m
    q="Лезвия gilette proglide"
    rows=[{"url":"https://www.wildberries.ru/catalog/"+str(i)+"/detail.aspx","title":"Сменные кассеты Gillette ProGlide "+str(i)+" шт"} for i in (4,8,12)]
    corrected,support=m.spelling_from_cards(q,rows)
    assert corrected=="Лезвия gillette proglide"
    assert support==3
    assert m.spelling_from_cards(q,rows[:2])==("",0)
    assert m.spelling_from_cards(q,rows+[{"url":"other","title":"Лезвия Gilette Proglide"}])==("",0)
    # Different spellings with plausible evidence must remain ambiguous.
    assert m.spelling_from_cards(q,rows+[{"url":"other","title":"Лезвия Gilett Proglide"}])==("",0)
    assert m.spelling_from_cards("Пылесос AB1234",rows)==("",0)


def test_empty_ozon_retries_observed_spelling_while_other_shop_running():
    from server import mobile_cloud as m
    async def check():
        corrected="Лезвия gillette proglide"
        started=asyncio.Event()
        release=asyncio.Event()
        job={"query":"Лезвия gilette proglide","original_query":"Лезвия gilette proglide",
             "state":"running","shops":["ozon","ym"],"comparison_kind":"selection","offers":[],
             "markets":{"ozon":{},"ym":{}},"errors":[],"policy":{"max_days":3}}
        async def initial(shop):
            if shop=="ozon":job["markets"][shop].update(state="partial",candidates=0)
            else:
                job["_query_spelling"].update(query=corrected,source="storefront_correction",shop="ym")
                await release.wait()
        async def retry(shop,branch):
            assert shop=="ozon" and branch["query"]==corrected
            branch["offers"].append({"market_id":"ozon","title":"Лезвия Gillette ProGlide","url":"https://www.ozon.ru/product/123456789/","price":1500,"delivery_days":1})
            branch["markets"][shop].update(state="partial",audit={})
            started.set()
        task=asyncio.create_task(m.coordinate_market_searches(job,initial,corrected_search=retry))
        try:
            await asyncio.wait_for(started.wait(),2)
            assert not task.done()
            release.set()
            await asyncio.wait_for(task,2)
            assert job["query"]=="Лезвия gilette proglide"
            assert job["offers"][0]["price"]==1500
        finally:
            release.set()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(check())

def test_storefront_repair_is_available_before_listing_completes():
    from server import mobile_cloud as m
    from urllib.parse import quote
    q="Кассеты gilette proglide"
    corrected="Кассеты gillette proglide"
    job={"query":q,"original_query":q,"_query_spelling":{},"state":"running","comparison_kind":"selection","offers":[],"policy":{"max_days":3}}
    card={"url":"https://market.yandex.ru/card/example/12345678","title":"Кассеты Gillette ProGlide 4 шт","price":1500,"delivery_hint":"завтра","source":"dom"}
    observe=m.retail_listing_observer(job,"ym",{}, {},bounded=False,url_provider=lambda:"https://market.yandex.ru/search?text="+quote(corrected))
    observe([card],False)
    assert job["_query_spelling"]["query"]==corrected
    assert job["offers"][0]["price"]==1500
    assert job["query"]==q


def test_small_host_does_not_auto_overcommit_browser_slots(monkeypatch):
    from server import cloud_browser as c
    monkeypatch.setenv("CLOUD_BROWSER_PARALLEL","2")
    monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL","http://worker")
    monkeypatch.delenv("CLOUD_RETAIL_BROWSER_PARALLEL",raising=False)
    monkeypatch.setattr(c,"host_memory_bytes",lambda:4*1024**3)
    assert c.browser_parallelism()==1
    monkeypatch.setattr(c,"host_memory_bytes",lambda:8*1024**3)
    assert c.browser_parallelism()==2
    monkeypatch.setenv("CLOUD_RETAIL_BROWSER_PARALLEL","2")
    monkeypatch.setattr(c,"host_memory_bytes",lambda:4*1024**3)
    assert c.browser_parallelism()==2


def test_storefront_correction_retries_all_empty_accessible_markets_once():
    from server import mobile_cloud as m
    async def check():
        query="Кассеты gilette proglide"
        corrected="Кассеты gillette proglide"
        shops=["ozon","wb","ym"]
        job={"query":query,"original_query":query,"state":"running","shops":shops,
             "comparison_kind":"model","offers":[],"markets":{s:{} for s in shops},
             "errors":[],"policy":{"max_days":3}}
        retried=[]
        async def initial(shop):
            job["markets"][shop].update(state="blocked" if shop=="ym" else "partial")
            if shop=="ym":
                job["_query_spelling"].update(query=corrected,source="storefront_correction",shop="ym")
        async def retry(shop,branch):
            retried.append(shop)
            assert branch["query"]==corrected
            branch["markets"][shop].update(state="partial")
        await asyncio.wait_for(m.coordinate_market_searches(job,initial,corrected_search=retry),2)
        assert sorted(retried)==["ozon","wb"]
        assert job["query"]==query
        assert set(job["timings"]["spelling_retries"])=={"ozon","wb"}
    asyncio.run(check())


def test_busy_ozon_worker_has_bounded_wait_and_no_duplicate_search(monkeypatch):
    import httpx
    async def check():
        calls=[]
        def handler(req):
            calls.append(req.url.path)
            return httpx.Response(200,json={"busy":True})
        original=httpx.AsyncClient
        monkeypatch.setattr(httpx,"AsyncClient",lambda **kw:original(transport=httpx.MockTransport(handler),**kw))
        monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL","http://worker")
        class Clock:
            def __init__(self):self.now=0
            def monotonic(self):
                self.now+=21
                return self.now
        monkeypatch.setattr(r,"time",Clock())
        async def legacy(*args):raise AssertionError("Busy worker must not receive new search")
        state={}
        await r.run_ozon_progressive({"query":Q,"state":"running"},state,lambda q,t:q==t,legacy)
        assert state["failure_type"]=="sidecar_busy_timeout"
        assert state["coverage_complete"] is False
        assert calls==["/health"]
    asyncio.run(check())


def test_public_catalog_uses_corrected_storefront_url_on_first_page(monkeypatch):
    from urllib.parse import quote
    from server import mobile_cloud as m
    query="Кассеты gilette proglide"
    corrected="Кассеты gillette proglide"
    card={"url":"https://market.yandex.ru/card/example/12345678","title":"Кассеты Gillette ProGlide 4 шт",
          "price":1500,"delivery_hint":"завтра","source":"public_ssr",
          "storefront_search_url":"https://market.yandex.ru/search?text="+quote(corrected)}
    def fetch(url,**kwargs):
        kwargs["on_page"]([card])
        return {"links":[card],"audit":{}}
    monkeypatch.setattr(r,"fetch_public_search_html",fetch)
    job={"query":query,"original_query":query,"_query_spelling":{},"state":"running",
         "comparison_kind":"selection","offers":[],"policy":{"max_days":3}}
    asyncio.run(r.run_public_catalog(job,{},"ym",m.retail_exact_product))
    assert job["_query_spelling"]["query"]==corrected
    assert job["offers"][0]["price"]==1500


def test_auto_selection_reuses_initial_ledgers_without_full_model_fanout(monkeypatch):
    from server import mobile_cloud as m
    title="Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой"
    job={"query":"Чайник Wifi Алиса","comparison_kind":"selection","state":"running",
         "shops":["ozon","ym","wb"],"offers":[],"errors":[],
         "markets":{s:{} for s in ("ozon","ym","wb")},"policy":{"max_days":3,"search_mode":"auto"}}
    async def initial(shop):
        if shop=="ym":
            job["offers"].append({"market_id":shop,"title":title,"price":4403,"delivery_days":1})
        job["markets"][shop]["state"]="partial"
    async def compare(*args):raise AssertionError("Automatic mode must not repeat full searches per model")
    monkeypatch.setattr(m,"compare_discovered_model",compare)
    asyncio.run(m.coordinate_market_searches(job,initial))
    assert job["timings"]["model_lookups_deferred"]==2
    assert job["offers"][0]["price"]==4403


def test_auto_browser_discovery_before_details_on_shared_slot(monkeypatch):
    from server import mobile_cloud as m, semantic_identity
    async def scenario():
        slots=asyncio.Semaphore(1)
        order=[]
        class Browser:
            def __init__(self):self.acquired=False
            async def start(self):
                await slots.acquire()
                self.acquired=True
            async def close(self):
                if self.acquired:
                    self.acquired=False
                    slots.release()
            async def snapshot(self,url):
                shop="wb" if "wildberries" in url else "ym"
                order.append((shop,"listing" if "search" in url else "detail"))
                if "search" in url:
                    c=row(123456789,12000,"завтра")
                    if shop=="ym":c["url"]="https://market.yandex.ru/card/example/12345678"
                    return {"state":"ok","links":[c],"audit":{}}
                return {"state":"ok","heading":Q,"primary_price":12000,
                        "detail_price_source":"wb_visible_buybox","detail_delivery":"завтра"}
        monkeypatch.setattr(m,"CloudBrowser",Browser)
        monkeypatch.setattr(semantic_identity,"enabled",lambda s:False)
        events={s:asyncio.Event() for s in ("wb","ym")}
        job={"query":Q,"state":"running","comparison_kind":"model","offers":[],"errors":[],
             "markets":{s:{"checked":0} for s in events},"_browser_discovery":events,
             "policy":{"search_mode":"auto","max_days":3}}
        await asyncio.wait_for(asyncio.gather(m.run_deep_market(job,"wb"),m.run_deep_market(job,"ym")),2)
        assert [x[1] for x in order[:2]]==["listing","listing"]
        assert sum(x[1]=="listing" for x in order)==2
        assert {o["market_id"] for o in job["offers"]}=={"wb","ym"}
        assert slots._value==1
    asyncio.run(scenario())


def test_browser_close_releases_driver_after_context_failure():
    from server.cloud_browser import CloudBrowser
    async def scenario():
        calls=[]
        class BrokenContext:
            async def close(self):
                calls.append("context")
                raise RuntimeError("disconnected")
        class Browser:
            async def close(self):calls.append("browser")
        class Driver:
            async def stop(self):calls.append("driver")
        e=CloudBrowser()
        e.context=BrokenContext()
        e.browser=Browser()
        e.playwright=Driver()
        await e.close()
        assert calls==["context","browser","driver"]
        assert e.context is None and e.browser is None and e.playwright is None
        assert e.close_failures==["close:RuntimeError"]
    asyncio.run(scenario())


def test_auto_accessible_ozon_compares_distinct_observed_models_without_repeating(monkeypatch):
    from server import mobile_cloud as m
    a="Чайник Polaris PWK 1725CGLD Wi-Fi с Алисой"
    b="Чайник Polaris PWK 1841CGLD Wi-Fi с Алисой"
    async def scenario():
        job={"query":"Чайник Wi-Fi с Алисой","comparison_kind":"selection","state":"running",
             "shops":["ozon","ym","wb"],"offers":[],"errors":[],
             "markets":{s:{} for s in ("ozon","ym","wb")},"policy":{"max_days":3,"search_mode":"auto"}}
        calls=[]
        async def initial(shop):
            job["markets"][shop].update(state="partial",audit={"deep":{"scanned":185}} if shop=="ozon" else {})
            if shop=="ym":
                job["offers"].extend([{"market_id":"ym","title":a,"price":4403,"delivery_days":1},
                                      {"market_id":"ym","title":b,"price":4776,"delivery_days":1}])
        async def compare(job,targets):
            calls.extend(targets)
            # Even an empty result must not cause another lookup of the same model.
        monkeypatch.setattr(m,"compare_discovered_model",compare)
        await asyncio.wait_for(m.coordinate_market_searches(job,initial),2)
        assert calls==[("ozon","Polaris PWK 1725CGLD","PWK 1725CGLD"),("ozon","Polaris PWK 1841CGLD","PWK 1841CGLD")]
        assert len(job["offers"])==2
    asyncio.run(scenario())


def test_auto_selection_discovery_yields_to_detail_even_when_listing_keeps_growing(monkeypatch):
    from server import mobile_cloud as m
    query="Чайник Wifi Алиса"
    now=[0.0]
    monkeypatch.setattr(m.time,"monotonic",lambda:now[0])
    job={"state":"running","query":query,"comparison_kind":"selection","offers":[],
         "policy":{"search_mode":"auto","max_days":3}}
    state={}
    observer=m.retail_listing_observer(job,"wb",state,{})
    cards=[]
    for i in range(7):
        now[0]=float(i)
        cards.append(row(123456780+i,3000-i*10,"завтра","Чайник WiFi с Алисой"))
        stopped=observer(cards,True)
        assert stopped==(i==6)
    assert state["auto_discovery_slice"]
    assert state["listing_timely_matches"]==7
    assert min(o["price"] for o in job["offers"])==2940
    assert state["coverage_complete"] is False


def test_auto_discovery_with_only_unknown_delivery_still_yields(monkeypatch):
    from server import mobile_cloud as m
    now=[0.0]
    monkeypatch.setattr(m.time,"monotonic",lambda:now[0])
    job={"query":"Чайник WiFi Алиса","comparison_kind":"selection","state":"running","offers":[],
         "policy":{"search_mode":"auto","max_days":3}}
    state={}
    observe=m.retail_listing_observer(job,"wb",state,{})
    cards=[row(123456789,3000,"","Чайник WiFi с Алисой")]
    assert not observe(cards,False)
    now[0]=6.1
    assert observe(cards,False)
    assert state["listing_unknown_delivery_matches"]==1
    assert not job["offers"]


def test_local_model_is_explicitly_configured_and_rewrite_cannot_add_units(monkeypatch):
    from server import mobile_cloud as m, agent
    monkeypatch.setenv("MARKETRADAR_AI_PROVIDER","local")
    monkeypatch.delenv("MARKETRADAR_LOCAL_AI_URL",raising=False)
    assert not m.query_model_available()
    monkeypatch.setenv("MARKETRADAR_LOCAL_AI_URL","http://private-inference:8080")
    assert m.query_model_available()
    async def invent(*args):return m.QueryIntent(search_query="Кружка 350 мл",confident=True)
    monkeypatch.setattr(agent,"model_json",invent)
    assert asyncio.run(m.interpret_query("Кружка 350"))==("Кружка 350","literal")


def test_general_numeric_constraints_cannot_be_changed_or_invented():
    from server import mobile_cloud as m
    assert m.general_specs("Кабель 3 м")==m.general_specs("Кабель 300 см")
    assert m.general_specs("Кружка 350 ml")==m.general_specs("Кружка 350 мл")
    assert m.retail_identity_evidence("Кружка 350 мл","Кружка 350 г")=="unknown"
    assert m.retail_identity_evidence("Кружка 350 мл","Кружка 250 мл")=="conflict"


def test_auto_wb_checks_first_promising_detail_during_discovery_and_reuses_it(monkeypatch):
    from server import mobile_cloud as m, semantic_identity
    calls=[]
    title="Чайник WiFi с Алисой"
    card=row(123456789,3000,"завтра",title)
    class Browser:
        async def start(self):pass
        async def close(self):pass
        async def snapshot(self,url):
            if "search" in url:
                calls.append("listing_start")
                self.listing_observer([card],True)
                for _ in range(5):await asyncio.sleep(0)
                assert "detail" in calls
                calls.append("listing_end")
                return {"state":"ok","links":[card],"audit":{}}
            calls.append("detail")
            return {"state":"ok","heading":title,"primary_price":3000,"detail_price_source":"wb_visible_buybox","detail_delivery":"завтра"}
    monkeypatch.setattr(m,"CloudBrowser",Browser)
    monkeypatch.setattr(semantic_identity,"enabled",lambda s:False)
    job={"query":"Чайник WiFi Алиса","comparison_kind":"selection","state":"running","offers":[],"errors":[],
         "markets":{"wb":{"checked":0}},"policy":{"search_mode":"auto","max_days":3}}
    asyncio.run(m.run_deep_market(job,"wb"))
    assert calls==["listing_start","detail","listing_end"]
    assert job["offers"][0]["verified_detail"]
    assert job["markets"]["wb"]["audit"]["early_detail"]["verified"]==1
    assert job["markets"]["wb"]["audit"]["detail_reused"]==1


def test_named_retrieval_phrase_never_changes_identity_or_numbers():
    from server import mobile_cloud as m
    assert m.named_product_retrieval_phrase("Лезвия Gillette ProGlide")=="Gillette ProGlide"
    assert m.named_product_retrieval_phrase("Крепление Logitech StreamCam")=="Logitech StreamCam"
    assert not m.named_product_retrieval_phrase("Лезвия Gillette ProGlide 8 шт")
    assert not m.named_product_retrieval_phrase("Чайник Wifi Алиса")
    assert not m.retail_exact_product("Лезвия Gillette ProGlide","Станок Gillette ProGlide")
    assert not m.retail_exact_product("Крепление Logitech StreamCam","Веб-камера Logitech StreamCam")


def test_ozon_live_spelling_update_changes_identity_gate_without_removing_product_type(monkeypatch):
    from server import mobile_cloud as m
    import httpx
    monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL","http://worker")
    original="Лезвия gilette proglide"
    corrected="Лезвия gillette proglide"
    calls=[]
    good={"name":"Лезвия Gillette ProGlide 8 шт","url":"https://www.ozon.ru/product/123456789/","price":1500,
          "delivery":{"days":1,"fee":0,"date":"завтра"}}
    wrong={**good,"name":"Станок Gillette ProGlide","url":"https://www.ozon.ru/product/123456790/"}
    job={"query":original,"original_query":original,"_query_spelling":{},"comparison_kind":"selection",
         "state":"running","markets":{"ozon":{}},"offers":[],"errors":[],"policy":{"search_mode":"auto"}}
    def handler(req):
        if req.url.path=="/health":return httpx.Response(200,json={"streaming":True,"comparisonKinds":["selection","model"],"identityContext":True})
        import json
        calls.append(json.loads(req.content)["query"])
        if len(calls)==1:
            job["_query_spelling"].update(query=corrected,source="observed_spelling")
            return httpx.Response(200,json={"offers":[],"audit":{"scanned":180,"candidates":0,"comparisonKind":"selection"}})
        return httpx.Response(200,json={"offers":[good,wrong],"audit":{"scanned":100,"candidates":2,"comparisonKind":"selection"}})
    client=httpx.AsyncClient
    monkeypatch.setattr(httpx,"AsyncClient",lambda **kw:client(transport=httpx.MockTransport(handler),**kw))
    asyncio.run(m.run_market(job,"ozon"))
    assert calls==[original,"gillette proglide"]
    assert [o["url"] for o in job["offers"]]==[good["url"]]
    audit=job["markets"]["ozon"]["audit"]
    assert audit["identity_query"]==corrected
    assert audit["offer_rejections"]=={"identity":1}
    assert audit["rejection_examples"][0]["title"]==wrong["name"]
    assert audit["rejection_examples"][0]["missing_terms"]==["лезвия"]
    assert job["query"]==original
