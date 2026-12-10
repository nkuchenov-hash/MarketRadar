import assert from "node:assert/strict";
import { matches, shippingCost, deliveryDays, findOffers } from "./ozon-service-core.mjs";
const q="Яндекс Станция Мини 3 Про";
assert(matches(q,"Умная колонка Яндекс Станция Мини 3 Про, синяя"));
assert(!matches(q,"Яндекс Станция Мини 3, 12 Вт"));
assert(!matches(q,"Чехол для Яндекс Станция Мини 3 Про"));
assert.equal(shippingCost("Входит в заказ"),0);
assert.equal(shippingCost("+390 ₽"),390);
assert.equal(shippingCost("Уточняется"),null);
assert.equal(deliveryDays("Сегодня, 25 ноября","2026-11-25"),0);
assert.equal(deliveryDays("28 ноября","2026-11-25"),3);
assert.equal(deliveryDays("1 декабря","2026-11-25"),6);
assert.equal(deliveryDays("С 26 ноября","2026-11-25"),null);
assert.equal(deliveryDays("2 января","2026-12-30"),3);
const listing=(sku,price,name=q)=>({sku,price,name});
const locations=["Москва","Москва","Санкт-Петербург"];
const locationEvents=[];
const resolveLocation={
  getLocation:async()=>({city:locations.shift()}),
  setCity:async city=>{assert.equal(city,"Санкт-Петербург")},
  search:async()=>{assert.equal(locations.length,0);return {items:[]}}
};
await findOffers({query:q,city:"Санкт-Петербург"},resolveLocation,event=>locationEvents.push(event));
assert.deepEqual(locationEvents.slice(0,3).map(event=>event.phase),["location_read","location_set","location_confirm"]);
await assert.rejects(findOffers({query:q,city:"Санкт-Петербург"},{
  ...resolveLocation,
  getLocation:async()=>({city:"Москва"}),
  search:async()=>assert.fail("The worker must confirm the requested city before searching")
}),{message:"Requested delivery city not confirmed"});
const call=[];
const api={
  getLocation:async()=>({city:"Санкт-Петербург"}),
  setCity:async()=>{throw Error("unnecessary city reset")},
  search:async opts=>{
    call.push(opts);
    if(opts.sort==="popular")return {items:[listing("a",13000),listing("b",14000),listing("c",15000)]};
    if(opts.priceMax)return {items:[listing("low",6000)]};
    return {items:[listing("a",13000),listing("b",14000),listing("c",15000),listing("d",11500),listing("e",11800),listing("f",12000,"Яндекс Станция Мини 3")]};
  },
  details:async ({product:sku})=>({
    sku,name:q,price:{low:6000,d:11500,e:11800,a:13000,b:14000,c:15000}[sku],available:true,
    url:"https://www.ozon.ru/product/"+sku+"/",location:{city:"Санкт-Петербург"},
    delivery:{options:[{title:"ПВЗ",dateText:sku==="low"?"через неделю":"Сегодня",priceBadge:"Входит в заказ"}]},
  })
};
const result=await findOffers({query:q,city:"Санкт-Петербург"},api);
assert.equal(result.audit.lower,7000);
assert.equal(call[2].priceMax,7000);
assert.equal(result.offers.find(x=>x.sku==="d").eligibility,"timely");
assert.equal(result.offers.find(x=>x.sku==="low").eligibility,"unknown");
assert.equal(result.audit.coverageComplete,false);
assert(result.audit.skipped>0);
console.log("Ozon core tests passed");


// A confirmed price for an unrelated item must never set the internal frontier.
const kettle="Чайник с Wifi Алиса";
const kettleName="Умный электрочайник с Wi-Fi, работает с Алисой";
const relay="Умное беспроводное WiFi реле для выключателей с Яндекс Алиса 10А с голосовым управлением";
assert(matches(kettle,kettleName));
assert(!matches(kettle,relay));
assert(!matches(kettle,"WiFi реле для чайника с Алисой"));
assert(!matches(kettle,"Обычный электрочайник"));
assert(matches("Яндекс лампочка 1300","Умная лампа Яндекс E27 1300лм RGB"));
assert(matches("Samsung SSD 990 Pro 2TB","SSD Samsung 990PRO 2 ТБ"));
assert(!matches("Samsung SSD 990 Pro 2TB","SSD Samsung 990PRO 1 ТБ"));
const inspected=[];
const fake={
  getLocation:async()=>({city:"Санкт-Петербург"}),
  search:async()=>({items:[listing("relay",370,relay),listing("kettle",3000,kettleName)]}),
  details:async({product})=>{
    inspected.push(product);
    return {sku:product,name:product==="relay"?relay:kettleName,price:product==="relay"?370:3000,
      available:true,url:"https://www.ozon.ru/product/"+product+"/",
      delivery:{options:[{title:"ПВЗ",dateText:"Завтра",priceBadge:"Входит в заказ"}]}};
  }
};
const actual=await findOffers({query:kettle,city:"Санкт-Петербург"},fake);
assert.deepEqual(inspected,["kettle"]);
assert.equal(actual.offers[0].price,3000);
assert.equal(actual.offers[0].eligibility,"timely");
console.log("Descriptive query and false-reference regression passed");


const diverse={
  getLocation:async()=>({city:"Санкт-Петербург"}),
  search:async()=>({items:[{...listing("r",2200,kettleName+" Redmond"),brand:"Redmond"},{...listing("p",7000,kettleName+" Polaris"),brand:"Polaris"}]}),
  details:async({product})=>({sku:product,name:kettleName+(product==="r"?" Redmond":" Polaris"),price:product==="r"?2200:7000,
      available:true,url:"https://www.ozon.ru/product/"+product+"/",
      delivery:{options:[{title:"ПВЗ",dateText:"Завтра",priceBadge:"Входит в заказ"}]}})
};
const selection=await findOffers({query:kettle,city:"Санкт-Петербург",comparisonKind:"selection"},diverse);
assert.deepEqual(selection.offers.map(o=>o.price),[2200,7000]);
assert.deepEqual(selection.offers.map(o=>o.brand),["Redmond","Polaris"]);
console.log("Category selection preserves brands across price bands");

const earlyEvents=[];
const earlyApi={
 getLocation:async()=>({city:"Санкт-Петербург"}),
 search:async opts=>{
  if(opts.sort==="popular")return {items:[listing("early",14000)]};
  assert(earlyEvents.some(x=>x.event==="offer"&&x.offer.sku==="early"),"first verified offer must precede the full scan");
  return {items:[listing("early",14000),listing("cheap",11000)]};
 },
 details:async({product})=>({sku:product,name:q,price:product==="early"?14000:11000,available:true,
 url:"https://www.ozon.ru/product/"+product+"/",
 delivery:{options:[{title:"ПВЗ",dateText:"Завтра",priceBadge:"Входит в заказ"}]}})
};
const earlyResult=await findOffers({query:q,city:"Санкт-Петербург"},earlyApi,e=>earlyEvents.push(e));
assert.equal(earlyResult.audit.checked,2);
assert.equal(earlyResult.offers[0].price,11000);
assert.equal(earlyEvents.filter(x=>x.event==="offer"&&x.offer.sku==="early").length,1);
console.log("Initial offer precedes full search and each SKU is inspected once");


// A feature may be absent from the title, but must be confirmed on the
// actual product page. Accessories and incompatible products remain excluded.
const hiddenFeature="Чайник электрический Polaris Wi-Fi";
assert(!matches(kettle,hiddenFeature));
assert(matches(kettle,hiddenFeature,"работает с Алисой"));
assert(!matches(kettle,hiddenFeature,"не работает с Алисой"));
assert(!matches(kettle,"WiFi реле для чайника","работает с Алисой",true));
const verifiedContext=await findOffers({query:kettle,comparisonKind:"selection"},{
 getLocation:async()=>({city:"Санкт-Петербург"}),
 search:async()=>({items:[listing("good",3000,hiddenFeature),listing("bad",2500,"Чайник электрический Wi-Fi"),listing("relay",300,relay)]}),
 details:async({product})=>({sku:product,name:product==="good"?hiddenFeature:"Чайник электрический Wi-Fi",price:product==="good"?3000:2500,available:true,
 description:product==="good"?"работает с Алисой":"не работает с Алисой",url:"https://www.ozon.ru/product/"+product+"/",
 delivery:{options:[{dateText:"Завтра",priceBadge:"Входит в заказ"}]}})
});
assert.deepEqual(verifiedContext.offers.map(x=>x.sku),["good"]);
assert.equal(verifiedContext.audit.rejected.detail_identity,1);
assert.equal(verifiedContext.offers[0].identityContext,"работает с Алисой");
console.log("Missing title feature recovered only from actual positive product evidence");
