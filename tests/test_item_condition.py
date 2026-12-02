from server import mobile_cloud as m,retail_fast as r

def test_condition_is_not_a_comparable_new_product():
    for q,suffix in [
        ("Устройство Novex ABX-4172","уц-1-2"),
        ("Сумка Northwind 45","уценённая"),
        ("Инструмент QZ-8124","витринный образец"),
        ("SSD Northwind 2TB","refurbished"),
        ("Камера Acme M45","б/у"),
        ("Система Delta 42","open-box"),
    ]:
        title=q+" "+suffix
        assert m.retail_identity_evidence(q,title)=="conflict",(q,title)
        assert not m.exact_product(q,title)
        assert not m.retail_card_match(q,{"title":title})

def test_requested_condition_and_discounts_are_distinct():
    q="Устройство Novex ABX-4172"
    assert m.retail_identity_evidence(q,q+" скидка 20%")=="match"
    assert m.retail_identity_evidence(q,q+" не уценка")=="match"
    assert m.retail_identity_evidence(q+" уценка",q+" уценка")=="match"
    assert m.retail_identity_evidence(q+" б/у",q+" refurbished")!="match"

def test_markdown_price_never_prunes_originals():
    q="Устройство Novex ABX-4172"
    job={"query":q,"comparison_kind":"model","offers":[{"market_id":"ym","title":q+" уц-1-2","price":1000,"delivery_days":1,"verified_detail":True}]}
    assert m.shared_verified_frontier(job,"wb",3) is None
