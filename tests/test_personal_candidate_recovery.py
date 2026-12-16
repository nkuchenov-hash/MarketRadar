"""Regression of the missing-candidate publication path.
Storefront records below are fixtures; no claim of current market prices.
"""
import asyncio
from server import mobile_cloud as mc, publication_identity as gate
from server.retail_fast import observe_catalog_card

class FakeModel:
    def __init__(self):self.rows=[]
    async def classify(self,rows):
        self.rows.extend(rows)
        return ["reject" if "держатель" in c["title"].lower() or "не поддерживает" in c["context"] else
                "unclear" if "неизвестно" in c["title"].lower() else "match" for _,c in rows]

def make(query="Лезвия Gillette ProGlide"):
    return {"id":"personal-regression","state":"running","query":query,"original_query":query,
            "comparison_kind":"selection","policy":{"max_days":3},"shops":["ozon","wb","ym"],
            "offers":[],"_observed_catalog":{},"_personal_identity_gate":True,
            "markets":{s:{"state":"partial","coverage_complete":False} for s in ("ozon","wb","ym")},
            "errors":[],"finished":None}

def observed(job,shop,number,title,price,delivery=2,context=""):
    urls={"wb":f"https://www.wildberries.ru/catalog/{number}/detail.aspx",
          "ym":f"https://market.yandex.ru/card/example/{number}",
          "ozon":f"https://www.ozon.ru/product/{number}/"}
    url=urls[shop]
    observe_catalog_card(job,shop,{"url":url,"title":title,"price":price,"source":"dom",
        "delivery_days":delivery,"delivery_hint":"послезавтра","context":context,"price_condition":"Цена из выдачи"})
    return url

def check(job,model,monkeypatch):
    monkeypatch.setattr(gate.gigachat_identity,"_instance",lambda:model)
    async def run():
        done=asyncio.Event()
        done.set()
        await mc.run_personal_publication(job,done)
    asyncio.run(run())
    monkeypatch.setitem(mc.JOBS,job["id"],job)
    return mc.job_status(job["id"])

def test_previously_unchecked_storefront_cards_enter_comparison(monkeypatch):
    job=make()
    title="Кассеты для бритья ProGlide 2 шт GILLETTE"
    for i,price in enumerate((546,575)):
        observed(job,"wb",123456789+i,title,price)
    observed(job,"ym",123456789,"Кассеты Gillette ProGlide 4 шт",1090)
    observed(job,"ozon",123456789,"Держатель Gillette ProGlide",100)
    model=FakeModel()
    result=check(job,model,monkeypatch)
    assert [o["price"] for o in result["offers"]]==[546,575,1090]
    assert all(o["identity_verified_ai"] and not o["verified_detail"] for o in result["offers"])
    assert all(o["delivery_days"]==2 for o in result["offers"])
    assert not result["observed_candidates"]
    assert result["markets"]["ozon"]["identity_publication"]["rejected"]==1
    assert len(model.rows)==3 # repeated title is assessed once, price and URL remain separate

def test_other_categories_use_same_path_and_unknown_stays_unconfirmed(monkeypatch):
    job=make("Чайник Wi-Fi")
    observed(job,"wb",123456789,"Умный электрический чайник",2000,context="Поддерживает Wi-Fi")
    observed(job,"ym",123456789,"Чайник неизвестно",1500)
    observed(job,"ozon",123456789,"Чайник электрический",1300,context="не поддерживает Wi-Fi")
    result=check(job,FakeModel(),monkeypatch)
    assert [o["price"] for o in result["offers"]]==[2000]
    assert [o["price"] for o in result["observed_candidates"]]==[1500]

def test_detail_conflict_and_changed_price_do_not_restore_old_listing(monkeypatch):
    job=make("Чайник Wi-Fi")
    u=observed(job,"wb",123456789,"Умный электрический чайник",1000,context="Wi-Fi")
    v=observed(job,"wb",123456790,"Чайник с Wi-Fi",1500)
    job["_detail_cache"]={"wb":{
        u:{"state":"ok","heading":"Умный электрический чайник","detail_text":"не поддерживает Wi-Fi","primary_price":1000},
        v:{"state":"ok","heading":"Чайник с Wi-Fi","primary_price":2500}}}
    result=check(job,FakeModel(),monkeypatch)
    assert not result["offers"]
    view=mc.personal_publication_view(job)
    job["_personal_publication_final"]={k:view[k] for k in ("offers","_observed_catalog")}
    job.pop("_detail_cache")
    assert not mc.job_status(job["id"])["offers"]

def test_legacy_job_is_unchanged(monkeypatch):
    job=make()
    observed(job,"wb",123456789,"Кассеты для бритья ProGlide 2 шт GILLETTE",546)
    job["_personal_identity_gate"]=False
    monkeypatch.setitem(mc.JOBS,job["id"],job)
    assert not mc.job_status(job["id"])["offers"]
    assert len(mc.job_status(job["id"])["observed_candidates"])==1


def test_publication_reports_specific_budget_or_auth_error(monkeypatch):
    class Broken:
        async def classify(self,rows):
            raise gate.gigachat_identity.IdentityUnavailable("GigaChat HTTP 401")
    job=make()
    observed(job,"wb",123456789,"Товар",546)
    result=check(job,Broken(),monkeypatch)
    assert not result["offers"]
    assert result["markets"]["wb"]["identity_publication"]["error"]=="Authorization401"
    assert result["timings"]["identity_publication"]["stop_reason"]=="Authorization401"
    assert result["timings"]["identity_publication"]["texts_submitted"]==1
    assert result["markets"]["wb"]["identity_candidates"]["selected"]==1

def test_missing_delivery_and_candidate_cutoff_are_reported(monkeypatch):
    job=make()
    monkeypatch.setattr(mc,"PERSONAL_CANDIDATES_PER_MARKET",1)
    observed(job,"wb",123456789,"Товар A",546)
    observed(job,"wb",123456790,"Товар B",575)
    u=observed(job,"wb",123456791,"Товар C",100)
    job["_observed_catalog"][("wb",u)]["delivery_days"]=None
    result=check(job,FakeModel(),monkeypatch)
    stats=result["markets"]["wb"]["identity_candidates"]
    assert stats=={"observed":3,"missing_price_or_date":1,"changed_detail":0,"eligible":2,"selected":1}
    assert not result["markets"]["wb"]["coverage_complete"]
