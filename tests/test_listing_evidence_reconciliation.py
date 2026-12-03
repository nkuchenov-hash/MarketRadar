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
