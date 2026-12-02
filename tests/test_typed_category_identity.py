import asyncio
from server import mobile_cloud as m,retail_fast as r

def example():
    return {"title":"Сменный блок Novex Rapidline, 4 шт","brand":"Novex",
            "manufacturer_model":"Rapidline","category":"Расходники","identity_metadata_source":"product_record",
            "url":"https://market.yandex.ru/card/example/12345678","price":1200,"delivery_hint":"завтра","source":"public_ssr"}

def test_category_from_same_record_supplies_missing_object_not_model():
    q="Расходники Rapidline"
    row=example()
    assert m.retail_identity_evidence(q,row["title"])=="unknown"
    assert m.retail_card_match(q,row)
    assert m.strong_retail_listing_identity(q,row)
    assert m.retail_card_match(q+" 4 шт",row)
    assert not m.retail_card_match(q+" 8 шт",row)
    assert not m.retail_card_match(q+" 500 мл",row)
    assert not m.retail_card_match(q+" красные",row)

def test_category_missing_or_ambiguous_never_invents_equivalence():
    q="Расходники Rapidline"
    row=example()
    for changes in ({"category":"Расходники и приборы"},{"category":"Приборы"},
                    {"brand":""},{"brand":"Other"},{"manufacturer_model":""},
                    {"identity_metadata_source":""},{"identity_metadata_source":"conflicting_records"},
                    {"title":"Прибор Novex для Rapidline"},{"title":"Сменный блок Novex Rapidline Max"},
                    {"title":"Сменный блок Novex Otherline"},
                    {"context":"Не совместим с Rapidline"}):
        assert not m.retail_card_match(q,{**row,**changes}),changes
    assert not m.retail_card_match("Расходники",row)
    assert not m.retail_card_match("Расходники Northwind Rapidline",row)

def test_catalog_pipeline_uses_own_product_type_without_second_query(monkeypatch):
    row=example()
    unrelated={**row,"url":"https://market.yandex.ru/card/example/12345679","category":"Приборы","price":100}
    monkeypatch.setattr(r,"fetch_public_search_html",lambda *a,**kw:{"links":[unrelated,row],"audit":{}})
    job={"query":"Расходники Rapidline","offers":[],"state":"running","policy":{"max_days":3}}
    state={}
    asyncio.run(r.run_public_catalog(job,state,"ym",m.retail_exact_product))
    assert [o["url"] for o in job["offers"]]==[row["url"]]
    assert not job["offers"][0]["verified_detail"]
