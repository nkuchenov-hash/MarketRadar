from server import mobile_cloud as m,retail_fast as r

def example(brand,shop,price,days=1,**extra):
    return {"title":f"Устройство {brand} ABX-4172 Wi-Fi","brand":brand,
            "manufacturer_model":"ABX-4172","category":"Устройство",
            "identity_metadata_source":"product_record","market_id":shop,
            "price":price,"delivery_days":days,**extra}

def test_reused_manufacturer_code_does_not_hide_other_brands():
    a=example("Novex","ym",1000)
    b=example("Northwind","wb",3000)
    c=example("Northwind","ym",3100)
    job={"query":"Устройство Wi-Fi","offers":[a,b],"shops":["ym","wb"],"policy":{"max_days":3}}
    assert set(m.selection_model_targets(job))=={("wb","Novex ABX-4172","ABX-4172"),("ym","Northwind ABX-4172","ABX-4172")}
    assert not r.same_selection_identity(a,b)
    assert m.selection_model_reference(job,c,3)==3000
    assert not m.selection_detail_dominated(job,{**c,"delivery_hint":"завтра","url":"other"},"ym")
    assert len(m.selection_visible_offers(job,[a,b,c]))==3

def test_missing_metadata_only_groups_literal_same_title():
    a=example("Novex","ym",1000,identity_metadata_source="")
    b=example("Northwind","ym",3000,identity_metadata_source="")
    c={**a,"price":1500}
    assert r.same_selection_identity(a,c)
    assert not r.same_selection_identity(a,b)
    assert len(m.selection_visible_offers({"query":"Устройство Wi-Fi","offers":[a,b,c]},[a,b,c]))==2

def test_same_model_pack_and_category_are_not_interchangeable():
    a=example("Novex","ym",1000,pack_count=4)
    assert not r.same_selection_identity(a,{**a,"pack_count":8})
    assert not r.same_selection_identity(a,{**a,"category":"Компонент"})
    assert not r.same_selection_identity(a,{**a,"identity_metadata_source":"conflicting_records"})
