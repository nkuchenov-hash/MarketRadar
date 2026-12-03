from server.observed_transliteration import propose_from_cards
from server import mobile_cloud as m


def cards(*titles):
    return [{"url": "https://market.yandex.ru/card/example/" + str(i+10000),
             "title": title} for i,title in enumerate(titles)]


def test_reproduce_production_transliteration_from_actual_listing_titles():
    rows = cards(
        "GILLETTE Fusion 5 ProGlide Сменные кассеты для бритья с 5 лезвиями, мужские, 2 шт",
        "Gillette Fusion 5 ProGlide Power Сменные кассеты для бритья с 5 лезвиями, мужские, 2 шт",
        "Сменные кассеты Gillette Fusion Proglide Power с 5 лезвиями для точного бритья",
        "Жилет светоотражающий",
        "Умная колонка Яндекс Станция Мини 3 Про",
        "Лезвия Gillette Mach3")
    query = "Лезвия жилет про глайд"
    assert propose_from_cards(query, rows) == ("Лезвия gillette proglide", 3)
    job = {"query": query, "original_query": query, "_query_spelling": {}}
    assert m.effective_catalog_query(job, "ym", rows) == "Лезвия gillette proglide"
    assert job["_query_spelling"]["source"] == "observed_transliteration"
    # Spelling alone must not accept a handle instead of the requested object.
    assert not m.retail_exact_product(job["_query_spelling"]["query"], "Станок Gillette ProGlide")


def test_cross_category_holdout_and_quantity_preservation():
    rows = cards("Картридж Canon Pixma черный 4 шт",
                 "Картридж Canon Pixma комплект 4 шт",
                 "Картридж Canon Pixma цветной 4 шт")
    assert propose_from_cards("Картридж кэнон пиксма 4 шт",rows) == (
        "Картридж canon pixma 4 шт",3)
    assert propose_from_cards("Картридж кэнон пиксма", rows[:2]) == ("",0)
    assert propose_from_cards("Картридж кэнон пиксма", [rows[0]]*3) == ("",0)


def test_does_not_replace_category_or_accept_competing_spellings():
    rows = cards("Canon Pixma принтер", "Canon Pixma МФУ", "Canon Pixma фотопринтер")
    assert propose_from_cards("Картридж кэнон пиксма", rows) == ("",0)
    rows = cards(*(["Картридж Canon Pixma"]*3+["Картридж Kanon Pixma"]*3))
    assert propose_from_cards("Картридж кэнон пиксма", rows) == ("",0)
    assert propose_from_cards("Жилет для работы",rows) == ("",0)
