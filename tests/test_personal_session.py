import os
from unittest.mock import patch
from fastapi.testclient import TestClient
from server import main
from server import gigachat_identity as gi

def test_personal_grant_is_scoped_single_use_and_cookie_is_private(monkeypatch):
    monkeypatch.setenv("MARKETRADAR_MOBILE_ACCESS_KEY","test-only-server-access")
    monkeypatch.setenv("MARKETRADAR_GIGACHAT_PERSONAL_TEST","true")
    monkeypatch.setattr(gi,"key_ready",lambda:True)
    monkeypatch.setattr(main,"SECURE",True)
    main.PERSONAL_LINK_USED.clear()
    main.RATE.clear()
    grant=main.mint_personal_grant()
    assert "test-only-server-access" not in grant
    assert not main._valid_personal_token(grant,"session",main.PERSONAL_SESSION_TTL)
    with TestClient(main.app,base_url="https://testserver") as client:
        r=client.post("/api/mobile/browser/personal-session",json={"grant":grant})
        assert r.status_code==200,r.text
        cookie=r.headers["set-cookie"]
        assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=strict" in cookie
        assert "test-only-server-access" not in cookie
        assert client.post("/api/mobile/browser/personal-session",json={"grant":grant}).status_code==401
        with patch("server.main.cloud_browser.available",return_value=(True,"ok")),patch("server.main.mobile_cloud.start_job",return_value={"id":"test-id","state":"running"}) as start:
            data={"query":"product","shops":["ozon"]}
            r=client.post("/api/mobile/browser/start",json=data,headers={"X-MarketRadar-Personal-Test":"1"})
            assert r.status_code==202,r.text
            assert start.call_args.kwargs["personal_identity"] is True
            main.RATE.clear()
            r=client.post("/api/mobile/browser/start",json=data,headers={"X-MarketRadar-Guest":"1"})
            assert r.status_code==202,r.text
            assert "personal_identity" not in start.call_args.kwargs
    main.RATE.clear()

def test_expired_or_tampered_grants_rejected(monkeypatch):
    monkeypatch.setenv("MARKETRADAR_MOBILE_ACCESS_KEY","test-only-key")
    token=main.mint_personal_grant()
    assert not main._valid_personal_token(token[:-1]+("a" if token[-1]!="a" else "b"),"grant",main.PERSONAL_LINK_TTL)
    with patch("server.main.time.time",return_value=main.time.time()+301):
        assert not main._valid_personal_token(token,"grant",main.PERSONAL_LINK_TTL)
