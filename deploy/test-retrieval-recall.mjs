import assert from "node:assert/strict";
import { findOffers, retrievalPriority } from "./ozon-service-core.mjs";
// Novel terms and arbitrary model identifiers: no product dictionary
// or manually added equivalence can make these assertions pass.
const q="Сменный картридж ABX Q76";
const rows=[
 {sku:"wrong",name:"Устройство ABX Q76 с картриджем",price:100},
 {sku:"alias",name:"Расходный блок ABX Q76",price:250},
 {sku:"literal",name:"Сменный картридж ABX Q76",price:500}
];
const visited=[],events=[];
const out=await findOffers({query:q,comparisonKind:"selection"},{
 getLocation:async()=>({city:"Санкт-Петербург"}),
 search:async({query})=>{assert.equal(query,q);return {items:rows}},
 details:async({product})=>{
  visited.push(product);const x=rows.find(x=>x.sku===product);
  return {...x,available:true,url:"https://www.ozon.ru/product/"+x.sku,
   delivery:{options:[{dateText:"Завтра",priceBadge:"Входит в заказ"}]}}
 }
},e=>events.push(e));
assert.equal(new Set(visited).size,3);
assert.equal(visited.length,3);
assert.deepEqual(out.offers.map(x=>x.sku),["literal"]);
assert.deepEqual(new Set(out.observations.map(x=>x.sku)),new Set(["wrong","alias"]));
assert.equal(out.audit.coverageComplete,false);
assert(events.some(e=>e.event==="observation"&&e.offer.sku==="alias"));
assert(retrievalPriority(q,rows[2].name)>retrievalPriority(q,rows[1].name));
console.log("Storefront recall preserved without claiming semantic equivalence");
