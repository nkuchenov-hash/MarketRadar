// Store-agnostic price/delivery mechanics; Ozon browser functions are injected.
const months = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split(" ");
const canon = s => String(s??"").normalize("NFKC").toLowerCase().replace(/ё/g,"е")
  .replace(/\bmini\b/g,"мини").replace(/\bpro\b/g,"про").replace(/\bmax\b/g,"макс")
  .replace(/[^\p{L}\p{N}]+/gu," ").trim();
const filler=new Set("купить найти ищу нужен нужна нужно нужны хочу пожалуйста цена цену стоимость сколько стоит товар недорого дешево самый самая самое дешевый дешевая дешевое с со в на и из для with and for of the buy find price".split(" "));
const aliases=new Map(Object.entries({"mini":"мини","pro":"про","max":"макс","алисой":"алиса","алисы":"алиса","алису":"алиса","алисе":"алиса","электрочайник":"чайник","электрочайники":"чайник","чайники":"чайник","чайника":"чайник","чайником":"чайник","kettle":"чайник","лампа":"лампочка","лампочку":"лампочка","лампочки":"лампочка","yandex":"яндекс","яндекса":"яндекс","станцию":"станция","станции":"станция","айфон":"iphone","самсунг":"samsung","филипс":"philips","сяоми":"xiaomi","наушников":"наушники","наушника":"наушники","щетку":"щетка"}));
const words=s=>canon(s).replace(/(?:^| )wi fi(?= |$)/gu," wifi").replace(/(?:^| )вай фай(?= |$)/gu," wifi")
  .replace(/(\d+)\s*(?:тб|tb)(?= |$)/gu,"$1tb").replace(/(\d+)\s*(?:гб|gb)(?= |$)/gu,"$1gb")
  .replace(/(\d+)\s*(?:люменов|люмен|лм|lm)(?= |$)/gu,"$1 лм")
  .replace(/(\d+)\s*(?:ватт|вт|w)(?= |$)/gu,"$1 вт")
  .replace(/(\d)(?=(?!tb(?: |$)|gb(?: |$))[\p{L}])/gu,"$1 ")
  .replace(/([\p{L}])(?=\d)/gu,"$1 ").trim().split(/\s+/u).filter(Boolean).map(w=>aliases.get(w)??w);
const editions = new Set(["про","макс","лайт","lite","ультра","ultra","plus","плюс","evo"]);
const accessories = /^(?:чехол|кронштейн|держатель|подставка|крепление|кабель|адаптер|блок питания|защитное стекло|климатический модуль|аккумулятор|пульт|сумка|насадка|насадки|запчасть|муляж|макет|реплика|упаковка)(?:\s|$)/u;
const features=new Set("wifi bluetooth алиса умная умный умное электрическая электрический беспроводной rgb matter zigbee".split(" "));
export function matches(query,title,context="",discovery=false) {
  const q=words(query).filter(w=>!filler.has(w)), t=words(title), ts=new Set(t), qs=new Set(q);
  if (!q.length || !t.length) return false;
  const heading=canon(title), requested=canon(query);
  if (accessories.test(heading) && !accessories.test(requested)) return false;
  if (t.some(w=>editions.has(w)&&!qs.has(w))) return false;
  const missing=q.filter(w=>!ts.has(w));
  // A missing feature is not a different model. Only discovery may
  // admit it without evidence; explicit identity/quantity remains strict.
  if(missing.some(w=>!features.has(w)))return false;
  const text=canon(context);
  const featureEvidence={
    wifi: /(?:^| )(?:wi fi|wifi|вай фай)(?: |$)/u,
    "алиса": /(?:работает с|совместим[а-я]* с|поддерживает|управление через|голосовой помощник) (?:яндекс )?алис[а-я]*/u,
    bluetooth: /(?:^| )bluetooth(?: |$)/u,
    rgb: /(?:^| )rgb(?: |$)/u,
    matter: /(?:^| )matter(?: |$)/u,
    zigbee: /(?:^| )zigbee(?: |$)/u,
  };
  if(missing.length&&(!q.some(w=>!features.has(w)&&!/^\d+$/u.test(w))||
    (!discovery&&missing.some(w=>!featureEvidence[w]?.test(text)))))return false;
  for(const w of ["wifi","алиса","bluetooth","zigbee","matter"]){
    if(!qs.has(w))continue;
    const pattern=w==="wifi"?"(?:wi fi|wifi|вай фай)":w==="алиса"?"(?:яндекс )?алис[а-я]*":w;
    if(new RegExp("(?:^| )(?:без|нет|не поддерживает|не работает с|не совместим с) "+pattern+"(?: |$)","u").test(heading+" "+text))return false;
  }
  const relation=/(?:^| )(?:для|for|compatible with|совместимый с|совместим с)(?: |$)/u.exec(heading);
  if(relation){
    const identity=q.filter(w=>!features.has(w)&&!/^\d+$/u.test(w));
    const before=new Set(words(heading.slice(0,relation.index)));
    if(identity.length&&!identity.some(w=>before.has(w)))return false;
  }
  return true;
}
// Use only actual product fields, not search metadata or unrelated cards.
function detailContext(d){
  const values=[];
  for(const key of ["description","characteristics","attributes","specifications","features"]){
    const value=d?.[key];
    if(typeof value==="string")values.push(value);
    else if(value&&typeof value==="object")values.push(JSON.stringify(value));
  }
  return values.join(" ").slice(0,6000);
}
export function shippingCost(value) {
  const s=String(value??"").replace(/\s/g," ").trim();
  if (/входит в заказ|бесплатно/i.test(s)) return 0;
  const m=s.match(/^\+?\s*(\d[\d ]*)\s*₽$/u);
  return m?Number(m[1].replace(/ /g,"")):null;
}
export function deliveryDays(value, today) {
  const s=canon(value);
  // A range is not a guaranteed arrival date. "From" is an earliest date.
  if (/[–—-]/u.test(String(value??"")) || /(?:^|\s)до(?:\s|$)/u.test(s) || /^с\s/u.test(s)) return null;
  if (s.startsWith("послезавтра")) return 2;
  if (s.startsWith("завтра")) return 1;
  if (s.startsWith("сегодня")) return 0;
  const m=s.match(/^(\d{1,2})\s+([а-я]+)$/u);
  if (!m||!months.includes(m[2])) return null;
  const [y,mo,d]=today.split("-").map(Number);
  const start=Date.UTC(y,mo-1,d);
  const month=months.indexOf(m[2]), day=Number(m[1]);
  let end=Date.UTC(y,month,day);
  if(end<start&&mo===12&&month===0)end=Date.UTC(y+1,month,day);
  if(new Date(end).getUTCDate()!==day||end<start)return null;
  return (end-start)/86400000;
}
const price = v => Number.isFinite(v)&&v>0;
const dateMoscow = () => new Intl.DateTimeFormat("sv-SE",{timeZone:"Europe/Moscow",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
export async function findOffers({query,alternateQuery,city,maxDays=3,lateRatio=0.2,pages=5,comparisonKind="model"},api,emit=()=>{}) {
  const start=Date.now(), found=new Map(), issues=[];
  const selection=comparisonKind==="selection";
  const today=dateMoscow();
  let scanned=0,checked=0,skipped=0;
  const rejected={listing_identity:0,detail_identity:0,detail_unavailable:0};
  const started=Date.now();
  const budget=45000;
  // The storefront's own semantic ranking is useful. Keep the requested
  // features in its query; only the internal discovery gate is relaxed.
  const retrievalQuery=query;
  emit({event:"progress",phase:"location_read"});
  let location=await api.getLocation();
  if(city && canon(location?.city)!==canon(city)) {
    emit({event:"progress",phase:"location_set"});
    await api.setCity(city);
    emit({event:"progress",phase:"location_confirm"});
    location=await api.getLocation();
    // The browser can return its old location while the store applies a change.
    if(canon(location?.city)!==canon(city)) location=await api.getLocation();
    if(canon(location?.city)!==canon(city)) throw new Error('Requested delivery city not confirmed');
  }
  async function scan(label,opts) {
    try {
      emit({event:"progress",phase:"listing",label});
      const r=await api.search({query:retrievalQuery,sort:"price",pages,limit:180,compact:false,dedupeVariants:false,dedupeConfigs:false,...opts});
      const rows=r.items??[];scanned+=rows.length;
      const hit=rows.filter(x=>x.sku&&price(x.price)&&matches(query,x.name,"",selection));
      rejected.listing_identity+=rows.filter(x=>x.sku&&price(x.price)).length-hit.length;
      for(const x of hit) {
        const old=found.get(x.sku);if(!old||x.price<old.price)found.set(x.sku,x);
      }
      emit({event:"scan",label,scanned:rows.length,matches:hit.length});
      return hit;
    }catch(e){issues.push(label+": "+String(e.message).slice(0,180));return [];}
  }
  const offers=[];let best=null;
  const inspected=new Set();
  // Listing price is not guaranteed to equal detail price. The price frontier
  // is a bounded heuristic only; never report exhaustive coverage.
  async function inspect(x) {
    if(inspected.has(x.sku))return;
    if(Date.now()-started>=budget){skipped++;return;}
    if(!selection&&best!==null&&x.price>best*1.05){skipped++;return;}
    inspected.add(x.sku);
    checked++;
    emit({event:"progress",phase:"detail",checked});
    try {
      const d=await api.details({product:x.sku,compact:false});
      if(!d.available||!price(d.price)){rejected.detail_unavailable++;return;}
      const context=detailContext(d);
      if(!matches(query,d.name,context)){rejected.detail_identity++;return;}
      const options=d.delivery?.options?.length?d.delivery.options:[d.delivery?.best].filter(Boolean);
      const deliveries=options.map(o=>({label:o.title,date:o.dateText,kind:o.kind,days:deliveryDays(o.dateText,today),fee:shippingCost(o.priceBadge),badge:o.priceBadge})).filter(o=>o.date);
      deliveries.sort((a,b)=>(a.days===null)-(b.days===null)||((a.days??999)<=maxDays?0:1)-((b.days??999)<=maxDays?0:1)||(a.fee??Infinity)-(b.fee??Infinity)||(a.days??999)-(b.days??999));
      const selected=deliveries[0]??null;
      const total=selected?.fee!=null?d.price+selected.fee:null;
      if(total!==null&&selected.days!==null&&selected.days<=maxDays)best=best===null?total:Math.min(best,total);
      const offer={sku:String(d.sku),name:d.name,url:d.url,price:d.price,regular:d.priceRegular??null,listingPrice:x.price,
        brand:typeof d.brand==="string"?d.brand:typeof x.brand==="string"?x.brand:"",model:typeof d.model==="string"?d.model:typeof x.model==="string"?x.model:"",
        identityContext:context.slice(0,1800),image:d.images?.[0]??"",city:d.location?.city??location?.city??null,delivery:selected,deliveries,total};
      offers.push(offer);emit({event:"offer",offer});
    }catch(e){issues.push(String(x.sku)+": "+String(e.message).slice(0,180));}
  }

  const seed=await scan("reference",{sort:"popular",pages:1,limit:36});
  // Publish a verified candidate before requesting the full price-sorted
  // listing. This does not end discovery or reduce the later coverage.
  const early=seed.slice().sort((a,b)=>Number(matches(query,b.name))-Number(matches(query,a.name))||a.price-b.price)[0];
  if(early)await inspect(early);
  const p=seed.map(x=>x.price).sort((a,b)=>a-b), n=p.length;
  const lower=n>=3?Math.floor((p[Math.floor((n-1)/2)]+p[Math.floor(n/2)])/4):0;
  await scan("main",!selection&&lower?{priceMin:lower}:{});
  if(alternateQuery)await scan("alternate",{query:alternateQuery});
  if(lower&&!selection)await scan("low-price-audit",{priceMax:lower});
  let candidates=[...found.values()].sort((a,b)=>Number(matches(query,b.name))-Number(matches(query,a.name))||a.price-b.price);
  if(selection){
    // Round-robin observed brands; unknown brand records keep individual identity.
    const buckets=new Map();
    for(const x of candidates){const key=typeof x.brand==="string"&&x.brand.trim()?canon(x.brand):"unknown:"+canon(x.name);if(!buckets.has(key))buckets.set(key,[]);buckets.get(key).push(x);}
    candidates=[];while(buckets.size){for(const [k,rows] of buckets){candidates.push(rows.shift());if(!rows.length)buckets.delete(k);}}
  }
  for(const x of candidates) await inspect(x);
  for(const o of offers) {
    const days=o.delivery?.days;
    o.eligibility=days==null||o.total==null?"unknown":days<=maxDays?"timely":best!==null&&o.total<=best*(1-lateRatio)?"late-discount":best===null?"no-timely-reference":"late";
  }
  return {offers:offers.sort((a,b)=>(a.total??a.price)-(b.total??b.price)),location,
    audit:{source:"ozon_mcp",seconds:(Date.now()-start)/1000,scanned,candidates:candidates.length,checked,skipped,lower,issues,comparisonKind,coverageComplete:false,retrievalQuery,rejected,budgetReached:Date.now()-started>=budget}};
}
