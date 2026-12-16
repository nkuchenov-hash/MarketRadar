"""Live AI regression on observed screenshot text plus independent fixtures.

No marketplace calls are made here. Prices and URLs are test evidence, not
claims about today's offers. Actual marketplace acceptance remains separate.
"""
import asyncio
import json
from server import mobile_cloud as mc,publication_identity as gate
from server.retail_fast import observe_catalog_card
from server.gigachat_identity import _instance

CASES=[
    ("Лезвия Gillette ProGlide",[
        ("Кассеты для бритья ProGlide 2 шт GILLETTE","",546,"match"),
        ("Кассеты для бритья ProGlide 2 шт GILLETTE","",575,"match"),
        ("Подставка для станка Gillette ProGlide без кассет","",100,"reject"),
        ("Сменные кассеты Gillette Mach3","",450,"reject"),
    ]),
    ("Чайник Wi-Fi",[
        ("Электрический чайник с удалённым управлением","Поддерживает подключение по Wi-Fi.",2100,"match"),
        ("Чайник 1,7 л","Мощность 2200 Вт.",900,"unclear"),
        ("Электрический чайник","Wi-Fi не поддерживается.",800,"reject"),
    ]),
    ("Сумка для ноутбука 15,6 дюйма",[
        ("Сумка для ноутбука диагональю 15.6 дюйма","",1800,"match"),
        ("Сумка для ноутбука 13 дюймов","",1100,"reject"),
        ("Ноутбук 15,6 дюйма","Сумка не входит в комплект.",45000,"reject"),
    ])
]

async def main():
    report=[]
    for query,cases in CASES:
        job={"id":"probe","query":query,"original_query":query,"state":"running",
             "shops":["ozon","wb","ym"],"policy":{"max_days":3},
             "offers":[],"_observed_catalog":{},"_personal_identity_gate":True}
        expected={}
        for i,(title,context,price,verdict) in enumerate(cases):
            shop=("wb","ym","ozon")[i%3]
            n=123456789+i
            url={"wb":f"https://www.wildberries.ru/catalog/{n}/detail.aspx",
                 "ym":f"https://market.yandex.ru/card/example/{n}",
                 "ozon":f"https://www.ozon.ru/product/{n}/"}[shop]
            observe_catalog_card(job,shop,{"title":title,"context":context,"price":price,
                "source":"dom","delivery_days":2,"delivery_hint":"послезавтра","url":url})
            expected[url]=verdict
        done=asyncio.Event()
        done.set()
        await mc.run_personal_publication(job,done)
        view=mc.personal_publication_view(job)
        ledger=job.get("_publication_identity",{})
        actual={o["url"]:ledger.get(gate.evidence(view,o)) for o in view["offers"]}
        report.append({"query":query,"expected":list(expected.values()),
                       "actual":[actual.get(u) for u in expected],
                       "matched_prices":sorted(o["price"] for o in gate.visible(view)),
                       "pass":actual==expected})
        assert not job.get("_publication_identity_error"),job.get("_publication_identity_error")
    print("LIVE_CANDIDATE_REGRESSION",json.dumps(report,ensure_ascii=False),flush=True)
    print("API_USAGE",json.dumps(_instance().usage()),flush=True)
    assert all(r["pass"] for r in report),"Live model did not satisfy candidate regression"

if __name__=="__main__":
    asyncio.run(main())
