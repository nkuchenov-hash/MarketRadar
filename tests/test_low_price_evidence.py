import re
import pytest

from server import cloud_browser as browser, public_html, retail_fast


@pytest.mark.parametrize("value", [1, 49, 99, 100, 1200])
def test_positive_prices(value):
    assert retail_fast.amount(value) == value
    assert browser._amount(value) == value


@pytest.mark.parametrize("value", [0, -1, True, 50_000_001])
def test_invalid_prices(value):
    assert retail_fast.amount(value) == 0
    assert browser._amount(value) == 0


@pytest.mark.parametrize(("text", "expected"), [
    ("49 ₽", 49), ("99,50 руб.", 99), ("1 299 ₽", 1299),
    ("5 ₽", 5), ("100 ₽", 100),
])
def test_price_pattern(text, expected):
    match = public_html.PRICE.search(text)
    assert match
    assert int(re.sub(r"\D", "", match.group(1))) == expected


def test_low_price_html_keeps_price_and_delivery():
    origin = "https://www.wildberries.ru/catalog/0/search.aspx?search=paper"
    html = """<article><a href="/catalog/123456789/detail.aspx">Блокнот бумажный</a>
    <span>49 ₽</span><span>завтра</span></article>"""
    result = public_html.extract_public_html(html, origin)
    assert len(result["links"]) == 1
    assert result["links"][0]["price"] == 49
    assert result["links"][0]["delivery_hint"] == "завтра"


def test_wb_kopecks_below_one_hundred_rubles():
    payload = {"products": [{"id": 123456789, "name": "Блокнот бумажный",
                            "salePriceU": 4900}]}
    result, visited = browser.network_products(payload, "https://www.wildberries.ru/")
    assert visited > 0
    assert any(card["price"] == 49 for card in result)
