"""Regression checks for monetary amounts observed in cloud JSON."""
from server.cloud_browser import _amount


def test_decimal_ruble_strings_are_not_multiplied():
    assert _amount("3590.00") == 3590
    assert _amount("3 590,00") == 3590
    assert _amount("3 590.00") == 3590


def test_integer_ruble_strings_remain_unchanged():
    assert _amount("3 590") == 3590
    assert _amount(3590) == 3590
    assert _amount("99") == 99


def test_low_price_amounts_are_not_filtered_or_reinterpreted_as_kopecks():
    from server.retail_fast import amount
    for v,n in [(1,1),(39,39),("39 ₽",39),("39,90",39),("9.00",9),("99",99),("1 200",1200)]:
        assert _amount(v)==n
    for v in [0,-5,True,"-39","4 x 39","39 шт","10.12.2026","0.99",float("inf"),float("nan")]:
        assert _amount(v)==0
    assert amount(39)==39
    assert amount(0)==0

def test_low_wb_json_price_retains_kopeck_units():
    from server.cloud_browser import network_products
    rows,_=network_products({"products":[
        {"id":123456789,"name":"Расходный элемент Novex","salePriceU":3900},
        {"id":123456790,"name":"Расходный элемент Northwind","sizes":[{"price":{"total":9900}}]},
        {"id":123456791,"name":"Расходный элемент Acme","price":49},
    ]},"https://www.wildberries.ru/")
    assert sorted(x["price"] for x in rows)==[39,49,99]

def test_low_price_unit_comparison_uses_full_purchase_amount():
    from server.retail_fast import pack_comparison, candidates, offer
    q="Расходный элемент Novex"
    row={"url":"https://www.wildberries.ru/catalog/123456789/detail.aspx","title":q+", 4 шт",
         "price":80,"source":"network","delivery_hint":"завтра"}
    rows=candidates([row],q,"Wildberries",lambda q,t:q in t)
    assert len(rows)==1
    o=offer("wb",rows[0])
    assert o["price"]==80 and o["delivery_days"]==1
    assert pack_comparison(o)["unit_price"]==20
