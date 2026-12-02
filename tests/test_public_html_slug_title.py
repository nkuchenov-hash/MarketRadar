"""URL text is observed evidence, not an invented translation of a product heading."""
from server.public_html import _title_from_slug


def test_yandex_product_double_dash_slug():
    title = _title_from_slug(
        "https://market.yandex.ru/product--yandeks-stantsiya-mini-3-pro/12345678"
    )
    assert title == "yandeks stantsiya mini 3 pro"


def test_yandex_product_path_slug():
    title = _title_from_slug(
        "https://market.yandex.ru/product/yandeks-stantsiya-mini-3-pro/12345678"
    )
    assert title == "yandeks stantsiya mini 3 pro"


def test_numeric_id_is_not_a_model_title():
    assert _title_from_slug("https://market.yandex.ru/catalog/12345678") == ""


def test_unknown_slug_stays_observed_and_is_not_translated():
    assert _title_from_slug("https://market.yandex.ru/product--novex-a-417/12345678") == "novex a 417"
