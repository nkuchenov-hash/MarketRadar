import assert from "node:assert/strict";
import { findOffers } from "./ozon-service-core.mjs";
const query="Система Novex A-417";
const row=(sku,price,name=query)=>({sku,price,name});
const a=row("a",9000),b=row("b",8000),c=row("c",7000),unknown=row("d",100,"Иное изделие");
let visited=[],events=[],clock=0,searches=0;
const original=Date.now;
Date.now=()=>clock;
const api={
 getLocation:async()=>({city:"Санкт-Петербург"}),
 search:async({sort})=>{searches++;clock+=25000;return {items:sort==="popular"?[a,b]:[c,b,a,unknown]}},
 details:async({product})=>{
  visited.push(product);clock+=30000;
  return {...[a,b,c,unknown].find(x=>x.sku===product),available:true,url:"https://www.ozon.ru/product/"+product,
          delivery:{options:[{dateText:"Завтра",priceBadge:"Входит в заказ"}]}};
 }
};
try{
 const result=await findOffers({query},api,e=>events.push(e));
 assert.equal(result.audit.checked,4);
 assert.equal(result.audit.skipped,0);
 assert(result.audit.seconds>45);
 assert.equal(result.audit.cancelled,false);
 assert.deepEqual(visited,["a","c","b","d"]);
 assert.equal(result.offers.find(x=>x.sku==="a").storefrontRank,0);
 assert.equal(result.offers.find(x=>x.sku==="b").storefrontRank,1);
 assert.equal(result.offers.find(x=>x.sku==="c").storefrontRank,null);
 assert.equal(result.observations[0].sku,"d");
 assert.equal(events.find(x=>x.event==="offer").offer.sku,"a");
 assert.equal(result.offers[0].sku,"c");
 visited=[];searches=0;let active=true;
 const stopped=await findOffers({query},api,e=>{if(e.event==="offer")active=false;},()=>active);
 assert.equal(stopped.audit.cancelled,true);
 assert.equal(searches,1);
 assert.deepEqual(visited,["a"]);
 assert.equal(stopped.offers.length,1);
}finally{Date.now=original;}
console.log("No aggregate deadline, independent native ranks, cancellation and early results verified");
