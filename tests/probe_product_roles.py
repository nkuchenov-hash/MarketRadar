"""Offline four-way product role evaluation. No production acceptance logic."""
import os,time,json,resource,unicodedata
from pathlib import Path
import torch
from transformers import AutoTokenizer,AutoModelForSequenceClassification

# Category-diverse, held-out buyer requests. A substitute label does not
# establish physical compatibility: only explicit evidence can do that.
CASES=[
 ("лезвия жилет про глайд",[
  ("GILLETTE Кассеты для бритья Fusion ProGlide, 2 шт.","relevant"),
  ("Кассеты Gillette Fusion ProGlide Power, 4 шт.","relevant"),
  ("Кассеты стороннего производителя, совместимые с Gillette ProGlide, 8 шт.","substitute"),
  ("Мужская бритва Gillette ProGlide с одной кассетой","complementary"),
  ("Шампунь Gillette","irrelevant")]),
 ("Картридж Brother TN-2420",[
  ("Тонер-картридж Brother TN-2420","relevant"),
  ("Картридж EasyPrint совместимый с Brother TN-2420","substitute"),
  ("Фотобарабан Brother DR-2400 для принтера","complementary"),
  ("Картридж HP 85A","irrelevant")]),
 ("Кофе в зернах 1 кг",[
  ("Кофе натуральный зерновой 1000 г","relevant"),
  ("Кофе в зернах 500 г","substitute"),
  ("Электрическая кофемолка","complementary"),
  ("Корм для кошек 1 кг","irrelevant")]),
 ("Пылесос Dyson V15 Detect",[
  ("Беспроводной пылесос Dyson V15 Detect Absolute","relevant"),
  ("Беспроводной пылесос Dyson V12 Detect Slim","substitute"),
  ("Сменный фильтр для Dyson V15 Detect","complementary"),
  ("Миксер Bosch","irrelevant")]),
 ("Пины для кроксов",[
  ("Джиббитсы для обуви Crocs 10 шт","relevant"),
  ("Набор значков для сабо Crocs","relevant"),
  ("Кроксы с пинами для украшения","complementary"),
  ("Кабель USB-C","irrelevant")]),
 ("Футляр для очков",[
  ("Чехол для хранения очков","relevant"),
  ("Мягкий мешочек для очков","relevant"),
  ("Очки в комплекте с футляром","complementary"),
  ("Футляр для слухового аппарата","irrelevant")]),
 ("Кабель USB-C 2 метра",[
  ("Шнур Type-C 2 м","relevant"),
  ("Кабель USB-C 1 метр","substitute"),
  ("Сетевой адаптер USB-C для кабеля","complementary"),
  ("Ремень для камеры","irrelevant")]),
 ("Крем для рук 100 мл",[
  ("Увлажняющий крем для рук 0,1 л","relevant"),
  ("Крем для рук 50 мл","substitute"),
  ("Перчатки для ухода за руками","complementary"),
  ("Порошок для стирки","irrelevant")]),
 ("Яндекс Станция Мини 3 Про",[
  ("Умная колонка Яндекс Станция Мини 3 Pro","relevant"),
  ("Яндекс Станция Мини 3","substitute"),
  ("Климатический модуль для Яндекс Станции Мини 3 Про","complementary"),
  ("Наушники проводные","irrelevant")]),
 ("Электрический чайник с Wi-Fi",[
  ("Умный электрочайник WiFi с регулировкой температуры","relevant"),
  ("Электрочайник без Wi-Fi","substitute"),
  ("Wi-Fi розетка для электрочайника","complementary"),
  ("Книга кулинарных рецептов","irrelevant")])
]
LABELS=["irrelevant","complementary","substitute","relevant"]
def document(title):
 return "\n".join(["title: "+title,"category: unknown","brand: unknown",
 "gender: unknown","age_group: unknown","marketplace_sellers: unknown","attributes: unknown"])
def normalize(s):
 return unicodedata.normalize("NFC",s.lower()).replace("i\u0307","i")
def main():
 torch.set_num_threads(2);torch.set_num_interop_threads(1)
 root=os.environ["MODEL_DIR"]
 start=time.monotonic()
 tok=AutoTokenizer.from_pretrained(root,trust_remote_code=True,local_files_only=True)
 model=AutoModelForSequenceClassification.from_pretrained(root,trust_remote_code=True,local_files_only=True,use_safetensors=True).eval()
 assert [model.config.id2label[i] for i in range(4)]==LABELS
 startup=time.monotonic()-start
 # Int8 CPU dynamic quantization reduces linear weights, but the embedding
 # matrix remains in the original dtype. Report actual resource use.
 model=torch.ao.quantization.quantize_dynamic(model,{torch.nn.Linear},dtype=torch.qint8,inplace=True)
 def score(q,titles):
  inputs=tok([normalize(q)]*len(titles),[normalize(document(t)) for t in titles],
             padding=True,truncation=True,max_length=192,return_tensors="pt")
  inputs={k:v for k,v in inputs.items() if k in ("input_ids","attention_mask")}
  with torch.inference_mode():out=model(**inputs).logits.softmax(-1)
  return out.tolist()
 rows=[];confusion={a:{b:0 for b in LABELS} for a in LABELS}
 for q,items in CASES:
  start=time.monotonic();scores=score(q,[t for t,_ in items]);elapsed=time.monotonic()-start
  for (t,expected),s in zip(items,scores):
   actual=LABELS[max(range(4),key=lambda i:s[i])]
   confusion[expected][actual]+=1
   row={"query":q,"title":t,"expected":expected,"actual":actual,"scores":dict(zip(LABELS,s)),"batch_seconds":elapsed}
   rows.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
 titles=[t for _,items in CASES for t,_ in items][:32]
 start=time.monotonic()
 for i in range(0,len(titles),8):score("Товар конкретной модели",titles[i:i+8])
 warm=time.monotonic()-start
 n=len(rows);correct=sum(r["actual"]==r["expected"] for r in rows)
 fp=sum(r["actual"]=="relevant" and r["expected"]!="relevant" for r in rows)
 fn=sum(r["expected"]=="relevant" and r["actual"]!="relevant" for r in rows)
 summary={"rows":n,"correct":correct,"false_exact":fp,"missed_exact":fn,"warm_32_seconds":warm,"startup_seconds":startup,"rss_kb":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,"confusion":confusion}
 print(json.dumps(summary,ensure_ascii=False),flush=True)
 Path("/out/product-role-report.json").write_text(json.dumps({"summary":summary,"rows":rows},ensure_ascii=False,indent=2))
 if fp or fn or correct/n<.90 or warm>5:raise SystemExit("Product role classification not qualified")
if __name__=="__main__":main()
