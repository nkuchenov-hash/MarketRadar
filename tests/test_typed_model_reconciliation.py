from server.mobile_cloud import reconcile_typed_model
from copy import deepcopy

def row(shop,n,**kw):
    url=("https://www.wildberries.ru/catalog/"+str(123456780+n)+"/detail.aspx" if shop=="wb" else "https://market.yandex.ru/card/example/"+str(123456780+n))
    return {"market_id":shop,"url":url,"title":"Acme Delta 45 Pro","brand":"Acme","manufacturer_model":"Delta 45 Pro","category":"Настольное устройство",
        "identity_metadata_source":"product_record","price":1500,"delivery_days":1,"verified_detail":False,**kw}
def setup():
    a=row("wb",1,verified_detail=True)
    b=row("ym",2)
    c=row("wb",3,title="Настольное устройство Delta 45 Pro",price=900,condition="Цена с картой")
    return {"query":"Acme Delta 45 Pro","offers":[a,b],"markets":{"wb":{},"ym":{}},"_unresolved_catalog":{("wb",c["url"]):c}},c
def test_existing_typed_records_reconcile_missing_title_manufacturer():
    job,c=setup()
    assert reconcile_typed_model(job)==1
    o=job["offers"][-1]
    assert o["price"]==900 and o["condition"]=="Цена с картой"
    assert o["identity_evidence"]=="corroborated_product_record" and not o["verified_detail"]
    assert job["markets"]["wb"]["best_found"]==900
    assert reconcile_typed_model(job)==0

def test_missing_model_in_title_requires_category_and_edition():
    job,c=setup()
    c["title"]="Настольное устройство Pro"
    assert reconcile_typed_model(job)==1
    job,c=setup()
    c["title"]="Настольное устройство Delta 44 Pro"
    assert reconcile_typed_model(job)==0

def test_wrong_category_brand_model_edition_and_compatibility_remain_unresolved():
    for changes in ({"category":"Зарядное устройство"},{"brand":"Other"},{"manufacturer_model":"Delta 45"},
        {"title":"Настольное устройство Delta 45"},{"title":"Блок питания для Delta 45 Pro"},{"title":"Настольное устройство Delta 45 Pro Max"},
        {"identity_metadata_source":"conflicting_records"}):
        job,c=setup()
        c.update(changes)
        assert reconcile_typed_model(job)==0,changes

def test_no_single_anchor_extra_requirements_or_conflicting_detail():
    job,c=setup()
    job["offers"].pop()
    assert reconcile_typed_model(job)==0
    job,c=setup()
    job["query"]+=" 500 мл"
    assert reconcile_typed_model(job)==0
    job,c=setup()
    job["_detail_cache"]={"wb":{c["url"]:{"state":"ok","heading":"Настольное устройство Delta 44 Pro"}}}
    assert reconcile_typed_model(job)==0
