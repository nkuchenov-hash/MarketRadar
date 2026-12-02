import json
from server.cloud_browser import detail_identity_record
from server.mobile_cloud import retail_card_match

URL="https://www.wildberries.ru/catalog/123456789/detail.aspx"
TITLE="Настольное устройство AX-72"
def record(**overrides):
    return {"@type":"Product","url":URL,"name":TITLE,"brand":{"name":"Acme"},
            "model":"AX-72","category":"Настольные устройства",**overrides}
def parse(*records):
    return detail_identity_record(URL,TITLE,[json.dumps({"@graph":list(records)},ensure_ascii=False)])

def test_linked_product_identity_excludes_recommendations_and_price():
    fields=parse(record(offers={"price":1}),record(url=URL.replace("123456789","123456790"),brand="Other"))
    assert fields=={"brand":"Acme","manufacturer_model":"AX-72","category":"Настольные устройства","identity_metadata_source":"product_record"}
    assert retail_card_match("Acme Настольное устройство AX-72",{"title":TITLE,**fields})
    assert not retail_card_match("Acme Настольное устройство AX-73",{"title":TITLE,**fields})

def test_product_record_must_match_both_heading_and_url():
    assert not parse(record(name="Другое изделие"))
    assert not parse(record(url=URL.replace("123456789","123456790")))
    assert not parse({"@type":"ItemList","itemListElement":[record()]})

def test_conflicting_product_records_do_not_supply_identity():
    assert parse(record(),record(brand="Other"))=={"identity_metadata_source":"conflicting_records"}
    fields=parse(record(model=None,sku="seller-123"))
    assert fields["manufacturer_model"]==""

def test_metadata_cannot_override_accessory_relation():
    title="Подставка для Acme AX-72"
    fields=detail_identity_record(URL,title,[json.dumps(record(name=title))])
    assert not retail_card_match("Acme AX-72",{"title":title,**fields})
