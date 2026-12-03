from server import retail_fast as r, mobile_cloud as m

def test_observed_card_is_not_an_offer_or_frontier(monkeypatch):
    item={"market_id":"ozon","url":"https://www.ozon.ru/product/123456789/",
          "title":"Acme ZX-602","price":3000,"delivery_days":2,"verified_detail":True}
    job={"id":"observation-test","query":item["title"],"shops":["ozon","wb","ym"],
         "comparison_kind":"model","state":"running","markets":{},"offers":[item],
         "_observed_catalog":{},"errors":[],"finished":None,"policy":{"max_days":3}}
    monkeypatch.setitem(m.JOBS,job["id"],job)
    for shop,url,title in [
        ("ozon","https://www.ozon.ru/product/123456790/","Unknown unit"),
        ("wb","https://www.wildberries.ru/catalog/123456789/detail.aspx","Unknown item"),
        ("ym","https://market.yandex.ru/card/example/123456","Different item")
    ]:
        r.observe_catalog_card(job,shop,{"title":title,"url":url,"price":100,
                    "delivery_days":1,"source":"dom"})
    assert m.shared_verified_frontier(job,"wb",3)==(3000,"ozon")
    status=m.job_status(job["id"])
    assert status["offers"]==[item]
    assert status["observed_candidates"]==[]
    assert len(job["_observed_catalog"])==3
    assert all(o["identity_status"]=="unresolved" and not o["verified_detail"] for o in job["_observed_catalog"].values())
    r.observe_catalog_card(job,"ozon",item,detail=True)
    assert m.job_status(job["id"])["observed_candidates"]==[]

def test_observed_card_requires_store_url_and_price_provenance():
    job={"query":"Acme ZX-602","_observed_catalog":{}}
    url="https://www.ozon.ru/product/123456789/"
    r.observe_catalog_card(job,"ozon",{"name":"Unclassified","url":url,"price":1200,
                        "delivery":{"days":2,"date":"через 2 дня"}},detail=True)
    r.observe_catalog_card(job,"ozon",{"title":"Partial","url":url,"price":500,"source":"dom"})
    r.observe_catalog_card(job,"ozon",{"title":"Invalid link","url":"https://example.com/product/1","price":100,"source":"dom"})
    r.observe_catalog_card(job,"ozon",{"title":"No source","url":"https://www.ozon.ru/product/123456790/","price":100})
    assert len(job["_observed_catalog"])==1
    item=job["_observed_catalog"][("ozon",url)]
    assert item["price"]==1200
    assert item["delivery_days"]==2
    assert item["price_in_detail"] is True
    assert item["verified_detail"] is False
    assert item["identity_status"]=="unresolved"
