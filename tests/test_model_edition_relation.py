from server.mobile_cloud import retail_identity_evidence,typed_model_candidate,typed_model_key
from server.cloud_browser import browser_failure_code

def test_number_and_edition_must_refer_to_same_model():
    q="Acme Delta 45 Pro"
    assert retail_identity_evidence(q,"Acme Delta 45 PRO, 500 г")=="match"
    assert retail_identity_evidence(q,"Acme Delta 44 Pro, 45 шт")!="match"
    assert retail_identity_evidence(q,"Acme Delta 45, 50 Pro")!="match"
    assert retail_identity_evidence(q,"Acme Delta 45Pro")=="match"
    assert retail_identity_evidence(q,"Acme Delta 45 Max")!="match"
    card={"title":"Acme Delta 44 Pro, 45 шт","brand":"Acme","manufacturer_model":"Delta 45 Pro",
          "category":"Устройства","identity_metadata_source":"product_record"}
    assert not typed_model_candidate(q,card,typed_model_key(q,card))

def test_transport_diagnostics_do_not_expose_request_or_credentials():
    exc=RuntimeError("Page.goto: net::ERR_CONNECTION_RESET at https://private.test/?token=secret")
    assert browser_failure_code(exc)=="net::ERR_CONNECTION_RESET"
    assert browser_failure_code(ValueError("secret"))=="ValueError"
