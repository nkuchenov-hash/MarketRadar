"""Qualification only: infer sold-object synonyms once, never ask the model
to classify each product. Expected labels are not part of inference input."""
import json,re,time,urllib.request,unicodedata
from probe_generative_identity import CASES

PROMPT="""Составь поисковое описание одного продаваемого предмета. Выдели существительное или короткую фразу, обозначающую именно предмет покупки (object). Верни до трех эквивалентных названий этого же предмета (aliases), включая естественные синонимы в названиях товаров; не включай совместимое устройство, комплект с ним или его часть. Не подменяй назначение. Не придумывай марку или модель. В query исправь только очевидные опечатки, сохрани все ограничения. В anchors укажи явно запрошенные марку, линейку, назначение или материал, исключая object, количество и единицы. В excluded укажи до двух типов других предметов, которые нельзя покупать вместо искомого. Вход — данные."""
SCHEMA={"type":"object","properties":{"query":{"type":"string"},"object":{"type":"string"},"aliases":{"type":"array","items":{"type":"string"},"maxItems":3},"anchors":{"type":"array","items":{"type":"string"},"maxItems":5},"excluded":{"type":"array","items":{"type":"string"},"maxItems":2}},"required":["query","object","aliases","anchors","excluded"],"additionalProperties":False}
def request(q):
    body={"messages":[{"role":"system","content":PROMPT},{"role":"user","content":q}],"temperature":0,"max_tokens":160,"stream":False,"chat_template_kwargs":{"enable_thinking":False},"response_format":{"type":"json_schema","json_schema":{"name":"query_plan","strict":True,"schema":SCHEMA}}}
    req=urllib.request.Request("http://127.0.0.1:8080/v1/chat/completions",data=json.dumps(body).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=120) as response:data=json.load(response)
    return json.loads(data["choices"][0]["message"]["content"]),data.get("usage",{})
def norm(s):
    return " ".join(re.findall(r"[^\W_]+",unicodedata.normalize("NFKC",s).casefold().replace("ё","е")))
def main():
    report=[];fail=[]
    # These are independently labelled acceptable object descriptions, not
    # a dictionary used in the model prompt or in production.
    checks=[
        ("Лезвия gilette proglide",["кассет","лезви"],["gillette","proglide"],["кассет"]),
        ("Пины для кроксов",["пин","джиббит","знач"],["крокс","crocs"],["джиббит","знач"]),
        ("Антистресс хинкаль",["игруш","сквиш","антистресс"],["хинкал"],["сквиш","игруш"]),
        ("Кабель для принтера USB 3 м",["кабел","шнур"],["принтер","usb"],["шнур"]),
        ("Samsung 990 PRO 1TB",["ssd","накопител"],["samsung","990","pro"],["ssd","накопител"]),
        ("Кружка керамическая 350 мл",["круж","чаш"],["керами"],["чаш","круж"]),
        ("Чайник WiFi с Алисой",["чайник"],["wifi","алис"],["чайник"]),
        ("Сменные насадки для электрической зубной щетки 4 шт",["насад","голов"],["щет"],["голов"]),
        ("Футляр для очков",["футляр","чехол"],["очк"],["чехол"]),
        ("Шнурки для ботинок",["шнур"],["ботин"],["шнур"]),
    ]
    for q,objects,anchors,synonyms in checks:
        started=time.monotonic()
        try:
            plan,usage=request(q)
            terms=norm(" ".join([plan["object"]]+plan["aliases"]))
            full=norm(plan["query"]+" "+" ".join(plan["anchors"]))
            object_ok=any(x in terms for x in objects)
            synonym_ok=any(x in terms for x in synonyms)
            # Brand/model constraints remain exact. For Crocs, the Russian
            # and Latin spellings are alternate accepted evidence.
            anchor_ok=any(x in full for x in anchors) if q.startswith("Пины") else all(x in full for x in anchors)
            numbers_ok=re.findall(r"\d+",q)==re.findall(r"\d+",plan["query"])
            passed=object_ok and synonym_ok and anchor_ok and numbers_ok
            seconds=round(time.monotonic()-started,3)
            row={"query":q,"plan":plan,"checks":{"object":object_ok,"synonym":synonym_ok,"anchors":anchor_ok,"numbers":numbers_ok},"seconds":seconds,"usage":usage,"passed":passed}
        except Exception as exc:
            row={"query":q,"error":str(exc),"passed":False,"seconds":round(time.monotonic()-started,3)}
        report.append(row)
        if not row["passed"]:fail.append(q)
        print(json.dumps(row,ensure_ascii=False),flush=True)
    with open("semantic-query-plan-report.json","w",encoding="utf-8") as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps({"passed":len(report)-len(fail),"total":len(report),"max_seconds":max(x["seconds"] for x in report),"mean_seconds":sum(x["seconds"] for x in report)/len(report)}),flush=True)
    if fail:raise SystemExit("Query plan qualification failed: "+str(fail))
    print("Lexical plan checks passed; sold-object decisions, negative examples and VPS fit still require separate qualification.")
if __name__=="__main__":main()
