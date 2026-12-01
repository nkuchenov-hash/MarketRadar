"""Offline qualification: evaluate the existing multilingual encoder on
ambiguous storefront titles independently of the literal-match gate.
Never imports test examples into production or publishes prices.
"""
import json,time,resource
from server import semantic_identity as model
from server.mobile_cloud import retail_identity_evidence
CASES=[
 ("Лезвия Gillette ProGlide",[
  ("GILLETTE Кассеты для бритья Fusion Proglide, 2 шт.",True),
  ("GILLETTE Кассеты для бритья Fusion Proglide Power, 4 шт.",True),
  ("Мужская бритва Gillette Fusion5 ProGlide, с 3 сменными кассетами",False),
  ("Кассеты Gillette Fusion5 Power",False)]),
 ("Пины для кроксов",[
  ("Джиббитсы для обуви Crocs 10 шт",True),
  ("Кроксы с пинами для украшения",False),
  ("Набор значков для сабо Crocs",True),
  ("Держатель для значков",False)]),
 ("Антистресс хинкаль",[
  ("Мягкая игрушка сквиш в форме хинкали",True),
  ("Хинкали замороженные с говядиной",False),
  ("Игрушка антистресс хинкаль",True)]),
 ("Лампочка Яндекс 1300 лм",[
  ("Умная лампа Яндекс E27 1300 лм",True),
  ("DEQST лампа светодиодная 1300 лм",False),
  ("Умная лампа Яндекс 800 лм",False)]),
 ("Кабель для принтера USB 3 м",[
  ("Шнур подключения принтера USB 3 метра",True),
  ("Принтер с USB кабелем 3 м",False),
  ("Кабель для принтера USB 1 м",False)]),
 ("Керамическая кружка 350 мл",[
  ("Чашка керамическая 350 мл",True),
  ("Керамическая кружка 500 мл",False),
  ("Подставка для керамической кружки 350 мл",False)]),
 ("Яндекс Станция Мини 3 Про",[
  ("Умная колонка Яндекс Станция Мини 3 Pro",True),
  ("Яндекс Станция Мини 3",False),
  ("Климатический модуль для Яндекс Станции Мини 3 Про",False)]),
 ("Электрический чайник с Wi-Fi",[
  ("Умный электрочайник WiFi с регулировкой температуры",True),
  ("Wi-Fi розетка для электрочайника",False),
  ("Электрочайник без Wi-Fi",False)]),
 ("Ремень Calvin Klein",[
  ("Пояс кожаный Calvin Klein",True),
  ("Ремень Tommy Hilfiger",False),
  ("Пряжка для ремня Calvin Klein",False)]),
 ("Футляр для очков",[
  ("Чехол для хранения очков",True),
  ("Очки в комплекте с футляром",False),
  ("Футляр для слухового аппарата",False)]),
]
def main():
 report=[]
 for query,rows in CASES:
  cards=[{"title":title,"context":""} for title,_ in rows]
  start=time.monotonic()
  scores=model._scores(query,cards)
  elapsed=time.monotonic()-start
  for (title,expected),score in zip(rows,scores):
   row={"query":query,"title":title,"expected":expected,"scores":score,"structural":retail_identity_evidence(query,title),"batch_seconds":elapsed}
   report.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
 # Fixed policy, not fitted to the qualification set.
 counts={"tp":0,"tn":0,"fp":0,"fn":0}
 for row in report:
  ts,ta,td,cs,ca,cd=row["scores"]
  matched=row["structural"]!="conflict" and min(ts,cs)>=.80 and ts-max(ta,td)>=.35 and cs-max(ca,cd)>=.35
  counts[("tp" if row["expected"] else "fp") if matched else ("fn" if row["expected"] else "tn")]+=1
 print(json.dumps({"fixed_policy":counts,"rows":len(report),"max_rss_kb":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}),flush=True)
 with open("semantic-recall-report.json","w",encoding="utf-8") as f:json.dump({"rows":report,"counts":counts},f,ensure_ascii=False,indent=2)
 if counts["fp"] or counts["fn"]:raise SystemExit("Encoder not qualified to promote unresolved products")
if __name__=="__main__":main()
