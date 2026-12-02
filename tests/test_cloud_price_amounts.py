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


def test_explicit_cheap_purchase_not_hidden_by_median_heuristic():
    from server.retail_fast import publishable
    rows=[{"price":p,"delivery_hint":"завтра"} for p in (39,199,219)]
    assert [x["price"] for x in publishable(rows)]==[199,219]
    rows[0]["price_scope"]="explicit_purchase"
    assert [x["price"] for x in publishable(rows)]==[39,199,219]

def test_ssr_low_purchase_with_explicit_label_is_preserved():
    from server.public_html import extract_public_html
    result=extract_public_html("""<article>
    <a href="/card/example/12345678">Расходный элемент Novex</a>
    <p>Цена товара 39 ₽</p><p>4 × 10 ₽ в Сплит</p><p>Завтра</p>
    </article>""","https://market.yandex.ru/search?text=example")
    card=result["links"][0]
    assert card["price"]==39 and card["price_scope"]=="explicit_purchase"
    assert card["delivery_hint"].casefold()=="завтра"

def test_explicit_price_label_does_not_transfer_to_other_amount():
    from server.cloud_browser import merge_purchase_observation
    old={"price":199,"delivery_hint":"завтра","source":"dom","price_scope":"explicit_purchase"}
    merge_purchase_observation(old,{"price":39,"delivery_hint":"завтра","source":"network"})
    assert old["price"]==39 and not old["price_scope"]
