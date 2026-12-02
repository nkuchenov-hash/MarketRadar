import asyncio,json,httpx
from server import mobile_cloud as m,retail_fast as r

def test_explicit_compatible_card_with_literal_title_is_not_original():
    q="Фильтр Northwind ZX-602"
    a={"title":q,"brand":"Northwind","manufacturer_model":"ZX-602","category":"Фильтры",
       "identity_metadata_source":"product_record","price":1500,"delivery_days":1}
    b={"title":"Фильтр Northwind ZX-602 Other, 4 шт","brand":"Other","manufacturer_model":"O-3",
       "category":"Фильтры","compatible_models":["Northwind ZX-602"],"identity_metadata_source":"product_record",
       "price":1000,"url":"https://www.wildberries.ru/catalog/123456789/detail.aspx","source":"network","delivery_days":1}
    assert m.retail_identity_evidence(q,b["title"])=="match"
    assert not m.retail_card_match(q,b)
    job={"query":q,"offers":[a]}
    r.retain_comparison_candidate(job,"wb",b,q)
    cmp=m.purchase_comparison(job,job["offers"],list(job["_unresolved_catalog"].values()))
    assert len(cmp["matched"])==1
    assert cmp["compatible"][0]["unit_price"]==250
    assert not m.declared_compatible(q,{**b,"category":"Приборы"},a)

def test_ozon_reassesses_already_received_offer_on_observed_correction(monkeypatch):
    async def scenario():
        q="Фильтр Northwnd ZX-602"
        corrected="Фильтр Northwind ZX-602"
        job={"query":q,"state":"running","offers":[],"errors":[],"_query_spelling":{}}
        row={"name":corrected,"url":"https://www.ozon.ru/product/123456789/","price":1500,
             "delivery":{"days":1,"date":"завтра","fee":0}}
        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield (json.dumps({"event":"offer","offer":row})+"\n").encode()
                job["_query_spelling"]["query"]=corrected
                yield (json.dumps({"event":"done","result":{"offers":[],"audit":{"candidates":1,"checked":1}}})+"\n").encode()
        def handler(req):
            if req.url.path=="/health":return httpx.Response(200,json={"streaming":True})
            return httpx.Response(200,headers={"content-type":"application/x-ndjson"},stream=Body())
        client=httpx.AsyncClient
        monkeypatch.setattr(httpx,"AsyncClient",lambda **kw:client(transport=httpx.MockTransport(handler),**kw))
        monkeypatch.setenv("MARKETRADAR_OZON_MCP_URL","http://worker")
        async def legacy(*args):raise AssertionError("legacy")
        state={}
        await r.run_ozon_progressive(job,state,lambda q,t:q==t,legacy)
        assert [o["price"] for o in job["offers"]]==[1500]
        assert state["audit"]["offers_received"]==1
        assert state["audit"]["offer_rejections"]=={}
    asyncio.run(scenario())

def test_ambiguous_price_condition_not_inferred_as_store_card():
    assert r.observation_condition("wb",{"price":100,"regular":200})=="Условия цены уточняются"
    assert r.observation_condition("wb",{"price":100,"regular":200,"price_condition":"Цена с кошельком"})=="Цена с кошельком"
