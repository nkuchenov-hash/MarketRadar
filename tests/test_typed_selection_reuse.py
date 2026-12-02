from server import retail_fast as r,mobile_cloud as m

def fixture():
    query="Устройство Wi-Fi VoiceLink"
    code="ABX-4172"
    source={"identity_metadata_source":"product_record","brand":"Northwind","manufacturer_model":code,"category":"Устройства"}
    a={**source,"title":"Устройство Northwind ABX-4172 Wi-Fi VoiceLink",
       "url":"https://market.yandex.ru/card/example/12345678","market_id":"ym","price":1500,"delivery_days":1}
    b={**source,"title":"Устройство Northwind ABX-4172 Wi-Fi",
       "url":"https://www.wildberries.ru/catalog/123456789/detail.aspx","source":"network","price":1000,"delivery_hint":"завтра"}
    job={"query":query,"offers":[a],"markets":{"wb":{},"ym":{}},"shops":["wb","ym"],
         "comparison_kind":"selection","policy":{"max_days":3},"_listing_ledgers":{"wb":[b]}}
    return job,b,code

def test_typed_model_can_reuse_known_feature_without_second_search():
    job,b,code=fixture()
    assert m.retail_identity_evidence(job["query"],b["title"])=="unknown"
    assert r.discovered_card_match(job,code,b)
    assert len(m.selection_model_targets(job))==1
    m.reconcile_discovered_listings(job)
    assert m.selection_model_targets(job)==[]
    assert job["offers"][-1]["price"]==1000
    assert not job["offers"][-1]["verified_detail"]

def test_ambiguous_brand_category_quantity_or_negative_evidence_cannot_inherit_feature():
    for changes in ({"brand":"Other"},{"category":"Компоненты"},{"manufacturer_model":"ABX-4173"},
        {"identity_metadata_source":""},{"title":"Адаптер для устройства Northwind ABX-4172 Wi-Fi"},
        {"context":"Не поддерживает VoiceLink"},{"title":"Устройство Northwind ABX-4172 Wi-Fi, 4 шт"},
        {"title":"Устройство Northwind ABX-4172 Wi-Fi 500 Вт"}):
        job,b,code=fixture()
        assert not r.discovered_card_match(job,code,{**b,**changes}),changes

def test_no_original_feature_evidence_and_no_reuse_of_rejected_product():
    job,b,code=fixture()
    job["offers"][0]["title"]="Устройство Northwind ABX-4172 Wi-Fi"
    assert not r.discovered_card_match(job,code,b)
    job,b,code=fixture()
    job["_identity_rejected_urls"]={"wb":{b["url"]}}
    m.reconcile_discovered_listings(job)
    assert len(job["offers"])==1
