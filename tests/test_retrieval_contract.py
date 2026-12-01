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
