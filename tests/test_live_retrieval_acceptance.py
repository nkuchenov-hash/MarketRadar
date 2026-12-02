from server.retail_fast import retrieval_acceptance,retrieval_gap

def test_missing_first_page_is_not_successful_retrieval():
    html={"source":"public_html","first_page_available":False,"pages_visited":[2,3,4],"sort_requested":True}
    market={"audit":{"fast":{"public_html":html},"deep":{**html,"browser_page_path":"/showcaptcha","sort_ui_confirmed":False}}}
    assert not retrieval_acceptance(market)
    market["audit"]["fast"]["public_html"]={**html,"first_page_available":True,"pages_visited":[1,2]}
    assert retrieval_acceptance(market)

def test_browser_sort_request_is_not_proof():
    assert not retrieval_acceptance({"audit":{"deep":{"sort_requested":True,"browser_page_path":"/showcaptcha","dom_snapshots":0}}})
    assert retrieval_acceptance({"audit":{"deep":{"sort_ui_confirmed":True,"browser_page_path":"/search","dom_snapshots":2}}})


def test_partial_results_report_first_page_gap_without_discarding_offers():
    market={"state":"partial","best_found":14553,"audit":{"fast":{"public_html":{"source":"public_html","first_page_available":False,"pages_visited":[3],"sort_requested":True}}}}
    assert retrieval_gap(market)=="first_price_page_missing"
    assert market["best_found"]==14553
    market["audit"]["deep"]={"source":"public_html","first_page_available":True,"pages_visited":[1],"sort_requested":True}
    assert retrieval_gap(market)==""
