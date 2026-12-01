"""Independent search-relevance qualification. Scores rank candidates;
they never certify product identity or authorize price pruning."""
import json,os,time,resource,math
from pathlib import Path
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from probe_semantic_recall import CASES

EXTRA=[
 ("лезвия жилет про глайд",[
  ("GILLETTE Кассеты для бритья Fusion Proglide, 2 шт.",True),
  ("Мужская бритва Gillette Fusion5 ProGlide с кассетой",False),
  ("Кассеты Gillette Mach3, 4 шт.",False)]),
 ("Пылесос Dyson V15 Detect",[
  ("Беспроводной пылесос Dyson V15 Detect Absolute",True),
  ("Фильтр для Dyson V15 Detect",False),
  ("Пылесос Dyson V12 Detect Slim",False)]),
 ("Бумага А4 80 г/м² 500 листов",[
  ("Офисная бумага А4 80 г/м2 500 листов",True),
  ("Бумага А4 160 г/м2 500 листов",False),
  ("Офисная бумага А3 80 г/м2 500 листов",False)]),
 ("Кофе в зернах 1 кг",[
  ("Кофе натуральный зерновой 1000 г",True),
  ("Кофе молотый 1 кг",False),
  ("Кофе зерновой 250 г",False)]),
 ("Кабель USB-C 2 метра",[
  ("Шнур Type-C 2 м",True),
  ("USB-C кабель 1 метр",False),
  ("Адаптер USB-C для кабеля",False)]),
 ("Корм для стерилизованных кошек 2 кг",[
  ("Сухой корм для стерилизованных кошек 2 кг",True),
  ("Корм для собак 2 кг",False),
  ("Корм для стерилизованных кошек 400 г",False)]),
]
def main():
 root=Path(os.environ["RERANKER_DIR"])
 opts=ort.SessionOptions();opts.intra_op_num_threads=2;opts.inter_op_num_threads=1
 started=time.monotonic()
 session=ort.InferenceSession(str(root/"model.onnx"),sess_options=opts,providers=["CPUExecutionProvider"])
 tokenizer=Tokenizer.from_file(str(root/"tokenizer.json"))
 tokenizer.enable_truncation(max_length=128)
 tokenizer.enable_padding()
 names={x.name for x in session.get_inputs()}
 startup=time.monotonic()-started
 def score(query,titles):
  encoded=tokenizer.encode_batch([(query,t) for t in titles])
  fields={"input_ids":np.array([x.ids for x in encoded],dtype=np.int64),
          "attention_mask":np.array([x.attention_mask for x in encoded],dtype=np.int64),
          "token_type_ids":np.array([x.type_ids for x in encoded],dtype=np.int64)}
  logits=session.run(None,{k:v for k,v in fields.items() if k in names})[0]
  if logits.size!=len(titles):raise RuntimeError("Expected one relevance logit per pair")
  if not np.all(np.isfinite(logits)):raise RuntimeError("Nonfinite logits")
  return logits.reshape(-1).tolist()
 report=[];correct=total=top1=full_order=0
 for q,rows in CASES+EXTRA:
  start=time.monotonic()
  logits=score(q,[t for t,_ in rows])
  sec=time.monotonic()-start
  order=sorted(range(len(rows)),key=lambda i:-logits[i])
  positives=[i for i,(_,ok) in enumerate(rows) if ok]
  negatives=[i for i,(_,ok) in enumerate(rows) if not ok]
  pairs=[logits[i]>logits[j] for i in positives for j in negatives]
  correct+=sum(pairs);total+=len(pairs)
  top1+=int(rows[order[0]][1]);full_order+=int(all(pairs))
  row={"query":q,"seconds":sec,"top1_correct":rows[order[0]][1],"all_positives_above_negatives":all(pairs),
       "ranked":[{"title":rows[i][0],"expected":rows[i][1],"logit":logits[i]} for i in order]}
  report.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
 # Measure warmed batch throughput without inventing storefront coverage.
 titles=[t for _,rows in CASES+EXTRA for t,_ in rows][:32]
 start=time.monotonic()
 for offset in range(0,len(titles),8):score("Товар с заданной моделью и характеристиками",titles[offset:offset+8])
 batch_seconds=time.monotonic()-start
 stats={"queries":len(report),"top1":top1,"full_order":full_order,"pairwise_correct":correct,"pairwise_total":total,
        "startup_seconds":startup,"warm_32_seconds":batch_seconds,
        "max_rss_kb":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "revision":(root/"revision.txt").read_text().strip()}
 print(json.dumps(stats),flush=True)
 Path("search-reranker-report.json").write_text(json.dumps({"stats":stats,"rows":report},ensure_ascii=False,indent=2))
 # Predeclared ranking gate, not a product-verification threshold.
 if top1!=len(report) or correct/total<.95 or batch_seconds>5:
  raise SystemExit("Search relevance ranking did not qualify")
 print("Ranking qualification passed; not an identity acceptance test.")
if __name__=="__main__":main()
