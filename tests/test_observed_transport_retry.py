import asyncio
from server import mobile_cloud as m

def test_observed_variant_retried_on_empty_markets_without_identity_rewrite():
    async def exercise():
        original="фильтр норт винд"
        alternate="фильтр north wind"
        job={"query":original,"shops":["ozon","wb","ym"],"state":"running",
             "markets":{s:{"state":"pending"} for s in ("ozon","wb","ym")},
             "offers":[],"errors":[],"comparison_kind":"model","policy":{}}
        calls=[]
        async def initial(shop):
            job["markets"][shop]["state"]="blocked" if shop=="ym" else "partial"
            if shop=="ozon":
                job["_retrieval_variants"]["query"]=alternate
                job["offers"].append({"market_id":"ozon","url":"original","price":1500,"delivery_days":2,"title":original})
        async def retry(shop,branch):
            calls.append((shop,branch["query"],branch["_transport_query"]))
            branch["markets"][shop]["state"]="partial"
        await m.coordinate_market_searches(job,initial,retry)
        assert calls==[("wb",original,alternate)]
        assert job["query"]==original
        assert job["offers"][0]["market_id"]=="ozon"
        assert job["markets"]["wb"]["audit"]["retry_transport_only"]
    asyncio.run(exercise())

def test_observed_variant_not_retried_when_worker_already_used_it():
    async def exercise():
        job={"query":"original","shops":["ozon"],"state":"running","markets":{"ozon":{}},
             "offers":[],"errors":[],"comparison_kind":"model","policy":{}}
        async def initial(shop):
            job["_retrieval_variants"]["query"]="variant"
            job["markets"][shop].update(state="partial",audit={"deep":{"alternate_query":"variant"}})
        async def retry(*args):
            raise AssertionError("duplicate retry")
        await m.coordinate_market_searches(job,initial,retry)
        assert "spelling_retries" not in job.get("timings",{})
    asyncio.run(exercise())

def test_retry_retracts_disproved_provisional_card():
    async def exercise():
        job={"query":"original","shops":["wb"],"state":"running","markets":{"wb":{}},
             "offers":[],"errors":[],"comparison_kind":"model","policy":{}}
        async def initial(shop):
            job["_retrieval_variants"]["query"]="variant"
            job["markets"][shop]["state"]="partial"
        async def retry(shop,branch):
            branch["offers"].append({"market_id":shop,"url":"https://www.wildberries.ru/catalog/123456789/detail.aspx",
                                     "title":"example","price":150,"delivery_days":1})
            await asyncio.sleep(.35)
            branch["offers"].clear()
            branch["markets"][shop]["state"]="partial"
        await m.coordinate_market_searches(job,initial,retry)
        assert not job["offers"]
    asyncio.run(exercise())
