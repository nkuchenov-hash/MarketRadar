import unittest
from server.product_taxonomy import CategoryIndex, category_evidence, features, inspection_context, inspection_category_score

class TaxonomyTests(unittest.TestCase):
    def setUp(self):
        self.index = CategoryIndex({
            "ru":{"a":"Дом > Фильтры для воды","b":"Дом > Чайники","c":"Одежда > Перчатки",
                  "d":"Инструменты > Перчатки"},
            "en":{"a":"Home > Water Filters","b":"Home > Kettles","c":"Clothing > Gloves",
                  "d":"Tools > Gloves"}})

    def test_bilingual_ids(self):
        self.assertEqual(self.index.rank("фильтр для воды ZX-55")[0]["category_id"],"a")
        self.assertEqual(self.index.rank("water filter")[0]["category_id"],"a")
        self.assertEqual(self.index.exact_ids("Water Filters"),["a"])

    def test_ambiguity(self):
        self.assertEqual(self.index.exact_ids("Gloves"),["c","d"])
        self.assertEqual(self.index.exact_ids("Tools > Gloves"),["d"])
        self.assertEqual(self.index.rank(""),[])

    def test_card_source_is_required_and_no_identity_promotion(self):
        result = category_evidence(self.index,"water filter",{"category":"Water Filters"})
        self.assertEqual(result["observed_category_ids"],[])
        result = category_evidence(self.index,"water filter",{
            "category":"Фильтры для воды","identity_metadata_source":"product_record"})
        self.assertEqual(result["category_overlap"],["a"])
        self.assertFalse(result["identity_verified"])

    def test_numeric_only_input_does_not_invent_category(self):
        self.assertEqual(features("12345"),set())
        self.assertEqual(self.index.rank("12345"),[])

    def test_context_requires_distinct_agreeing_records(self):
        a={"url":"one","category":"Water Filters","identity_metadata_source":"product_record"}
        b={**a,"url":"two","category":"Фильтры для воды"}
        c={**a,"url":"three","category":"Kettles"}
        for rows in ([a],[a,a],[a,b,c],[a,{**b,"identity_metadata_source":""}]):
            self.assertIsNone(inspection_context(self.index,"unknown model",rows)["corroborated_category"])
        context=inspection_context(self.index,"unknown model",[a,b])
        self.assertEqual(context["corroborated_category"],"a")
        self.assertEqual(inspection_category_score(self.index,context,b),1)
        self.assertEqual(inspection_category_score(self.index,context,c),0)
        self.assertEqual(inspection_category_score(self.index,context,{"category":"Water Filters"}),0)

if __name__=="__main__":
    unittest.main()
