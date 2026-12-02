import asyncio
from server import human_navigation as n

def test_interrupted_navigation_recovers_only_same_query(monkeypatch):
    target="https://www.wildberries.ru/catalog/0/search.aspx?search=example&sort=priceup"
    class Response:
        status=498
    class Page:
        url="about:blank"
        async def goto(self,url,**kwargs):
            self.url=url
            if url==target:raise RuntimeError("net::ERR_ABORTED")
            return Response()
        async def title(self):return "Denied"
        async def wait_for_timeout(self,ms):pass
    async def run():
        seen=[]
        async def capture(page):seen.append(page.url)
        response,audit=await n.open_search_via_ui(Page(),"Wildberries",target,on_native_results=capture)
        assert response is None and audit["navigation_interrupted"]
        assert not audit["search_ui_submitted"] and not audit["sort_ui_selected"]
        assert seen==[target]
    asyncio.run(run())
