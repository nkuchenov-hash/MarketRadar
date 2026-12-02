from server import mobile_cloud as m

def test_equivalent_measurements_are_not_different_models():
    for q,t in [
        ("Крем 0,1 л","Крем 100 мл"),
        ("Состав 0,5 кг","Состав 500 г"),
        ("Шнур 2 метра","Шнур 200 см"),
        ("Средство 1,25 л","Средство 1250 мл"),
        ("Блок 1 кГц","Блок 1000 Гц"),
    ]:
        assert m.retail_identity_evidence(q,t)=="match", (q,t,m.retail_terms(q,query=True),m.retail_terms(t))
    for q,t in [
        ("Крем 0,1 л","Крем 50 мл"),
        ("Состав 0,5 кг","Состав 500 мл"),
        ("Шнур 2 метра","Шнур 20 см"),
        ("Средство 1,25 л","Средство 1 л"),
        ("Блок 1 кГц","Блок 1 Гц"),
        ("Состав ZX-602 500 г","Состав ZX-603 0,5 кг"),
    ]:
        assert m.retail_identity_evidence(q,t)!="match", (q,t)

def test_unit_normalization_does_not_remove_product_identity():
    assert m.retail_identity_evidence("Состав 0,5 кг","Другое изделие 500 г")!="match"
    assert m.retail_identity_evidence("Состав 0,5 кг","Состав 0,5 кг")=="match"
    assert m.retail_identity_evidence("Изделие ZX-602","Изделие ZX-603")!="match"
    assert m.pack_comparison({"title":"Сменный элемент","price":150})["unit_price"] is None
