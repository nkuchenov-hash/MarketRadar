from server import mobile_cloud as m,retail_fast as r

def test_typed_model_code_contradiction_cannot_be_overridden_by_title():
    q="Фильтр Northwind ABX-4172"
    row={"title":q,"identity_metadata_source":"product_record","brand":"Northwind",
         "manufacturer_model":"ABX-4173","category":"Фильтр"}
    assert m.retail_identity_evidence(q,row["title"])=="match"
    assert not m.retail_card_match(q,row)
    assert m.retail_card_match(q,{**row,"manufacturer_model":"ABX-4172"})
    assert m.retail_card_match(q,{**row,"manufacturer_model":"","identity_metadata_source":""})
    assert not m.retail_card_match(q,{**row,"identity_metadata_source":"conflicting_records"})

def test_written_transliteration_requires_independent_model_category_and_brand_fields():
    q="Устройство Новекс ABX-4172"
    row={"title":"Устройство Novex ABX-4172","identity_metadata_source":"product_record",
         "brand":"Novex","manufacturer_model":"ABX-4172","category":"Устройство"}
    assert m.retail_identity_evidence(q,row["title"])=="unknown"
    assert m.retail_card_match(q,row)
    for changes in ({"brand":"Nivex"},{"manufacturer_model":"ABX-4173"},{"manufacturer_model":""},
                    {"category":"Компонент"},{"identity_metadata_source":""},
                    {"title":"Компонент для устройства Novex ABX-4172"},
                    {"title":"Устройство Novex ABX-4173"},
                    {"title":"Устройство Novex ABX-4172 Max"}):
        assert not m.retail_card_match(q,{**row,**changes}),changes
    assert not m.retail_card_match(q+" 4 шт",row)

def test_transliteration_does_not_replace_category_or_phonetic_similarity():
    row={"title":"Устройство Novex ABX-4172","identity_metadata_source":"product_record",
         "brand":"Novex","manufacturer_model":"ABX-4172","category":"Устройство"}
    assert not m.retail_card_match("Компонент Новекс ABX-4172",row)
    assert not m.retail_card_match("Устройство Навекс ABX-4172",row)
    assert not m.retail_card_match("Новекс",row)
