const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('web/index.html','utf8');
const elements=new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>[m[1],{value:'',checked:false,hidden:false,style:{},classList:{toggle(){}},addEventListener(){},showModal(){this.open=true},close(){this.open=false},reportValidity(){return true},querySelectorAll(){return []}}]));
const memory=new Map();
const storage={getItem:k=>memory.get(k)??null,setItem:(k,v)=>memory.set(k,v),removeItem:k=>memory.delete(k)};
const context={document:{getElementById:id=>{assert(elements.has(id),'Missing HTML element: '+id);return elements.get(id)},documentElement:{dataset:{}}},localStorage:storage,sessionStorage:storage,matchMedia:()=>({matches:false,addEventListener(){}}),Intl,Date,URL,URLSearchParams,console,setTimeout,clearTimeout,alert:()=>{}};
context.globalThis=context;
const js=fs.readFileSync('web/app.js','utf8').replace(/\}\)\(\);\s*$/, 'globalThis.testApi={observedRows,observedMarkup,offersOf,initialComparisonReady,initialComparisonSettled,marketplaceSummary,improvedOffer,chooseOffers,displayKey,days,marketStage,emptyMarket,progressInfo,shopsWithoutOffers,brandGroups,offerIdentity,modelComparisonGroup,tabJobId,rememberTabJob,selectionSections,selectionEligible,selectionRow:(g,late=false,faster=false)=>{activeShops=defaults.shops.slice();return selectionRow(g,late,faster)},fasterSelectionSection:models=>{activeShops=defaults.shops.slice();return fasterSelectionSection(models)}};})();');
vm.createContext(context);vm.runInContext(js,context);
const {chooseOffers}=context.testApi;
const row=(market_id,price,delivery_days,title,verified_detail=true)=>({market_id,price,delivery_days,title,verified_detail,condition:''});
const list=[row('ozon',11630,1,'Mini 3 Pro'),row('wb',11542,3,'Mini 3 Pro'),row('ym',12998,3,'Mini 3 Pro'),row('wb',11542,3,'Mini 3 Pro 123456789'),row('wb',11600,2,'Mini 3 Pro Blue'),row('wb',11650,3,'Mini 3 Pro Green'),row('wb',11700,3,'Mini 3 Pro Gray'),row('ym',13000,3,'Mini 3 Pro Blue'),row('ozon',9000,8,'Mini 3 Pro Red'),row('wb',8000,null,'Mini 3 Pro Black')];
const policy={maxDays:3,allowLate:false,discount:20};
let compact=chooseOffers(list,policy,false);assert.equal(compact.visible.length,3);assert.equal(compact.best.price,11542);assert.equal(compact.outside.price,9000);
let expanded=chooseOffers(list,policy,true);assert.equal(expanded.visible.length,5);assert(!expanded.visible.some(x=>x.price===13000));
assert.equal(chooseOffers(list,{...policy,allowLate:true},false).best.price,9000);
assert.equal(chooseOffers(list,{...policy,maxDays:1},false).best.price,11630);
assert.equal(chooseOffers(list,{...policy,allowLate:true,discount:25},false).best.price,11542);
assert.equal(chooseOffers([row('wb',8000,8,'Mini 3 Pro',false),row('ozon',11630,1,'Mini 3 Pro')],{...policy,allowLate:true},false).best.price,11630);
assert(!html.includes('id="email"'));assert(!html.includes('id="accessKey"'));assert(!html.includes('id="accountButton"'));assert(!js.includes('showAuth'));assert(js.includes("X-MarketRadar-Guest"));
console.log('Android parity: compact results, duplicate removal, 5% expansion, delivery exceptions, guest access passed');

assert.equal(context.testApi.emptyMarket({state:'blocked'},false),'Магазин ограничил доступ');
assert.equal(context.testApi.emptyMarket({state:'partial'},false),'Не найдено в проверенной части выдачи');
assert.equal(context.testApi.marketStage({state:'checking',checked:3,detail_total:8},true),'Проверяем 3 из 8');
assert.equal(context.testApi.progressInfo({wb:{state:'partial'},ym:{state:'checking'}},['wb','ym']).done,1);
assert(html.includes('id="searchProgress"'));

assert(!html.includes('id="acceptSuggestion"'));assert(html.includes('id="interpretedQuery"'));

assert(html.includes('id="searchMode"'));assert(html.includes('value="deep"'));assert(js.includes("search_mode:p.searchMode"));

assert.equal(context.testApi.shopsWithoutOffers(['ozon','wb','ym'],[row('ozon',1116,3,'Lamp',true),row('wb',1069,3,'Lamp',false),row('ym',1170,3,'Lamp',false)],policy).length,0);
assert.equal(JSON.stringify(context.testApi.shopsWithoutOffers(['ozon','wb','ym'],[row('ozon',1116,3,'Lamp'),row('wb',1069,5,'Lamp',false)],policy)),JSON.stringify(['wb','ym']));
assert(!js.includes('Не удалось полностью проверить:'));
console.log('Result status and retry eligibility tests passed');

const lateListing=[row('wb',670,14,'Lamp',false),row('wb',1069,3,'Lamp',false),row('ozon',1116,3,'Lamp',true)];
assert.equal(chooseOffers(lateListing,policy,false).outside.price,670);
assert.equal(chooseOffers(lateListing,policy,false).best.price,1069);
assert.equal(chooseOffers([row('wb',1200,5,'Lamp'),row('ozon',1116,3,'Lamp')],policy,false).outside,null);
console.log('Cheaper later delivery comparison tests passed');


const selectionOffers=[
 {...row('ozon',2200,1,'Redmond kettle'),brand:'Redmond',model:'A'},
 {...row('wb',2500,2,'Redmond kettle B'),brand:'Redmond',model:'B'},
 {...row('ym',7000,2,'Polaris kettle'),brand:'Polaris',model:'P'},
 {...row('ym',1000,9,'Redmond kettle A'),brand:'Redmond',model:'A'},
 {...row('wb',2000,2,'Чайник работает с Алисой Яндекс'),url:'https://example.test/1'}
];
const groups=context.testApi.brandGroups(selectionOffers,policy);
const red=groups.find(g=>g.brand==='Redmond'),pol=groups.find(g=>g.brand==='Polaris');
assert.equal(red.stores.find(s=>s.id==='ozon').best.price,2200);
assert.equal(red.stores.find(s=>s.id==='wb').best.price,2500);
assert.equal(red.later.price,1000);
assert.equal(pol.best.price,7000);
assert(groups.some(g=>g.unknown));
console.log('Brand grouping and independent delivery window passed');


// Opening the base site must not adopt a search from another tab's shared history.
context.location={href:'https://example.test/',hash:''};
context.history={replaceState(_s,_t,href){context.location.href=href;context.location.hash=new URL(href).hash}};
assert.equal(context.testApi.tabJobId(),null);
context.testApi.rememberTabJob('first-job');
assert.equal(context.testApi.tabJobId(),'first-job');
context.location={href:'https://example.test/',hash:''};
assert.equal(context.testApi.tabJobId(),null);
context.testApi.rememberTabJob('second-job');
assert.equal(context.testApi.tabJobId(),'second-job');
console.log('Independent tab search pointers passed');

const kettles=[
 {...row('wb',4888,2,'Умный электрический чайник с Алисой Wi-Fi WIRLSS',false),url:'https://www.wildberries.ru/catalog/12345678/detail.aspx'},
 {...row('wb',5377,2,'Умный электрический чайник с Алисой Wi-Fi WIRLSS',false),url:'https://www.wildberries.ru/catalog/12345679/detail.aspx'},
 {...row('wb',2803,7,'Электрический умный чайник с алисой wifi 1.7 л Tinton Life',false),url:'https://www.wildberries.ru/catalog/12345680/detail.aspx'},
 {...row('ym',13000,8,'POLARIS Чайник электрический WiFi с Алисой',false),url:'https://market.yandex.ru/card/example/123456'}
];
const organized=context.testApi.selectionSections(context.testApi.brandGroups(kettles,policy),policy);
assert.equal(organized.timely.length,1);
assert.equal(organized.timely[0].brand,'WIRLSS');
assert.equal(organized.timely[0].best.price,4888);
assert.equal(organized.late.length,2);
assert.equal(organized.late[0].brand,'Tinton Life');
assert(!js.includes('Для этого бренда не найдено'));
assert(fs.readFileSync('web/style.css','utf8').includes('#marketStatuses.selection-grid'));
console.log('Compact comparison, recognized kettle brands and separate late alternatives passed');


const polaris=[
 {...row('ozon',4395,1,'POLARIS Чайник электрический стеклянный PWK 1725CGLD WIFI IQ Home',true),brand:'Бренд проверен',url:'https://www.ozon.ru/product/123456789/'},
 {...row('ym',4403,1,'Чайник Polaris PWK 1725 CGLD WI-FI IQ Home 1,7л',false),url:'https://market.yandex.ru/card/example/123456'},
 {...row('wb',6665,2,'Электрочайник с Алисой PWK 1716CGLD WIFI IQ Home POLARIS',false),url:'https://www.wildberries.ru/catalog/12345678/detail.aspx'}
];
const pg=context.testApi.brandGroups(polaris,policy);
assert.equal(pg.length,1);
assert.equal(pg[0].brand,'Polaris');
assert.equal(pg[0].modelGroups.length,2);
const same=pg[0].modelGroups.find(m=>m.code.key==='PWK1725CGLD');
assert.equal(same.stores.find(x=>x.id==='ozon').best.price,4395);
assert.equal(same.stores.find(x=>x.id==='ym').best.price,4403);
assert.equal(same.stores.find(x=>x.id==='wb').best,undefined);
assert.equal(pg[0].modelGroups.find(m=>m.code.key==='PWK1716CGLD').best.price,6665);
assert.equal(context.testApi.brandGroups(kettles,policy).find(g=>g.brand==='WIRLSS').modelGroups.length,1);
console.log('Polaris model identity and false brand badge regression passed');

const priceCase=[row('ym',4800,2,'Кettle'),row('wb',3160,14,'Кettle'),row('wb',3224,14,'Кettle'),row('wb',14003,4,'Кettle'),row('wb',14639,7,'Кettle'),row('wb',14764,7,'Кettle'),row('wb',17955,4,'Кettle'),row('wb',25015,7,'Кettle'),row('wb',5500,2,'Кettle'),row('ozon',4900,1,'Кettle')];
const selectionEligible=context.testApi.selectionEligible;
assert.equal(JSON.stringify(selectionEligible(priceCase,{...policy,allowLate:true}).map(o=>o.price)),JSON.stringify([4800,3160,3224,5500,4900]));
assert.equal(JSON.stringify(selectionEligible(priceCase,policy).map(o=>o.price)),JSON.stringify([4800,3160,3224,5500,4900]));
assert.equal(JSON.stringify(selectionEligible([...priceCase,row('ozon',3000,1,'Кettle')],{...policy,allowLate:true}).map(o=>o.price)),JSON.stringify([4800,5500,3000]));
console.log('Global selection frontier: expensive late listings rejected, exception and dynamic repricing passed');

const sameModelComparison=polaris.map((o,i)=>({...o,price:[3509,4403,4039][i],title:o.title.replace('1716CGLD','1725CGLD')}));
assert.equal(JSON.stringify(selectionEligible(sameModelComparison,policy).map(o=>o.price).sort((a,b)=>a-b)),JSON.stringify([3509,4039,4403]));

const lateKettle=[...sameModelComparison,row('wb',2504,4,'Tinton Life kettle'),row('wb',2803,7,'WIRLSS kettle'),row('wb',3224,14,'Other kettle'),row('wb',14003,4,'Expensive kettle')];
assert.equal(JSON.stringify(selectionEligible(lateKettle,policy).map(o=>o.price).sort((a,b)=>a-b)),JSON.stringify([2504,2803,3224,3509,4039,4403]));
assert.equal(JSON.stringify(selectionEligible(lateKettle,{...policy,allowLate:true}).map(o=>o.price).sort((a,b)=>a-b)),JSON.stringify([2504,2803,3509,4039,4403]));

const diverse=[...sameModelComparison,row('wb',14000,2,'Polaris PWK 1725CGLD'),row('wb',8200,1,'Polaris PWK 1841CGLD'),row('wb',6000,7,'Polaris PWK 1841CGLD')];
assert.equal(JSON.stringify(selectionEligible(diverse,{...policy,allowLate:true}).map(o=>o.price).sort((a,b)=>a-b)),JSON.stringify([3509,4039,4403,6000,8200]));

const bulbs=[{...row('ym',1014,3,'Умная лампочка Яндекс E27 RGB 1300 лм (YNDX-00553)'),brand:'Яндекс'},{...row('wb',950,2,'Лампочка Яндекс YNDX-00553 1300 лм'),brand:'Яндекс'},{...row('ym',774,3,'Лампочка Яндекс YNDX-00558 806 лм'),brand:'Яндекс'}];
const bulbGroup=context.testApi.brandGroups(bulbs,policy)[0];
assert.equal(bulbGroup.modelGroups.length,2);
assert.equal(bulbGroup.modelGroups.find(g=>g.code.key==='YNDX00553').stores.find(s=>s.id==='wb').best.price,950);

const screenBulb='Умная лампочка Яндекс, E27, RGB, 1300 Лм, Matter over Wi-Fi, (YNDX-00553)';
const screenOffers=[['ym',1014,3],['wb',1069,3],['ozon',1154,3],['ym',1170,3],['ozon',1223,0],['ozon',1445,3]].map(([shop,price,d],i)=>({...row(shop,price,d,i===1?screenBulb.replace('YNDX-','YNDX‑'):screenBulb),brand:'Яндекс',url:'https://example.test/'+i}));
const screenEligible=selectionEligible(screenOffers,policy);
assert.equal(JSON.stringify(screenEligible.map(o=>o.price).sort((a,b)=>a-b)),JSON.stringify([1014,1069,1154,1223]));
const screenModels=context.testApi.brandGroups(screenEligible,policy)[0].modelGroups;
assert.equal(screenModels.length,1);
assert.equal(screenModels[0].stores.find(s=>s.id==='ozon').fastest.price,1223);

const compactCard=context.testApi.selectionRow(screenModels[0]);
assert.equal((compactCard.match(/class="compare-row"/g)||[]).length,1);
assert(compactCard.includes('class="compare-content"'));
assert(compactCard.includes('class="compare-listing-title"'));
assert(compactCard.includes('class="compare-price-note"'));
assert(compactCard.includes('Цена подтверждена'));
assert(compactCard.includes('Wildberries'));
assert(compactCard.includes('Ozon'));
const compareCss=fs.readFileSync('web/style.css','utf8');
assert(compareCss.includes('width:156px;height:180px'));
assert(compareCss.includes('.compare-listing-title{grid-column:1/3}'));

const mixedBrands=[
 {...row('ym',1014,2,'Умная лампочка Яндекс E27 RGB 1300 Лм (YNDX-00553)'),brand:'Яндекс',url:'ym1'},
 {...row('wb',1069,3,'Умная лампочка YNDX-00553 E27 до 1300 лм, RGB, с Алисой Яндекс',false),brand:'Яндекс',url:'wb1'},
 {...row('ozon',1154,2,'Умная лампочка Яндекс E27 RGB 1300 Лм (YNDX-00553)'),brand:'Яндекс',url:'oz1'},
 {...row('wb',2575,1,'Умная лампочка YNDX-00553 E27 1300 Лм Яндекс'),brand:'Яндекс',url:'wb2'},
 {...row('ozon',1223,0,'Умная лампочка Яндекс YNDX-00553 E27, до 1300 лм, светодиодная, работает с Алисой, цветная'),brand:'',url:'oz2'}
];
const mixedEligible=selectionEligible(mixedBrands,policy);
assert.deepEqual(JSON.parse(JSON.stringify(mixedEligible.map(o=>o.price))),[1014,1069,1154,1223]);
const mixedGroups=context.testApi.brandGroups(mixedEligible,policy);
assert.equal(mixedGroups.length,1);
assert.equal(mixedGroups[0].modelGroups.length,1);
assert.equal(mixedGroups[0].modelGroups[0].stores.find(s=>s.id==='ozon').fastest.price,1223);
assert.equal(context.testApi.brandGroups(mixedBrands,policy)[0].modelGroups[0].stores.find(s=>s.id==='wb').fastest,undefined);

const separatedMain=context.testApi.selectionRow(mixedGroups[0].modelGroups[0]);
const separatedFaster=context.testApi.fasterSelectionSection(mixedGroups[0].modelGroups);
assert.equal((separatedMain.match(/class="compare-price-row"/g)||[]).length,3);
assert.equal((separatedFaster.match(/class="compare-price-row"/g)||[]).length,1);
assert(separatedFaster.includes('Быстрее, но дороже'));
assert(!separatedMain.includes('светодиодная, работает с Алисой, цветная'));
assert(separatedFaster.includes('светодиодная, работает с Алисой, цветная'));
assert(!separatedFaster.includes('Wildberries'));
assert.equal(context.testApi.fasterSelectionSection([]),'');

const ready=context.testApi.initialComparisonReady,improve=context.testApi.improvedOffer;
const phaseRows=[{...row('ym',1014,2,screenBulb),url:'ym1'},{...row('wb',1069,3,screenBulb),url:'wb1'},{...row('ozon',1154,2,screenBulb),url:'oz1'}];
assert(!ready(phaseRows.slice(0,2),{ozon:{state:'searching'}},['ym','wb','ozon'],policy));
assert(ready(phaseRows,{},['ym','wb','ozon'],policy));
assert(!ready(phaseRows.slice(0,2),{ozon:{state:'blocked'}},['ym','wb','ozon'],policy));
assert(context.testApi.initialComparisonSettled(phaseRows.slice(0,2),{ozon:{state:'blocked'}},['ym','wb','ozon'],policy));
assert(!ready(phaseRows.slice(0,2),{ozon:{state:'partial'}},['ym','wb','ozon'],policy));
assert.equal(context.testApi.marketplaceSummary(phaseRows.slice(0,2),{ozon:{state:'blocked'}},['ym','wb','ozon'],policy,true)[2].label,'Доступ ограничен');
assert(!ready([],{},['ym','wb','ozon'],policy));
assert.equal(improve(phaseRows,phaseRows,policy),null);
assert.equal(improve(phaseRows,[...phaseRows,row('wb',975,2,screenBulb)],policy).saving,39);
assert.equal(improve(phaseRows,[...phaseRows,row('wb',1000,7,screenBulb)],policy),null);
assert.equal(improve(phaseRows,[...phaseRows,row('wb',1050,3,screenBulb)],policy).saving,19);
assert(html.includes('id="backgroundCheck"'));assert(html.includes('id="searchImprovement"'));
console.log('Initial comparison readiness and improved offer detection passed');

const generic=[
 {...row('ozon',900,1,'Набор значков 4 шт'),url:'o1'},
 {...row('wb',800,2,'Набор значков 4 шт'),url:'w1'},
 {...row('ym',850,2,'Набор значков 4 шт'),url:'y1'},
 {...row('wb',1250,2,'Набор значков 4 шт'),url:'w2'},
 {...row('ozon',950,0,'Набор значков 4 шт'),url:'o2'},
 {...row('wb',1400,2,'Набор значков 8 шт'),url:'w3'}
];
const genericGroups=context.testApi.brandGroups(selectionEligible(generic,policy),policy).flatMap(g=>g.modelGroups);
assert.equal(genericGroups.length,2);
const mainGeneric=genericGroups.find(g=>g.best.price===800);
assert.equal((context.testApi.selectionRow(mainGeneric).match(/class="compare-price-row"/g)||[]).length,3);
assert(!context.testApi.selectionRow(mainGeneric).includes('1 250'));
assert.equal(mainGeneric.stores.find(s=>s.id==='wb').best.price,800);
assert.equal(mainGeneric.stores.find(s=>s.id==='ozon').fastest.price,950);
assert(genericGroups.some(g=>g.best.price===1400));
const exactGroup=context.testApi.modelComparisonGroup(generic.slice(0,5),policy);
assert.equal((context.testApi.selectionRow(exactGroup).match(/class="compare-price-row"/g)||[]).length,3);
assert.equal(exactGroup.stores.find(s=>s.id==='wb').best.price,800);
console.log('Generic products without SKU and exact-model comparison card regression passed');

const checked={market_id:'ozon',url:'https://www.ozon.ru/product/123456789/',price:900,delivery_days:2,title:'Confirmed',verified_detail:true};
const unchecked={market_id:'ozon',url:'https://www.ozon.ru/product/123456790/',price:100,delivery_days:1,title:'<untrusted item>',identity_status:'unresolved',price_in_detail:true};
const observedJob={offers:[checked],observed_candidates:[unchecked,{...checked,identity_status:'unresolved'},{...unchecked,url:'https://example.com/product/1/'},{...unchecked,price_in_detail:false}]};
assert.equal(context.testApi.observedRows(observedJob,policy).length,1);
assert.equal(context.testApi.chooseOffers(context.testApi.offersOf(observedJob),policy,false).best.price,900);
const htmlObserved=context.testApi.observedMarkup(observedJob,policy);
assert(htmlObserved.includes('Соответствие не подтверждено'));
assert(htmlObserved.includes('&lt;untrusted item&gt;'));
assert(!htmlObserved.includes('example.com'));
assert(htmlObserved.includes(unchecked.url));
console.log('Observed catalog cards remain separate from verified price comparison');
