from server.mobile_cloud import observed_model_retrieval_phrase,selection_model_brand

def test_observed_model_name_is_retrieval_only_not_inferred_brand():
    card={"title":"Настольное устройство Acme ABC-12345"}
    assert observed_model_retrieval_phrase(card,"ABC-12345",[])=="Acme ABC-12345"
    assert selection_model_brand(card,"ABC-12345",[])==""
    assert observed_model_retrieval_phrase({"title":"Настольное устройство ABC-12345"},"ABC-12345",[])=="ABC-12345"
    assert observed_model_retrieval_phrase({**card,"brand":"Maker"},"ABC-12345",[])=="Maker ABC-12345"

def test_code_spelling_is_observed_not_rewritten():
    card={"title":"Детектор Northwind XY 1841 CAD"}
    assert observed_model_retrieval_phrase(card,"XY 1841CAD",[])=="Northwind XY 1841CAD"
