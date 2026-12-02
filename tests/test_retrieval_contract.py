"""The storefront evidence ledger is not the verified comparison ledger."""
from server import mobile_cloud as m, retail_fast as r

def test_unresolved_price_never_sets_verified_price_frontier(monkeypatch):
    q="Acme ZQ-9281"
    confirmed={"market_id":"ozon","url":"https://www.ozon.ru/product/123456789/",
               "title":q,"price":3000,"delivery_days":2,"verified_detail":True}
    job={"id":"recall-contract","query":q,"comparison_kind":"model","state":"running",
         "markets":{},"offers":[confirmed],"errors":[],"finished":None,"policy":{"max_days":3}}
    monkeypatch.setitem(m.JOBS,job["id"],job)
    for shop,url,title in [
        ("ozon","https://www.ozon.ru/product/123456790/","Acme accessory"),
        ("wb","https://www.wildberries.ru/catalog/123456789/detail.aspx","Unknown item"),
        ("ym","https://market.yandex.ru/card/example/123456","Different item")
    ]:
        r.retain_unresolved(job,shop,{"title":title,"url":url,"price":100,"delivery_days":1},verified_detail=True)
    assert m.shared_verified_frontier(job,"wb",3)==(3000,"ozon")
    status=m.job_status(job["id"])
    assert status["offers"]==[confirmed]
    assert status["unresolved_count"]==3
    assert all(o["identity_status"]=="unresolved" for o in status["unresolved_candidates"])
    r.retain_unresolved(job,"ozon",confirmed)
    assert m.job_status(job["id"])["unresolved_count"]==3

def test_unresolved_evidence_preserves_detail_and_rejects_invalid_urls():
    job={}
    url="https://www.ozon.ru/product/123456789/"
    r.retain_unresolved(job,"ozon",{"name":"Unclassified A1","url":url,"price":1200,
                        "delivery":{"days":2,"date":"через 2 дня"}},verified_detail=True)
    r.retain_unresolved(job,"ozon",{"title":"Partial A1","url":url,"price":500,"delivery_hint":"завтра","source":"dom"})
    r.retain_unresolved(job,"ozon",{"title":"Invalid link","url":"https://example.com/product/1","price":100})
    assert len(job["_unresolved_catalog"])==1
    item=job["_unresolved_catalog"][("ozon",url)]
    assert item["price"]==1200
    assert item["delivery_days"]==2
    assert item["verified_detail"] is True
    assert item["identity_status"]=="unresolved"


def test_semantic_missing_words_are_unclear_not_rejected():
    from server.semantic_identity import _decide
    assert _decide("Сменный элемент ABC",{"title":"Расходный блок ABC"},(.9,.01,.01,.9,.01,.01))=="unclear"
    assert _decide("ABC 2 шт",{"title":"ABC 4 шт"},(.9,.01,.01,.9,.01,.01))=="reject"

def test_unresolved_requires_grounded_price_source():
    job={}
    r.retain_unresolved(job,"ozon",{"name":"Unclassified","url":"https://www.ozon.ru/product/123456789/","price":1200})
    assert not job.get("_unresolved_catalog")


def test_cross_script_retrieval_is_observed_not_a_brand_dictionary():
    examples=[
        ("лезвия жилет про глайд","лезвия gillette proglide","Gillette Fusion ProGlide"),
        ("ремень кельвин кляйн","ремень calvin klein","Calvin Klein"),
        ("чехол гармин вивомов","чехол garmin vivomove","Garmin VivoMove"),
    ]
    for query,expected,title in examples:
        cards=[{"url":"https://www.ozon.ru/product/"+str(123456780+i)+"/","title":title+" "+str(i)} for i in range(3)]
        assert m.observed_script_retrieval(query,cards)==(expected,3)
        assert m.observed_script_retrieval(query,cards[:2])==("",0)
        assert m.observed_script_retrieval(query,[cards[0]]*3)==("",0)
    # The observed variant is never the verified identity query.
    query,expected,title=examples[0]
    job={"query":query,"_query_spelling":{},"_retrieval_variants":{}}
    cards=[{"url":str(i),"title":title} for i in range(3)]
    assert m.effective_catalog_query(job,"ozon",cards)==query
    assert job["_retrieval_variants"]["query"]==expected
    assert not job["_query_spelling"].get("query")


def test_general_case_inflection_keeps_requested_constraints():
    cases=[
        ("Комплект креплений для панели TX-802","Комплект крепления для панелей TX-802"),
        ("Мыло с лавандой","Мыло с лавандой"),
        ("Столик с полкой","Столик с полками"),
    ]
    for q,title in cases:
        assert m.retail_identity_evidence(q,title)=="match"
    assert m.retail_identity_evidence("Комплект 4 шт","Комплект 2 шт")=="conflict"
    assert m.retail_identity_evidence("Изделие 2 м","Изделие 2 см")=="conflict"
    assert not m.grammatical_equivalent("ABX-456","ABX-457")
    assert not m.grammatical_equivalent("сапфир","сапог")

def test_explicit_positive_relationship_not_a_product_specific_rule():
    q="Система совместима с модулем"
    # No missing primary product may be supplied by description alone.
    assert m.retail_card_match(q,{"title":"Система","context":"Совместима с модулем"})
    assert not m.retail_card_match(q,{"title":"Система","context":"Не совместим с модулем"})
    assert not m.retail_card_match(q,{"title":"Другая вещь","context":"Совместима с модулем"})

    assert not m.retail_card_match("Система с модулем",{"title":"Система","context":"Совместима с модулем"})


def test_relation_conflict_uses_primary_object_not_shared_feature():
    cases=[
        ("Проектор с Wi-Fi","Wi-Fi адаптер для проектора"),
        ("Система с модулем","Контроллер для системы с модулем"),
        ("Термометр с Bluetooth","Bluetooth приемник для термометра"),
    ]
    for q,title in cases:
        assert m.retail_identity_evidence(q,title)=="conflict"
    assert m.retail_identity_evidence("Адаптер для проектора","Адаптер для проектора")=="match"
    assert m.retail_identity_evidence("Комплект креплений для панели TX-802","Комплект крепления для панелей TX-802")=="match"


def test_relation_target_cannot_be_substituted_for_included_object():
    for q,title in [
        ("Ремень для камеры","Камера с ремень для переноски"),
        ("Футляр для очков","Очки с футляром"),
        ("Кабель для принтера","Принтер с кабель для подключения"),
    ]:
        assert m.retail_identity_evidence(q,title)!="match"
    assert m.retail_identity_evidence("Футляр для очков","Футляр для очков")=="match"


def test_first_party_typed_identity_is_not_a_product_dictionary():
    from server.cloud_browser import network_products
    payload={"products":[{"id":123456789,"name":"Проектор ZX-602","price":15000,"brand":"Northwind",
              "model":"ZX-602","vendorCode":"seller-88","subjectName":"Проекторы"}]}
    cards,_=network_products(payload,"https://www.wildberries.ru/")
    assert len(cards)==1
    card=cards[0]
    assert card["identity_metadata_source"]=="product_record"
    assert card["manufacturer_model"]=="ZX-602"
    assert card["category"]=="Проекторы"
    q="Проектор Northwind ZX-602"
    assert m.retail_card_match(q,card)
    assert not m.retail_card_match(q,{**card,"brand":"Other"})
    assert not m.retail_card_match(q,{**card,"identity_metadata_source":"conflicting_records"})
    assert not m.retail_card_match(q,{**card,"title":"Адаптер для проектора ZX-602"})
    assert not m.retail_card_match(q,{**card,"title":"Проектор ZX-603"})
    assert not m.retail_card_match(q,{**card,"title":"ZX-602"})
    assert not m.retail_card_match(q,{**card,"title":"Проектор ZX-602","identity_metadata_source":""})
    assert m.metadata_retrieval_score(q,card)>0

def test_category_metadata_prioritizes_but_never_confirms_missing_object():
    card={"title":"ZX-602","brand":"Northwind","category":"Проекторы","manufacturer_model":"ZX-602",
          "identity_metadata_source":"product_record"}
    q="Проектор Northwind ZX-602"
    assert m.metadata_retrieval_score(q,card)>0
    assert not m.retail_card_match(q,card)


def test_pack_unit_price_without_product_specific_rules():
    for title,price,n,unit in [
        ("Сменный элемент АБ, 2 шт.",1200,2,600),
        ("Фильтр BX, 4 шт.",1800,4,450),
        ("Салфетки 100 шт.",300,100,3),
    ]:
        result=m.pack_comparison({"title":title,"price":price})
        assert result["pack_count"]==n and result["unit_price"]==unit
    for card in [
        {"title":"Сменный элемент", "price":500},
        {"title":"Сменный элемент 2 шт и 4 шт","price":500},
        {"title":"Сменный элемент 2 × 4 шт","price":500},
        {"title":"Сменный элемент 4 шт","price":500,"pack_count":2},
    ]:
        assert m.pack_comparison(card)["unit_price"] is None
    assert m.pack_comparison({"title":"Сменный элемент","price":500,"pack_count":5})["unit_price"]==100

def test_explicit_compatible_substitute_never_enters_matched_ledger():
    anchor={"title":"Фильтр Northwind ZX-602 2 шт","brand":"Northwind",
            "manufacturer_model":"ZX-602","category":"Фильтры",
            "identity_metadata_source":"product_record","price":1200,"delivery_days":2}
    substitute={"title":"Фильтр Other 4 шт","brand":"Other","manufacturer_model":"O-3",
                "category":"Фильтры","compatible_models":["Northwind ZX-602"],
                "identity_metadata_source":"product_record","price":1000,"delivery_days":1}
    q="Фильтр Northwind ZX-602"
    assert m.declared_compatible(q,substitute,anchor)
    assert not m.declared_compatible(q,{**substitute,"category":"Устройства"},anchor)
    assert not m.declared_compatible(q,{**substitute,"compatible_models":["Northwind ZX-603"]},anchor)
    assert not m.declared_compatible(q,{**substitute,"identity_metadata_source":""},anchor)
    assert not m.declared_compatible(q+" 2 шт",substitute,anchor)
    job={"query":q,"offers":[anchor],"policy":{"max_days":3}}
    comparison=m.purchase_comparison(job,job["offers"],[substitute])
    assert comparison["matched"][0]["unit_price"]==600
    assert comparison["compatible"][0]["unit_price"]==250
    assert comparison["compatible"][0]["comparison_role"]=="seller_declared_compatible"
    assert job["offers"]==[anchor]


def test_purchase_metadata_survives_observation_ledger():
    from server.cloud_browser import network_products
    payload={"products":[{"id":123456789,"name":"Фильтр BX 4 шт","price":1200,"brand":"Other",
              "model":"BX","subjectName":"Фильтры","compatibleModels":["Northwind ZX-602"],"packCount":4}]}
    rows,_=network_products(payload,"https://www.wildberries.ru/")
    assert len(rows)==1
    job={}
    r.retain_unresolved(job,"wb",rows[0])
    item=next(iter(job["_unresolved_catalog"].values()))
    assert item["compatible_models"]==["Northwind ZX-602"]
    assert item["pack_count"]==4
    assert item["category"]=="Фильтры"
    assert m.pack_comparison(item)["unit_price"]==300


def test_pack_variants_cannot_be_pruned_by_cheaper_small_pack():
    q="Сменный элемент ABC-1234"
    small={"title":q+", 2 шт","price":800,"url":"https://www.ozon.ru/product/123456789/","market_id":"ozon","delivery_days":1,"verified_detail":True}
    large={"title":q+", 8 шт","price":1600,"url":"https://www.ozon.ru/product/123456790/","market_id":"ozon","delivery_days":1,"delivery_hint":"завтра"}
    job={"query":q,"offers":[small],"policy":{"max_days":3},"comparison_kind":"selection"}
    assert m.pack_comparison(small)["unit_price"]==400
    assert m.pack_comparison(large)["unit_price"]==200
    assert m.package_key(small)!=m.package_key(large)
    assert m.selection_model_reference(job,large,3)==0
    assert not m.selection_detail_dominated(job,large,"ozon")
    assert len(m.selection_visible_offers(job,[small,large]))==2
    assert not m.pack_price_cutoff_allowed(q,large)
    assert m.pack_price_cutoff_allowed(q+" 8 шт",large)
    assert m.pack_comparison({"title":"Сменный элемент для ABC, 4 шт.","price":1200})["unit_price"]==300
    assert m.pack_comparison({"title":"Сменный элемент для ABC 4 шт","price":1200})["unit_price"] is None


def test_net_content_normalization_is_dimension_safe():
    cases=[
        ({"title":"Товар, масса нетто 500 г","price":150},"price_per_kg",300),
        ({"title":"Товар, вес нетто 1,5 кг","price":450},"price_per_kg",300),
        ({"title":"Товар, объем нетто 250 мл","price":100},"price_per_l",400),
        ({"title":"Товар, net volume 1.5 l","price":300},"price_per_l",200),
        ({"title":"Товар","price":100,"net_mass_g":250,"identity_metadata_source":"product_record"},"price_per_kg",400),
    ]
    for row,key,expected in cases:
        assert m.content_comparison(row)[key]==expected
    for row in [
        {"title":"Устройство объемом 2 л","price":1000},
        {"title":"Изделие, вес брутто 500 г","price":500},
        {"title":"Товар","price":500,"net_mass_g":500},
        {"title":"Товар, масса нетто 500 г, вес нетто 1 кг","price":500},
        {"title":"Товар, масса нетто 500 г","price":500,"net_mass_g":1000,"identity_metadata_source":"product_record"},
    ]:
        result=m.content_comparison(row)
        assert result["price_per_kg"] is None and result["price_per_l"] is None

def test_unit_price_bases_are_ranked_independently():
    a={"title":"Товар, масса нетто 500 г","price":100,"delivery_days":2}
    b={"title":"Товар, объем нетто 2 л","price":100,"delivery_days":1}
    c={"title":"Товар, 4 шт","price":100,"delivery_days":1}
    result=m.purchase_comparison({"query":"Товар"},[a,b,c],[])
    groups=result["matched_by_basis"]
    assert [o["price_per_kg"] for o in groups["price_per_kg"]]==[200]
    assert [o["price_per_l"] for o in groups["price_per_l"]]==[50]
    assert [o["unit_price"] for o in groups["unit_price"]]==[25]
