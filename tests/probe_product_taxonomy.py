"""Check the real pinned taxonomy and report its limitations, not a release gate."""
import json, sys, time
from server.product_taxonomy import load_index

start=time.monotonic()
index=load_index(sys.argv[1],sys.argv[2])
load_seconds=time.monotonic()-start
assert len(index.labels)>1000
# Examples are diagnostics, not training data or rules.
queries=[
 "лезвия жилет про глайд","пины для кроксов","картридж Brother TN-2420",
 "кофе в зернах 1 кг","Яндекс Станция Мини 3 Про","футляр для очков",
 "ремень генератора","моторное масло 5w30","объектив для фотоаппарата",
 "кисть для макияжа","иглы для швейной машинки","детский матрас 120 на 60",
 "шнур Type-C 2 м","стекло для часов","сменная насадка электрической зубной щётки",
 "шайба М6","корм для кошек","сетевой фильтр","переходник для монитора","порошок для стирки"
]
start=time.monotonic()
rows=[{"query":q,"hypotheses":index.rank(q)} for q in queries]
report={"taxonomy_ids":len(index.labels),"load_seconds":load_seconds,
        "query_seconds":time.monotonic()-start,"queries":rows}
print(json.dumps(report,ensure_ascii=False,indent=2))
with open("taxonomy-report.json","w",encoding="utf-8") as f:
    json.dump(report,f,ensure_ascii=False,indent=2)
