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
    assert _amount("0") == 0


def test_invalid_monetary_strings_and_nonfinite_values():
    for value in ("-99", "99-199", "4 x 99", "SKU 123456", "99 руб/мес",
                  "1.2.3", "99abc", float("nan"), float("inf"), float("-inf")):
        assert _amount(value) == 0


def test_small_and_grouped_monetary_strings():
    for value, expected in (("49", 49), ("99,50 ₽", 99), ("1 299", 1299),
                            ("1\u202f299,00", 1299), ("50 руб.", 50)):
        assert _amount(value) == expected
