"""Regression from actual WB storefront, plus independent object/target pairs."""
from server.mobile_cloud import retail_identity_evidence,retail_card_match,exact_product,sold_object_relation_conflict

def test_observed_false_match_with_manufacturer_repeated():
    query="Яндекс Станция Мини 3 Про"
    titles=[
        "Климатический модуль Яндекса для Станции Мини 3 Про с Алисой Яндекс",
        "Климатический модуль Яндекса для Станции Мини 3 Про",
        "Климатический модуль Яндекса для Станции Мини 3 Про с Алисой Яндекс 1195636420 купить за 3 192 ₽ в интернет-магазине Wildberries",
    ]
    for title in titles:
        assert retail_identity_evidence(query,title)=="conflict",title
        assert not retail_card_match(query,{"title":title})
        assert not exact_product(query,title)
    assert retail_card_match(query,{"title":"Умная колонка Станция Мини 3 Про Яндекс"})

def test_shared_manufacturer_cannot_turn_compatible_equipment_into_requested_model():
    for q,t in [
        ("Acme Delta 45 Pro","Крепление Acme для Delta 45 Pro"),
        ("Northwind RST-12345","Комплект Northwind для RST-12345"),
        ("Acme фильтр","Уплотнение Acme для фильтра Acme"),
        ("Canon объектив RF 50","Крышка Canon для объектива RF 50 Canon"),
    ]:
        assert sold_object_relation_conflict(q,t),(q,t)

def test_actual_primary_object_and_purpose_remain_allowed():
    for q,t in [
        ("Acme Delta 45 Pro","Acme Delta 45 Pro для дома"),
        ("крем SPF 50","Крем для лица SPF 50"),
        ("фильтр для аквариума","Фильтр для аквариума"),
        ("Acme фильтр для пылесоса","Фильтр Acme для пылесоса"),
        ("насадка для душа","Насадка для душа"),
    ]:
        assert not sold_object_relation_conflict(q,t),(q,t)
