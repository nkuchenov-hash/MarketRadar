from server import mobile_cloud as m

def test_missing_timely_offer_never_ends_discovery_by_clock(monkeypatch):
    now=[0.0]
    monkeypatch.setattr(m.time,"monotonic",lambda:now[0])
    q="Acme Delta 45 Pro"
    job={"state":"running","query":q,"comparison_kind":"model","offers":[],
        "policy":{"search_mode":"auto","max_days":3}}
    state={}
    observe=m.retail_listing_observer(job,"wb",state,{})
    late={"url":"https://www.wildberries.ru/catalog/123456789/detail.aspx","title":q,"price":3000,"source":"dom","delivery_hint":"через 9 дней"}
    assert not observe([late],True)
    now[0]=180
    assert not observe([late],True)
    timely={**late,"url":"https://www.wildberries.ru/catalog/123456790/detail.aspx","delivery_hint":"завтра","price":4000}
    assert not observe([late,timely],True)
    assert any(o["price"]==4000 and o["delivery_days"]==1 for o in job["offers"])
