from server import cloud_browser as b,retail_fast as r,mobile_cloud as m

def test_prices_and_delivery_are_not_combined_across_observations():
    prior={"price":1200,"delivery_hint":"завтра","price_condition":"Обычная цена","source":"dom"}
    b.merge_purchase_observation(prior,{"price":700,"delivery_hint":"","price_condition":"Цена с картой","source":"network"})
    assert prior["price"]==1200 and prior["delivery_hint"]=="завтра" and prior["price_condition"]=="Обычная цена"
    b.merge_purchase_observation(prior,{"price":700,"delivery_hint":"через 5 дней","price_condition":"Цена с картой","source":"network"})
    assert prior["price"]==700 and prior["delivery_hint"]=="через 5 дней" and prior["price_condition"]=="Цена с картой"

def test_same_product_record_preserves_metadata_and_abstains_on_conflict():
    old={"price":1200,"identity_metadata_source":"product_record","brand":"Northwind","category":"Фильтры","manufacturer_model":"ZX-602","pack_count":4}
    new={**old,"net_mass_g":500,"brand":"NORTHWIND"}
    b.merge_identity_observation(old,new)
    assert old["net_mass_g"]==500 and old["identity_metadata_source"]=="product_record"
    b.merge_identity_observation(old,{**new,"pack_count":8})
    assert old["identity_metadata_source"]=="conflicting_records"
    assert not m.retail_card_match("Фильтр Northwind ZX-602",{**old,"title":"Фильтр Northwind ZX-602"})

def test_listing_observer_retracts_when_new_typed_evidence_contradicts_original():
    q="Фильтр Northwind ZX-602"
    url="https://www.wildberries.ru/catalog/123456789/detail.aspx"
    item={"url":url,"price":1200,"title":q,"source":"network","delivery_hint":"завтра","brand":"Other",
          "identity_metadata_source":"product_record","manufacturer_model":"O-3","category":"Фильтры"}
    job={"query":q,"offers":[],"state":"running","policy":{"max_days":3},"comparison_kind":"model"}
    observe=m.retail_listing_observer(job,"wb",{}, {})
    observe([item],False)
    assert job["offers"]
    observe([{**item,"compatible_models":["Northwind ZX-602"]}],False)
    assert not job["offers"]
    assert job["_unresolved_catalog"][("wb",url)]["compatible_models"]==["Northwind ZX-602"]

def test_fallback_keeps_typed_fields_and_price_date_pair():
    url="https://market.yandex.ru/card/example/12345678"
    item={"url":url,"title":"Фильтр Northwind ZX-602","price":1500,"delivery_hint":"завтра","source":"public_ssr"}
    other={**item,"price":1000,"delivery_hint":"","source":"network","brand":"Northwind","manufacturer_model":"ZX-602",
           "category":"Фильтры","identity_metadata_source":"product_record","pack_count":4,"native_rank":3}
    result=b.merge_browser_and_public_evidence({"links":[item],"audit":{}},{url:other})["links"][0]
    assert result["price"]==1500 and result["delivery_hint"]=="завтра"
    assert result["pack_count"]==4 and result["native_rank"]==3
