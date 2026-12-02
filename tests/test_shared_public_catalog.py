import asyncio
import threading
from server import retail_fast as r,mobile_cloud as m

def test_browser_fallback_joins_same_public_catalog_stream(monkeypatch):
    async def scenario():
        started=threading.Event()
        release=threading.Event()
        calls=[]
        q="Устройство Novex ABX-4172"
        row={"url":"https://market.yandex.ru/card/example/12345678","title":q,"price":1199,
             "source":"public_ssr","delivery_hint":"завтра"}
        def fetch(url,**kw):
            calls.append(url)
            started.set()
            kw["on_page"]([row])
            assert release.wait(5)
            return {"links":[row],"audit":{"source":"public_html","first_page_available":True,"pages_visited":[1],"sort_requested":True}}
        monkeypatch.setattr(r,"fetch_public_search_html",fetch)
        job={"query":q,"offers":[],"state":"running","policy":{"max_days":3},"_public_catalog_tasks":{}}
        state={}
        first=asyncio.create_task(r.run_public_catalog(job,state,"ym",m.retail_exact_product))
        try:
            assert await asyncio.to_thread(started.wait,2)
            for _ in range(20):
                if job["offers"]:break
                await asyncio.sleep(.01)
            assert job["offers"][0]["price"]==1199 and not first.done()
            second=asyncio.create_task(r.reuse_public_catalog(job,calls[0]))
            await asyncio.sleep(.01)
            assert len(calls)==1 and not second.done()
            release.set()
            result=await second
            result["audit"]["browser_only"]=True
            await first
            assert "browser_only" not in state["audit"]["public_html"]
            assert len(calls)==1
            assert result["audit"]["first_page_available"]
            assert state["audit"]["public_html"]["first_page_available"]
        finally:
            release.set()
            await asyncio.gather(first,return_exceptions=True)
    asyncio.run(scenario())

def test_different_queries_do_not_share_catalog_results(monkeypatch):
    async def scenario():
        urls=[]
        def fetch(url,**kwargs):
            urls.append(url);return {"links":[]}
        monkeypatch.setattr(r,"fetch_public_search_html",fetch)
        job={"_public_catalog_tasks":{}}
        a="https://market.yandex.ru/search?text=one&how=aprice"
        b="https://market.yandex.ru/search?text=two&how=aprice"
        task=asyncio.create_task(asyncio.to_thread(fetch,a))
        job["_public_catalog_tasks"][r.sorted_search_url(a)]=task
        await r.reuse_public_catalog(job,b)
        await task
        assert set(urls)=={a,r.sorted_search_url(b)}
    asyncio.run(scenario())


def test_storefront_rate_limit_stops_new_pagination_requests(monkeypatch):
    from urllib.error import HTTPError
    import urllib.request
    from server.public_html import fetch_public_search_html
    calls=[]
    def limited(request,**kw):
        calls.append(request.full_url)
        raise HTTPError(request.full_url,429,"Too Many Requests",{},None)
    monkeypatch.setattr(urllib.request,"urlopen",limited)
    result=fetch_public_search_html("https://market.yandex.ru/search?text=test&how=aprice",max_pages=6)
    assert len(calls)==1
    assert result["state"]=="blocked" and not result["links"]
    assert result["audit"]["rate_limited"]
    assert result["audit"]["pages_unattempted"]==[2,3,4,5,6]
    assert not result["coverage_complete"]
