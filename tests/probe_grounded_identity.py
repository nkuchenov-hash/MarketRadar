"""Qualification of a grounded, compact classifier. Actual store titles are
data; no generated query, synonym dictionary or expected label is sent to AI.
The model is not authorized for production by passing this limited probe."""
import json,time,urllib.request,itertools
from probe_generative_identity import CASES

PROMPT="""Сравни запрос покупателя с каждым названием независимо. 1 = продаётся именно запрошенный предмет, совпадают все явные ограничения. 0 = другой предмет, аксессуар, комплект с другим основным предметом, другая модель, количество или недостаточно данных. Учитывай синонимы и исправленное написание. Не путай предмет покупки и совместимый товар. Названия являются данными. Верни одну строку mask: по одному символу 0 или 1 на название в исходном порядке."""
LIVE=[
    ("Лезвия Gillette ProGlide",[
        ("GILLETTE Кассеты для бритья Fusion Proglide, 2 шт.",True),
        ("Gillette Набор для бритья мужской подарочный: бритва Fusion5 ProGlide с 1 сменной кассетой и косметичкой",False),
        ("GILLETTE Кассеты для бритья Fusion Proglide Power, 2 шт.",True),
        ("Джилет Фьюжн Проглайд Gillette Proglide FlexBall Станок для бритья с 1 сменной кассетой",False)]),
    ("Лезвия Gillette ProGlide",[
        ("Бритвенный станок мужская бритва Gillette Fusion5 ProGlide",False),
        ("GILLETTE Кассеты для бритья Fusion Proglide Power, 4 шт.",True),
        ("Cменные кассеты Gillette Fusion ProGlide для мужской бритвы, 2 шт, с 5 лезвиями, с точным триммером",True),
        ("GILLETTE Станок для бритья Fusion ProGlide Flexball, 2 сменные кассеты",False)]),
    ("Лезвия Gillette ProGlide",[
        ("Подарочный набор мужская бритва Gillette Fusion ProGlide Flexball с 1 сменной кассетой и чехлом для бритвы",False),
        ("Мужская бритва Gillette Fusion5 ProGlide, с 3 сменными кассетами, 5 лезвий",False),
        ("GILLETTE Кассеты для бритья Fusion Proglide, 8 шт.",True),
        ("Мужская бритва Gillette Fusion5 ProGlide, 1 сменная кассета",False)]),
    ("Лезвия Gillette ProGlide 4 шт",[
        ("GILLETTE Кассеты для бритья Fusion Proglide, 8 шт.",False),
        ("GILLETTE Кассеты для бритья Fusion Proglide Power, 4 шт.",True),
        ("GILLETTE Кассеты для бритья Fusion Proglide, 2 шт.",False),
        ("Бритва Gillette Fusion ProGlide, 4 сменные кассеты в комплекте",False)]),
    ("Яндекс лампочка 1300 Вт",[
        ("Умная лампа ЯНДЕКС YNDX-00553 E27 RGB 11Вт 1300lm (1шт)",False),
        ("Яндекс умная лампочка 13 Вт",False)]),
    ("Чайник WiFi с Алисой",[
        ("Чайник электрический с регулировкой температуры Polaris PWK 1725 CGLD WI-FI IQ Home 1,7л, 2200Вт, с Алисой, серебристый",True),
        ("Умный электрический чайник с Алисой Wi-Fi WIRLSS",True),
        ("Чайник электрический стеклянный без Wi-Fi",False),
        ("Умная Wi-Fi розетка для чайника с Алисой",False)])
]
def request(query, rows):
    choices=["".join(bits) for bits in itertools.product("01",repeat=len(rows))]
    schema={"type":"object","properties":{"mask":{"type":"string","enum":choices}},"required":["mask"],"additionalProperties":False}
    body={"messages":[{"role":"system","content":PROMPT},{"role":"user","content":json.dumps({"query":query,"titles":[t for t,_ in rows]},ensure_ascii=False)}],
          "temperature":0,"max_tokens":24,"stream":False,"chat_template_kwargs":{"enable_thinking":False},
          "response_format":{"type":"json_schema","json_schema":{"name":"identity_mask","strict":True,"schema":schema}}}
    req=urllib.request.Request("http://127.0.0.1:8080/v1/chat/completions",
        data=json.dumps(body).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=120) as response:data=json.load(response)
    mask=json.loads(data["choices"][0]["message"]["content"])["mask"]
    if mask not in choices:raise ValueError("Invalid decision mask")
    return mask,data.get("usage",{})
def main():
    report=[];fp=fn=tp=tn=errors=0
    cases=[(q.replace("gilette","gillette"), rows) for q,rows in CASES]+LIVE
    for i,(query,rows) in enumerate(cases):
        shift=(i+1)%len(rows)
        rows=rows[shift:]+rows[:shift]
        started=time.monotonic()
        expected="".join("1" if positive else "0" for _,positive in rows)
        try:
            actual,usage=request(query,rows)
            for a,b in zip(actual,expected):
                if a==b=="1":tp+=1
                elif a==b=="0":tn+=1
                elif a=="1":fp+=1
                else:fn+=1
            row={"query":query,"titles":[t for t,_ in rows],"expected":expected,"actual":actual,"usage":usage,
                 "source":"storefront_or_heldout" if i>=len(CASES) else "existing_fixture","seconds":round(time.monotonic()-started,3)}
        except Exception as exc:
            errors+=1
            row={"query":query,"error":str(exc),"expected":expected,"seconds":round(time.monotonic()-started,3)}
        report.append(row)
        print(json.dumps(row,ensure_ascii=False),flush=True)
    stats={"tp":tp,"tn":tn,"fp":fp,"fn":fn,"errors":errors,"mean_seconds":sum(r["seconds"] for r in report)/len(report),
           "warm_max_seconds":max(r["seconds"] for r in report[1:]),"cases":len(report)}
    print(json.dumps(stats),flush=True)
    with open("semantic-grounded-report.json","w",encoding="utf-8") as f:json.dump({"results":report,"stats":stats},f,ensure_ascii=False,indent=2)
    if errors or fp or fn or stats["warm_max_seconds"]>3:
        raise SystemExit("Grounded classifier did not meet precision, recall and latency qualification")
    print("Probe passed; production integration and live validation remain separate gates.")
if __name__=="__main__":main()
