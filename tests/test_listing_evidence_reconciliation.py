from server.mobile_cloud import reconcile_listing_offer


def test_preliminary_offer_gets_actual_identity_verdict():
    url = "https://example.test/1"
    old = {"url": url, "price": 11049, "identity_verified_ai": False}
    offers = [old]
    provisional = {url: old}
    confirmed = {**old, "identity_verified_ai": True,
                 "identity_evidence": "local_nli_and_card_evidence"}
    reconcile_listing_offer(offers, provisional, url, "match", confirmed)
    assert len(offers) == 1
    assert offers[0]["identity_verified_ai"] is True
    assert provisional[url] is offers[0]


def test_rejected_listing_is_retracted():
    url = "https://example.test/2"
    old = {"url": url, "price": 100}
    offers = [old]
    provisional = {url: old}
    reconcile_listing_offer(offers, provisional, url, "reject")
    assert offers == []
    assert provisional == {}


def test_verified_price_is_not_overwritten_by_listing():
    url = "https://example.test/3"
    old = {"url": url, "price": 150, "verified_detail": True}
    offers = [old]
    provisional = {url: old}
    reconcile_listing_offer(offers, provisional, url, "match",
                            {"url": url, "price": 100, "identity_verified_ai": True})
    assert offers[0]["price"] == 150
    assert offers[0]["verified_detail"] is True
    assert offers[0]["identity_verified_ai"] is True


def test_same_price_merge_prefers_confirmed_identity():
    from server.mobile_cloud import merge_market_offers
    url = "https://www.wildberries.ru/catalog/123456/detail.aspx"
    preliminary = {"url": url, "market_id": "wb", "price": 100,
                   "delivery_days": 2, "identity_verified_ai": False}
    checked = {**preliminary, "identity_verified_ai": True,
               "identity_evidence": "local_nli_and_card_evidence"}
    job = {"offers": [preliminary, checked]}
    merge_market_offers(job, "wb")
    assert len(job["offers"]) == 1
    assert job["offers"][0]["identity_verified_ai"] is True


def test_structural_corroboration_is_not_falsely_marked_as_ai():
    url = "https://example.test/4"
    old = {"url": url, "price": 100, "identity_verified_ai": False}
    offers = [old]
    provisional = {url: old}
    reconcile_listing_offer(offers, provisional, url, "structural",
                            {**old, "identity_evidence": "exact_title_model_and_specs"})
    assert len(offers) == 1
    assert not offers[0]["identity_verified_ai"]
    assert offers[0]["identity_evidence"] == "exact_title_model_and_specs"
