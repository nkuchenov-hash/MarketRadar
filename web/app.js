(()=>{
'use strict';
const $=id=>document.getElementById(id);
const markets=[['ozon','Ozon'],['wb','Wildberries'],['ym','Яндекс Маркет']];
const rub=n=>new Intl.NumberFormat('ru-RU').format(n)+' ₽';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const stored=(key,fallback)=>{try{return localStorage.getItem(key)??fallback}catch{return fallback}};
const store=(key,v)=>{try{localStorage.setItem(key,v)}catch{}};
let jobId=null,job=null,timer=null,starting=false,generation=0,activeQuery='',expanded=false,activeShops=[],retainedOffers=[],retainedMarkets={},running=false;
const defaults={maxDays:3,allowLate:false,discount:20,searchMode:'auto',shops:['ozon','wb','ym']};
const bounded=(v,min,max,fallback)=>Number.isFinite(Number(v))&&String(v).trim()!==''?Math.min(max,Math.max(min,Math.trunc(Number(v)))):fallback;
function readPolicy(){try{const p=JSON.parse(stored('mr_policy','{}'));return {maxDays:bounded(p.maxDays,0,90,3),allowLate:!!p.allowLate,discount:bounded(p.discount,1,90,20),searchMode:['auto','fast','deep'].includes(p.searchMode)?p.searchMode:'auto',comparisonMode:['auto','model','selection'].includes(p.comparisonMode)?p.comparisonMode:'auto',shops:Array.isArray(p.shops)&&p.shops.some(x=>defaults.shops.includes(x))?defaults.shops.filter(x=>p.shops.includes(x)):defaults.shops.slice()}}catch{return {...defaults,shops:defaults.shops.slice()}}}
let policy=readPolicy(),activePolicy={...policy},scanDate=new Date().toISOString();
const shopIds={ozon:'scanOzon',wb:'scanWb',ym:'scanYm'};
function deadline(p,base=new Date()){const d=new Date(base);d.setDate(d.getDate()+p.maxDays);return 'Доставка до '+d.toLocaleDateString('ru-RU',{day:'numeric',month:'long'})+' · '+p.maxDays+' дн.'}
function fillSettings(){for(const [m,id] of Object.entries(shopIds))$(id).checked=policy.shops.includes(m);$('searchMode').value=policy.searchMode;$('comparisonMode').value=policy.comparisonMode||'auto';$('maxDays').value=policy.maxDays;$('allowLate').checked=policy.allowLate;$('discount').value=policy.discount;previewDeadline();}
function previewDeadline(){$('discount').disabled=!$('allowLate').checked;$('deadlinePreview').textContent=deadline({maxDays:bounded($('maxDays').value,0,90,3)});}
function updateDeadline(){$('deadlineLabel').textContent=deadline(policy);}
function openSettings(){fillSettings();$('settings').showModal();}

const states={pending:'Ожидание',searching:'Ищем',checking:'Проверяем',complete:'Завершено',partial:'Поиск завершён',blocked:'Доступ ограничен',error:'Ошибка',empty:'Нет результатов',ok:'Завершено'};
function msg(text){$('searchError').textContent=text||'';$('searchError').hidden=!text}
async function api(path,method='GET',body){
 const r=await fetch(path,{method,credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-MarketRadar-Guest':'1'},...(body?{body:JSON.stringify(body)}:{})});
 let data={};try{data=await r.json()}catch{}
 if(!r.ok){const e=Error(typeof data.detail==='string'?data.detail:'Ошибка HTTP '+r.status);e.status=r.status;throw e}return data;
}
const systemTheme=matchMedia('(prefers-color-scheme: dark)');
function setTheme(v){const value=['system','dark','light'].includes(v)?v:'system';document.documentElement.dataset.theme=value==='system'?(systemTheme.matches?'dark':'light'):value;$('theme').value=value;store('mr_theme',value)}
systemTheme.addEventListener('change',()=>{if($('theme').value==='system')setTheme('system')});
setTheme(stored('mr_theme','system'));updateDeadline();fillSettings();$('consent').checked=stored('mr_consent','yes')==='yes';
$('theme').onchange=()=>setTheme($('theme').value);
$('settingsButton').onclick=openSettings;$('editDeadline').onclick=openSettings;$('maxDays').oninput=previewDeadline;$('allowLate').onchange=previewDeadline;
$('closeSettings').onclick=()=>$('settings').close();
$('saveSettings').onclick=()=>{const shops=Object.keys(shopIds).filter(m=>$(shopIds[m]).checked);if(!shops.length){alert('Выберите хотя бы один магазин');return}if(!$('maxDays').reportValidity()||!$('discount').reportValidity())return;policy={maxDays:bounded($('maxDays').value,0,90,3),allowLate:$('allowLate').checked,discount:bounded($('discount').value,1,90,20),searchMode:$('searchMode').value,comparisonMode:$('comparisonMode').value,shops};store('mr_policy',JSON.stringify(policy));store('mr_consent',$('consent').checked?'yes':'no');updateDeadline();$('settings').close()};
function view(name){for(const v of ['search','history','shops']){$(v+'View').hidden=v!==name;$(v+'Tab').classList.toggle('active',v===name)}if(name==='shops')renderShops()}
$('searchTab').onclick=()=>view('search');
$('historyTab').onclick=()=>{view('history');loadHistory()};$('shopsTab').onclick=()=>view('shops');
// The URL fragment identifies this tab's search. A fresh root URL never
// attaches to a running job merely because another tab saved it in history.
function tabJobId(){try{return new URLSearchParams(location.hash.slice(1)).get('search')||null}catch{return null}}
function rememberTabJob(id){try{const u=new URL(location.href);u.hash=id?'search='+encodeURIComponent(id):'';history.replaceState(null,'',u.href)}catch{}}
function historyRows(){try{const rows=JSON.parse(stored('mr_local_history_v22','[]'));return Array.isArray(rows)?rows:[]}catch{return []}}
function saveHistory(){if(!job||!jobId)return;const rows=historyRows().filter(x=>x.id!==jobId);const old=historyRows().find(x=>x.id===jobId);rows.unshift({id:jobId,query:activeQuery,created:old?.created||Date.now(),policy:activePolicy,shops:activeShops,scanDate,retainedOffers,retainedMarkets,result:{...job,offers:(job.offers||[]).slice(0,100)}});store('mr_local_history_v22',JSON.stringify(rows.slice(0,15)))}
function loadHistory(){const rows=historyRows();$('history').innerHTML=rows.map(j=>'<button class="historyrow" data-id="'+esc(j.id)+'"><strong>'+esc(j.query)+'</strong><span>'+esc(new Date(j.created).toLocaleDateString('ru-RU'))+'</span></button>').join('')||'<div class="empty">История в этом браузере пока пуста.</div>';for(const el of $('history').querySelectorAll('button'))el.onclick=()=>{const row=rows.find(x=>x.id===el.dataset.id);if(!row)return;view('search');$('query').value=row.query;activeQuery=row.query;clearTimeout(timer);stopStream();generation++;jobId=row.id;rememberTabJob(jobId);job=row.result;activePolicy=row.policy||readPolicy();activeShops=row.shops||Object.keys(job.markets||{});scanDate=row.scanDate||new Date(row.created).toISOString();retainedOffers=row.retainedOffers||[];retainedMarkets=row.retainedMarkets||{};running=job.state==='running';expanded=false;updateSearchButton();$('results').hidden=false;if(job.state==='running'){render();subscribe(generation)}else{render();if(job.state==='running')$('jobState').textContent='Последний сохранённый результат'}}}
$('searchForm').onsubmit=e=>{e.preventDefault();if(running&&!backgroundChecking()&&$('query').value.trim()===activeQuery)stopSearch();else startSearch()};
$('query').addEventListener('input',updateSearchButton);
function updateSearchButton(){$('searchButton').textContent=starting&&!running?'Запуск…':running&&!backgroundChecking()&&$('query').value.trim()===activeQuery?'Остановить':'Найти';}
const activeStates=['pending','searching','checking'];
let previewJob=null,previewReady=false,previewBaseline=[],latestImprovement=null;
function initialComparisonReady(offers,status,shops,p){
 const usable=offers.filter(o=>Number.isFinite(o.price)&&o.price>0&&days(o)<=p.maxDays);
 return usable.length>0&&shops.length>0&&shops.every(id=>usable.some(o=>shop(o)===id)||status[id]?.coverage_complete===true&&['complete','empty','ok'].includes(status[id]?.state));
}
function initialComparisonSettled(offers,status,shops,p){
 return offers.some(o=>o.price>0&&days(o)<=p.maxDays)&&shops.length>0&&shops.every(id=>offers.some(o=>shop(o)===id&&o.price>0&&days(o)<=p.maxDays)||['complete','partial','blocked','error','empty','ok'].includes(status[id]?.state));
}
function marketplaceSummary(offers,status,shops,p,isRunning){
 return shops.map(id=>{
  const has=offers.some(o=>shop(o)===id&&o.price>0&&days(o)<=p.maxDays),m=status[id]||{};
  return {id,label:has&&m.retrieval_gap==='first_price_page_missing'?'Выдача неполная':has?'Есть предложения':m.state==='blocked'?'Доступ ограничен':m.state==='error'?'Ошибка поиска':isRunning&&(!m.state||activeStates.includes(m.state))?'Ищем':m.coverage_complete?'Нет предложений в срок':'Выдача неполная',has};
 });
}
function improvedOffer(previous,current,p){
 const eligible=rows=>rows.filter(o=>o.price>0&&days(o)<=p.maxDays);
 const before=eligible(previous),after=eligible(current);
 if(!before.length)return null;
 const oldBest=Math.min(...before.map(o=>o.price));
 const winners=after.filter(o=>o.price<oldBest);
 if(winners.length){const offer=winners.sort((a,b)=>a.price-b.price||days(a)-days(b))[0];return {offer,saving:oldBest-offer.price,kind:'price'}}
 // Compare an already observed model (and store) without mixing distinct models.
 const upgrades=[];
 for(const o of after){
  const code=modelCode(o)?.key;
  const peers=before.filter(b=>shop(b)===shop(o)&&(code?modelCode(b)?.key===code:b.url===o.url));
  if(!peers.length)continue;
  const min=Math.min(...peers.map(b=>b.price));
  if(o.price<min)upgrades.push({offer:o,saving:min-o.price,kind:'price'});
  else if(peers.some(b=>o.price<=b.price&&days(o)<days(b))&&!before.some(b=>(code?modelCode(b)?.key===code:b.url===o.url)&&b.price<=o.price&&days(b)<=days(o)))upgrades.push({offer:o,saving:0,kind:'delivery'});
 }
 return upgrades.sort((a,b)=>b.saving-a.saving||a.offer.price-b.offer.price)[0]||null;
}
function resetPreview(){previewJob=jobId;previewReady=false;previewBaseline=[];latestImprovement=null}
function updatePreview(){
 if(previewJob!==jobId)resetPreview();
 const all=offersOf(job||{});
 if(!previewReady){
  if(initialComparisonSettled(all,job?.markets||{},activeShops,activePolicy)){previewReady=true;previewBaseline=all}
  return;
 }
 const next=improvedOffer(previewBaseline,all,activePolicy);
 if(next)latestImprovement=next;
 previewBaseline=all;
}
function backgroundChecking(){return running&&previewReady&&previewJob===jobId}
function renderImprovement(){
 const el=$('searchImprovement');el.hidden=!latestImprovement;
 if(!latestImprovement)return;
 const {offer,saving,kind}=latestImprovement;
 $('improvementTitle').textContent=kind==='price'?'Нашли выгоднее — '+rub(offer.price):'Нашли более быструю доставку';
 $('improvementDetail').textContent=[offer.title,markets.find(x=>x[0]===shop(offer))?.[1],deliveryText(offer),saving?'Экономия '+rub(saving):''].filter(Boolean).join(' · ');
 $('improvementLink').href=link(offer.url);
}
$('dismissImprovement').onclick=()=>{latestImprovement=null;renderImprovement()};
$('stopBackground').onclick=()=>stopSearch();
const renderedHTML=new WeakMap();
function updateHTML(el,html){if(renderedHTML.get(el)===html)return;el.innerHTML=html;renderedHTML.set(el,html)}
function marketStage(m,active){
 if(!m?.state)return active?'Ожидание':'Не проверено';
 if(m.state==='searching')return m.phase==='deep'?'Расширенный поиск':m.phase==='retry'||m.retry_attempt?'Повторяем поиск':'Ищем товары';
 if(m.state==='checking')return m.phase==='deep'?'Расширенная проверка · '+(m.checked||0)+' карточек':m.detail_total>0?'Проверяем '+Math.min(m.checked||0,m.detail_total)+' из '+m.detail_total:'Проверяем цену и доставку';
 return states[m.state]||'Не проверено';
}
function emptyMarket(m,active){
 if(active&&(!m.state||activeStates.includes(m.state)))return 'Ищем предложения…';
 if(m.state==='blocked')return 'Магазин ограничил доступ';
 if(m.state==='error')return 'Не удалось проверить магазин';
 if(m.coverage_complete===true)return 'Нет подходящих предложений';
 return 'Не найдено в проверенной части выдачи';
}
function progressInfo(status,shops){
 const rows=shops.map(id=>status[id]||{});
 const done=rows.filter(m=>['complete','partial','blocked','error','empty','ok'].includes(m.state)).length;
 const checking=rows.some(m=>m.state==='checking');
 const retry=rows.some(m=>m.state==='searching'&&(m.retry_attempt||m.phase==='retry'));
 return {done,total:rows.length,label:retry?'Повторяем поиск по площадкам':checking?'Проверяем цены и сроки доставки':'Собираем предложения'};
}
function renderProgress(){
 const background=backgroundChecking();
 const show=(starting||running)&&!background;$('searchProgress').hidden=!show;
 $('backgroundCheck').hidden=!background;
 if(job){
  const all=offersOf(job),status=job.markets||{};
  const ready=initialComparisonReady(all,status,activeShops,activePolicy);
  $('backgroundTitle').textContent=ready?'Уточняем предложения в фоне':'Продолжаем поиск на остальных площадках';
  $('backgroundDetail').textContent=ready?'Уже можно сравнивать цены и переходить в магазины.':'Сравнение пока неполное. Найденные предложения доступны.';
  $('marketCoverage').hidden=!activeShops.length;
  updateHTML($('marketCoverage'),marketplaceSummary(all,status,activeShops,activePolicy,running).map(x=>'<span><i class="'+esc(x.id)+'"></i><strong>'+esc(markets.find(m=>m[0]===x.id)?.[1]||x.id)+'</strong> · '+esc(x.label)+'</span>').join(''));
 }else $('marketCoverage').hidden=true;
 if(!show)return;
 const p=progressInfo(starting&&!running?{}:job?.markets||{},starting&&!running?policy.shops:activeShops.length?activeShops:policy.shops);
 $('progressLabel').textContent=starting&&!running?'Запускаем поиск':p.label;
 $('progressCount').textContent=p.done+' из '+p.total+' площадок обработано';
 $('progressFill').style.width=p.total?100*p.done/p.total+'%':'0%';
}
async function stopSearch(){if(!jobId||starting)return;try{await api('/api/mobile/browser/jobs/'+encodeURIComponent(jobId),'DELETE');clearTimeout(timer);stopStream();generation++;running=false;job={...(job||{}),query:activeQuery,state:'cancelled'};render();saveHistory();updateSearchButton()}catch(e){msg(e.message)}}
async function startSearch(retry=null){
 if(starting)return;msg('');
 const q=retry?activeQuery:$('query').value.trim();if(q.length<3)return;
 if(!$('consent').checked){msg('Разрешите обработку сведений о товарах в настройках.');openSettings();return}
 starting=true;$('searchButton').disabled=true;updateSearchButton();renderProgress();
 try{const shops=retry||policy.shops;const p=retry?activePolicy:policy;const x=await api('/api/mobile/browser/start','POST',{query:q,shops,max_days:p.maxDays,allow_late:p.allowLate,discount_percent:p.discount,search_mode:p.searchMode||'auto',comparison_mode:p.comparisonMode||'auto'});if(!retry){activePolicy={...policy};activeShops=shops.slice();scanDate=new Date().toISOString();retainedOffers=[];retainedMarkets={};expanded=false;showLaterSelection=false;selectionSort='price';}else{retainedOffers=(job?.offers||[]).filter(o=>!shops.includes(shop(o)));retainedMarkets=Object.fromEntries(Object.entries(job?.markets||{}).filter(([id])=>!shops.includes(id)));}activeQuery=q;view('search');openJob(x.id)}
 catch(e){msg(e.message)}
 finally{starting=false;$('searchButton').disabled=false;updateSearchButton();renderProgress()}
}
function openJob(id){clearTimeout(timer);stopStream();jobId=id;resetPreview();rememberTabJob(id);job={query:activeQuery,state:'running',offers:retainedOffers.slice(),markets:{...retainedMarkets}};running=true;updateSearchButton();generation++;$('results').hidden=false;$('jobState').textContent='Ищем предложения';$('resultsHeading').textContent=$('query').value.trim()||'Результаты';$('offers').innerHTML='<div class="empty">Поиск выполняется...</div>';updateHTML($('marketStatuses'),'');$('count').textContent='';render();saveHistory();subscribe(generation)}
// One live connection per search. A generation change cancels the old
// subscription; legacy servers/proxies can still use the existing polling API.
let streamController=null,lastHistoryWrite=0;
function applySnapshot(data,g){
 if(g!==generation)return false;
 job={...data,query:activeQuery,offers:[...retainedOffers,...(data.offers||[])],markets:{...retainedMarkets,...data.markets}};
 running=job.state==='running';updatePreview();updateSearchButton();render();if(!running||Date.now()-lastHistoryWrite>=2000){saveHistory();lastHistoryWrite=Date.now()}return running;
}
function stopStream(){if(streamController){streamController.abort();streamController=null}}
async function readSnapshots(response,onSnapshot){
 if(!response.ok||!response.body||!response.headers.get('content-type')?.includes('application/x-ndjson'))throw Error('Stream unavailable');
 const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';
 try{
  while(true){
   const {value,done}=await reader.read();
   buffer+=decoder.decode(value||new Uint8Array(),{stream:!done});
   if(buffer.length>4000000)throw Error('Oversized stream frame');
   let i;while((i=buffer.indexOf('\n'))>=0){
    const line=buffer.slice(0,i);buffer=buffer.slice(i+1);
    if(line.trim()&&!onSnapshot(JSON.parse(line)))return;
   }
   if(done){if(buffer.trim())onSnapshot(JSON.parse(buffer));return;}
  }
 }finally{await reader.cancel().catch(()=>{});reader.releaseLock()}
}
async function subscribe(g){
 stopStream();const c=new AbortController();streamController=c;
 try{
  const response=await fetch('/api/mobile/browser/jobs/'+encodeURIComponent(jobId)+'/events',{credentials:'same-origin',cache:'no-store',headers:{'X-MarketRadar-Guest':'1'},signal:c.signal});
  await readSnapshots(response,data=>applySnapshot(data,g));
 }catch(e){if(c.signal.aborted||g!==generation)return}
 finally{if(streamController===c)streamController=null}
 if(g===generation&&running&&!c.signal.aborted)poll(g);
}
async function poll(g,failures=0){try{const data=await api('/api/mobile/browser/jobs/'+encodeURIComponent(jobId));if(g!==generation)return;if(applySnapshot(data,g))timer=setTimeout(()=>poll(g),1500)}catch(e){if(g!==generation||!running)return;if([401,403,404,410].includes(e.status)){running=false;if(job){job.state='interrupted';job.error='Серверный поиск недоступен · сохранённые результаты';render();saveHistory()}updateSearchButton();renderProgress();return}$('jobState').textContent='Связь прервана · переподключаемся, поиск продолжается';timer=setTimeout(()=>poll(g,failures+1),Math.min(15000,1500*Math.pow(2,Math.min(failures,4))))}}
function link(url){try{const u=new URL(url);return u.protocol==='https:'&&markets.some(([m])=>m==='ozon'?/(^|\.)ozon\.ru$/.test(u.hostname):m==='wb'?/(^|\.)wildberries\.ru$/.test(u.hostname):u.hostname==='market.yandex.ru')?u.href:''}catch{return ''}}
function image(url){try{const u=new URL(url);return u.protocol==='https:'?u.href:''}catch{return ''}}
function shop(o){return o.market_id||markets.find(x=>x[1]===o.market)?.[0]||''}
function days(o){return Number.isInteger(o.delivery_days)&&o.delivery_days>=0?o.delivery_days:9999}
function offersOf(j){return (j.offers||[]).filter(o=>link(o.url)&&Number.isFinite(o.price)&&o.price>0).map(o=>({...o,market_id:shop(o),verified_detail:!!o.verified_detail}))}
function img(o,cls){const u=image(o.image_url);return u?'<img class="'+cls+'" src="'+esc(u)+'" alt="" loading="lazy" referrerpolicy="no-referrer">':''}
function deliveryText(o){const n=days(o);if(n===9999)return 'Дата доставки неизвестна';const d=new Date(scanDate);d.setDate(d.getDate()+n);return 'Доставка '+d.toLocaleDateString('ru-RU',{day:'numeric',month:'long'})+(n>activePolicy.maxDays?' · позже срока':'')}
function displayKey(o){return [shop(o),o.price,days(o),o.condition||'',String(o.title||'').toLowerCase().replace(/ё/g,'е').replace(/\s+(?:купить\s+за|в\s+интернет-магазине).*$/iu,'').replace(/\b\d{8,}\b/g,' ').replace(/[^\p{L}\p{N}]+/gu,' ').trim()].join('|')}
function chooseOffers(all,p,more,deliveryFirst=false){
 const sorted=all.slice().sort((a,b)=>a.price-b.price||days(a)-days(b)||Number(b.verified_detail)-Number(a.verified_detail));
 const timely=sorted.filter(o=>days(o)<=p.maxDays),best=timely[0]?.price||0,confirmedBest=timely.find(o=>o.verified_detail)?.price||0;
 const visible=[],seen=new Set(),shops=new Set(),extras={};
 function add(o){const k=displayKey(o);if(seen.has(k))return false;seen.add(k);visible.push(o);return true}
 for(const o of timely)if(!shops.has(shop(o))){shops.add(shop(o));add(o)}
 if(more&&best)for(const o of timely){if(visible.length>=12)break;if(o.price*100>best*105)break;if((extras[shop(o)]||0)>=2)continue;if(add(o))extras[shop(o)]=(extras[shop(o)]||0)+1}
 const late=[];if(p.allowLate&&confirmedBest)for(const o of sorted){if(late.length>=2)break;if(!o.verified_detail||days(o)<=p.maxDays||days(o)===9999||o.price*100>confirmedBest*(100-p.discount))continue;if(add(o))late.push(o)}
 // An absolute minimum outside the delivery window is not a recommended offer.
 const cheaperOutside=sorted.filter(o=>days(o)>p.maxDays&&days(o)!==9999&&(!best||o.price<best));
 const outside=cheaperOutside.find(o=>!seen.has(displayKey(o)))||null;
 visible.sort((a,b)=>Number(days(a)>p.maxDays)-Number(days(b)>p.maxDays)||(deliveryFirst?days(a)-days(b)||a.price-b.price:a.price-b.price||days(a)-days(b)));
 return {visible,best:visible.filter(o=>days(o)<=p.maxDays||late.includes(o)).sort((a,b)=>a.price-b.price)[0],outside};
}
function renderCards(filtered){return filtered.map(o=>'<article class="offer">'+(img(o,'product-image')||'<div class="product-image blank">Фото</div>')+'<div class="offer-main"><div class="offer-meta">'+esc(markets.find(x=>x[0]===o.market_id)?.[1]||o.market)+'</div><h3>'+esc(o.title)+'</h3><div class="offer-meta">'+esc(deliveryText(o))+' · '+(o.verified_detail?'Цена подтверждена':'Цена из выдачи')+'</div></div><div class="offer-price"><strong>'+rub(o.price)+'</strong><small>'+esc([unitPriceText(o),o.condition].filter(Boolean).join(' · '))+'</small><a href="'+esc(link(o.url))+'" target="_blank" rel="noopener noreferrer">В магазин ↗</a></div></article>').join('')||'<div class="empty">'+(job.state==='running'?'Поиск выполняется…':'Подходящих предложений нет.')+'</div>';}
function cleanBrand(value){
 const v=String(value||'').trim();
 // Marketplace badges and verification statuses are not manufacturer names.
 if(!v||v.length>80||/^(?:бренд\s*(?:проверен|подтвержден|подтверждён|не указан|неизвестен)|нет бренда|без бренда|no brand|unknown|verified brand|brand verified|original|оригинал)$/i.test(v))return '';
 return v;
}
function modelCode(o){
 const normalizeCode=s=>String(s||'').toUpperCase().replace(/[\s-]+/g,'');
 const title=String(o.title||'').toUpperCase();
 // Only use a structured model identifier or a high-specificity
 // letter/number/letter code observed in the actual product heading.
 const explicit=String(o.model||'').trim();
 const exact=new Map();
 for(const m of (title+' '+explicit.toUpperCase()).matchAll(/(?:^|[^A-Z0-9])([A-Z]{3,8})[-‐‑–—]\s*(\d{4,8})(?![A-Z0-9-])/g)){
  if(!['WIFI','USB','TYPE','LED','RGB','SMART','HOME','ZIGBEE','MODEL'].includes(m[1]))exact.set(normalizeCode(m[1]+m[2]),m[1]+'-'+m[2]);
 }
 if(exact.size===1){const [key,label]=[...exact][0];return {key,label}}
 if(exact.size>1)return null;
 if(/^[A-ZА-Я]{2,8}[\s-]*\d{2,6}[\s-]*[A-ZА-Я]{1,8}(?:[\s-]*\d{1,3})?$/i.test(explicit))return {key:normalizeCode(explicit),label:explicit.toUpperCase()};
 const codes=[...title.matchAll(/(?:^|[^\p{L}\p{N}])([A-Z]{2,7})[\s-]*(\d{3,5})[\s-]*([A-Z]{2,8})(?=$|[^\p{L}\p{N}])/gu)]
 .filter(m=>!['WIFI','USB','TYPE','LED','RGB','SSD','HDD','BLUETOOTH','ZIGBEE','MATTER','HOME','SMART'].includes(m[1])&&!['ML','MAH','WIFI','USB','GB','TB','W','LM','HZ','KW','MM','CM','PRO','MAX','HOME','LED','RGB'].includes(m[3]));
 const unique=new Map(codes.map(m=>[normalizeCode(m[1]+m[2]+m[3]),m[1]+' '+m[2]+m[3]]));
 for(const m of (title+' '+explicit.toUpperCase()).matchAll(/(?:^|[^A-Z0-9])([A-Z]{3,8})-(\d{4,8})(?![A-Z0-9-])/g)){
  if(!['WIFI','USB','TYPE','LED','RGB','SMART','HOME','ZIGBEE','MODEL'].includes(m[1]))unique.set(normalizeCode(m[1]+m[2]),m[1]+'-'+m[2]);
 }
 if(unique.size===1){const [key,label]=[...unique][0];return {key,label}}
 return null;
}
function offerIdentity(o){
 // A shared explicit model code is useful evidence, but an explicitly
 // different pack size must never be treated as the same configuration.
 const title=String(o.title||'').toLowerCase().replace(/ё/g,'е');
 const packs=[...new Set([...title.matchAll(/(?:^|[^\d])(\d{1,5})\s*(?:шт(?:ук[аи]?)?|pcs|pieces)(?![\p{L}\p{N}])/gu)].map(m=>Number(m[1])))].sort((a,b)=>a-b);
 const code=modelCode(o);
 if(code)return 'model:'+code.key+'|pack:'+packs.join(',');
 // Full normalized name, not just shared words or a brand, is the fallback
 // for products that do not have a conventional manufacturer SKU.
 const name=title.replace(/[^\p{L}\p{N}]+/gu,' ').trim();
 return name?'title:'+name:'listing:'+shop(o)+':'+String(o.url||'');
}
function modelComparisonGroup(all,p){
 const sorted=all.slice().sort((a,b)=>a.price-b.price||days(a)-days(b));
 const timely=sorted.filter(o=>days(o)<=p.maxDays),late=sorted.filter(o=>days(o)>p.maxDays&&days(o)!==9999);
 return {best:timely[0],later:late[0],unknown:true,stores:markets.map(([id,name])=>{
   const rows=timely.filter(o=>shop(o)===id),best=rows[0],fast=rows.slice().sort((a,b)=>days(a)-days(b)||a.price-b.price)[0];
   return {id,name,best,fastest:best&&fast&&days(fast)<days(best)&&!timely.some(o=>o!==fast&&o.price<=fast.price&&days(o)<=days(fast)&&(o.price<fast.price||days(o)<days(fast)))?fast:undefined,later:late.find(o=>shop(o)===id&&(!best||o.price<best.price))};
 })};
}
function brandGroups(all,p){
 const clean=s=>String(s||'').trim();
 const known=new Map();
 for(const o of all){const brand=cleanBrand(o.brand);if(brand)known.set(brand.toLowerCase(),brand)}
 // Reuse only actual brand evidence observed in this search.
 const resolvedBrands=new Map();
 for(const o of all){
  const title=clean(o.title).toLowerCase(),explicit=cleanBrand(o.brand);
  let brand=explicit;
  if(!brand){
   const hits=[...known.entries()].filter(([k])=>(' '+title.replace(/[^\p{L}\p{N}]+/gu,' ')+' ').includes(' '+k.replace(/[^\p{L}\p{N}]+/gu,' ')+' '));
   // Brand mentions in compatibility statements are not manufacturer evidence.
   if(hits.length===1&&!/(?:совместим|работает с|подходит для|compatible with)/i.test(title))brand=hits[0][1];
  }
  // A model-code prefix does not identify a manufacturer without evidence.
  resolvedBrands.set(o,brand);
 }
 const codeBrands=new Map();
 for(const [o,brand] of resolvedBrands){const code=modelCode(o)?.key;if(code&&brand){if(!codeBrands.has(code))codeBrands.set(code,new Map());codeBrands.get(code).set(brand.toLowerCase(),brand)}}
 const groups=new Map();
 for(const o of all){
  let brand=resolvedBrands.get(o);
  const code=modelCode(o);
  const peers=codeBrands.get(code?.key);
  if(!brand&&peers?.size===1)brand=[...peers.values()][0];
  const key=brand?'brand:'+brand.toLowerCase():'unbranded:'+offerIdentity(o);
  if(!groups.has(key))groups.set(key,{brand:brand||'Бренд не указан',unknown:!brand,offers:[]});
  groups.get(key).offers.push(o);
 }
 return [...groups.values()].map(g=>{
  const sorted=g.offers.slice().sort((a,b)=>a.price-b.price||days(a)-days(b)||Number(b.verified_detail)-Number(a.verified_detail));
  const timely=sorted.filter(o=>days(o)<=p.maxDays),late=sorted.filter(o=>days(o)>p.maxDays&&days(o)!==9999);
  const stores=markets.map(([id,name])=>({id,name,best:timely.find(o=>shop(o)===id),later:late.find(o=>shop(o)===id)}));
  const buckets=new Map();
  for(const o of sorted){
   const code=modelCode(o);
   // No shared SKU evidence: keep listings separate; equal brand alone is
   // never evidence that two listings are the same model.
   const key=offerIdentity(o);
   if(!buckets.has(key))buckets.set(key,{code,offers:[]});
   buckets.get(key).offers.push(o);
  }
  const modelGroups=[...buckets.values()].map(m=>{
   const t=m.offers.filter(o=>days(o)<=p.maxDays),l=m.offers.filter(o=>days(o)>p.maxDays&&days(o)!==9999);
   return {...m,brand:g.brand,unknown:g.unknown,best:t[0],later:l[0],
    stores:markets.map(([id,name])=>{const rows=t.filter(o=>shop(o)===id);const best=rows[0];const fastest=rows.slice().sort((a,b)=>days(a)-days(b)||a.price-b.price)[0];return {id,name,best,fastest:best&&fastest&&days(fastest)<days(best)&&!t.some(o=>o!==fastest&&o.price<=fastest.price&&days(o)<=days(fastest)&&(o.price<fastest.price||days(o)<days(fastest)))?fastest:undefined,later:l.find(o=>shop(o)===id)}})};
  }).sort((a,b)=>(a.best?.price??Infinity)-(b.best?.price??Infinity)||(a.later?.price??Infinity)-(b.later?.price??Infinity));
  return {...g,stores,best:timely[0],later:late[0],models:modelGroups.length,modelGroups};
 }).sort((a,b)=>(a.best?.price??Infinity)-(b.best?.price??Infinity)||(a.later?.price??Infinity)-(b.later?.price??Infinity));
}

let showLaterSelection=false,selectionSort='price';
function selectionEligible(all,p){
 const timely=all.filter(o=>days(o)<=p.maxDays),best=Math.min(...timely.map(o=>o.price));
 const comparison=new Map(),independent=[],modelBest=new Map();
 for(const o of timely){const code=offerIdentity(o);const key=code+'|'+shop(o);if(!comparison.has(key))comparison.set(key,[]);comparison.get(key).push(o);modelBest.set(code,Math.min(modelBest.get(code)??Infinity,o.price))}
 const keep=new Set(independent);
 for(const rows of comparison.values()){const cheapest=rows.slice().sort((a,b)=>a.price-b.price||days(a)-days(b))[0];const fastest=rows.slice().sort((a,b)=>days(a)-days(b)||a.price-b.price)[0];keep.add(cheapest);if(days(fastest)<days(cheapest)&&!timely.some(o=>o!==fastest&&offerIdentity(o)===offerIdentity(fastest)&&o.price<=fastest.price&&days(o)<=days(fastest)&&(o.price<fastest.price||days(o)<days(fastest))))keep.add(fastest)}
 return all.filter(o=>{if(keep.has(o))return true;if(days(o)<=p.maxDays||days(o)===9999)return false;const ref=modelBest.get(offerIdentity(o))??best;return o.price<ref&&(!p.allowLate||!Number.isFinite(ref)||o.price*100<=ref*(100-p.discount))});
}
function selectionSections(groups,p,sort='price'){
 const timely=groups.filter(g=>g.best);
 const late=groups.filter(g=>g.later&&(!g.best||g.later.price<g.best.price));
 if(sort==='delivery')timely.sort((a,b)=>days(a.best)-days(b.best)||a.best.price-b.best.price);
 late.sort((a,b)=>a.later.price-b.later.price);
 return {timely,late};
}
function selectionRow(g,late=false,faster=false){
 const field=faster?'fastest':late?'later':'best';
 const rows=g.stores.filter(x=>activeShops.includes(x.id)&&x[field]).map(x=>({name:x.name,id:x.id,o:x[field]})).sort((a,b)=>a.o.price-b.o.price);
 const main=faster?rows[0]?.o:late?g.later:g.best;
 if(!main||!rows.length)return '';
 const title=g.code?(g.unknown?'':g.brand+' ')+g.code.label:main.title;
 return '<article class="compare-row"><div class="compare-identity">'+(img(main,'compare-photo')||'<div class="compare-photo product-image blank">Фото</div>')+'</div><div class="compare-content"><div class="compare-title"><strong>'+esc(title)+'</strong></div><div class="compare-prices">'+rows.map(({name,id,o})=>'<div class="compare-price-row"><div class="compare-store"><i class="'+esc(id)+'"></i><strong>'+esc(name)+'</strong></div><div class="compare-cost"><strong>'+rub(o.price)+'</strong>'+(unitPriceText(o)?'<small class="muted">'+esc(unitPriceText(o))+'</small>':'')+'</div><div class="compare-delivery">'+esc(deliveryText(o))+'</div><a class="compare-link" href="'+esc(link(o.url))+'" target="_blank" rel="noopener noreferrer" aria-label="'+esc('Открыть товар в '+name)+'">В магазин ↗</a><div class="compare-listing-title">'+esc(o.title)+'</div><div class="compare-price-note">'+esc((o.verified_detail?'Цена подтверждена':'Цена из выдачи')+(o.condition?' · '+o.condition:''))+'</div></div>').join('')+'</div></div></article>';
}
function fasterSelectionSection(models){
 const cards=models.map(m=>selectionRow(m,false,true)).filter(Boolean);
 return cards.length?'<section class="compare-faster"><div class="compare-toolbar"><strong>Быстрее, но дороже · '+cards.length+'</strong></div>'+cards.join('')+'</section>':'';
}
function renderSelection(all,status){
 const groups=brandGroups(selectionEligible(all,activePolicy),activePolicy),{timely,late}=selectionSections(groups,activePolicy,selectionSort);
 const first=groups.find(g=>g.best),cheapLate=late[0]?.later;
 const modelsInTime=timely.flatMap(g=>g.modelGroups.filter(m=>m.best));
 const modelsLater=groups.flatMap(g=>g.modelGroups.filter(m=>m.later&&(!m.best||m.later.price<m.best.price))).sort((a,b)=>a.later.price-b.later.price);
 const byBrand=g=>g.modelGroups.filter(m=>m.best).sort((a,b)=>selectionSort==='delivery'?days(a.best)-days(b.best)||a.best.price-b.best.price:a.best.price-b.best.price).map(m=>selectionRow(m)).join('');
 const bestName=first?markets.find(x=>x[0]===shop(first.best))?.[1]:'';
 const summary=first?(job.state==='finished'?'Самый дешёвый из найденных в срок — ':'Лучший найденный пока в срок — ') +''+rub(first.best.price)+' на '+bestName+'. '+deliveryText(first.best)+'.':'Пока нет предложений с доставкой в срок.';
 $('bestSummary').hidden=false;
 $('bestSummary').innerHTML='<span class="muted">Подбор по характеристикам · '+esc(deadline(activePolicy,new Date(scanDate)))+'</span><strong>'+(first?'От '+rub(first.best.price):'Пока не найдено')+'</strong><span>'+esc(summary)+'</span>'+(cheapLate&&(!first||cheapLate.price<first.best.price)?'<span class="muted">Позже можно дешевле — '+rub(cheapLate.price)+' · '+esc(deliveryText(cheapLate))+(!activePolicy.allowLate?' · вне заданного срока':'')+'</span>':'');
 const controls='<div class="compare-toolbar"><strong>В срок · '+modelsInTime.length+'</strong><select id="selectionSort" aria-label="Сортировка"><option value="price">Сначала дешевле</option><option value="delivery">Сначала быстрее</option></select></div>';
 updateHTML($('marketStatuses'),controls+(timely.length?timely.map(g=>'<section class="compare-brand">'+(!g.unknown?'<div class="compare-brand-head"><strong>'+esc(g.brand)+'</strong><span>от '+rub(g.best.price)+'</span></div>':'')+byBrand(g)+'</section>').join(''):'<div class="empty">'+(running?'Ищем подходящие товары…':'В проверенной выдаче нет предложений в срок.')+'</div>')+fasterSelectionSection(modelsInTime)+(modelsLater.length?'<button type="button" class="outline compare-late-toggle" id="selectionLate" aria-expanded="'+showLaterSelection+'">'+(showLaterSelection?'Скрыть поздние предложения':'Показать более дешёвые варианты с поздней доставкой')+' · '+modelsLater.length+'</button>':'')+(showLaterSelection?modelsLater.map(g=>selectionRow(g,true)).join(''):''));
 $('marketStatuses').classList.toggle('selection-grid',true);
 const sort=$('selectionSort');if(sort){sort.value=selectionSort;sort.onchange=()=>{selectionSort=sort.value;render()}}
 const later=$('selectionLate');if(later)later.onclick=()=>{showLaterSelection=!showLaterSelection;render()};
 $('extraSection').hidden=true;$('moreOffers').hidden=true;
 $('coverageNotice').hidden=running||activeShops.every(id=>status[id]?.coverage_complete===true);
 const absent=activeShops.filter(id=>!all.some(o=>shop(o)===id&&days(o)<=activePolicy.maxDays));
 $('coverageNotice').textContent=(absent.length?'Нет предложений в срок: '+absent.map(id=>markets.find(x=>x[0]===id)?.[1]||id).join(', ')+'. ':'')+'Охват выдачи неполный; более низкие цены могут существовать.';
 $('retryResults').hidden=running||!missingShops().length;
 renderShops();
}
function unitPriceText(o,j=job){
 const item=(j?.purchase_comparison?.matched||[]).find(x=>shop(x)===shop(o)&&x.url===o.url&&x.price===o.price);
 if(!item)return '';
 const parts=[];
 for(const [key,label] of [['unit_price','шт.'],['price_per_kg','кг'],['price_per_l','л']]){
  if(Number.isFinite(item[key])&&item[key]>0)parts.push(new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2}).format(item[key])+' ₽/'+label);
 }
 return parts.join(' · ');
}
function observedRows(j,p){
 const confirmed=new Set(offersOf(j).map(o=>shop(o)+'|'+link(o.url)));
 const found=new Map();
 for(const o of j.observed_candidates||[]){
  const u=link(o.url),id=shop(o)+'|'+u;
  if(!u||!markets.some(([id])=>id===shop(o))||confirmed.has(id)||o.identity_status!=='unresolved'||!Number.isFinite(o.price)||o.price<=0||!String(o.title||'').trim())continue;
  const old=found.get(id);
  if(!old||(!old.price_in_detail&&o.price_in_detail))found.set(id,o);
 }
 return [...found.values()].sort((a,b)=>Number(days(a)>p.maxDays)-Number(days(b)>p.maxDays)||a.price-b.price);
}
function observedMarkup(j,p){
 return observedRows(j,p).map(o=>'<article class="offer">'+(img(o,'product-image')||'<div class="product-image blank">Фото</div>')+'<div class="offer-main"><div class="offer-meta">'+esc(markets.find(x=>x[0]===shop(o))?.[1]||'Магазин')+'</div><h3>'+esc(o.title)+'</h3><div class="offer-meta">'+esc(deliveryText(o))+' · Соответствие не подтверждено</div></div><div class="offer-price"><strong>'+rub(o.price)+'</strong><small>'+esc((o.price_in_detail?'Цена из карточки':'Цена из выдачи')+(o.condition?' · '+o.condition:''))+'</small><a href="'+esc(link(o.url))+'" target="_blank" rel="noopener noreferrer">Проверить ↗</a></div></article>').join('');
}
function unresolvedRows(j,p){
 const confirmed=new Set(offersOf(j).map(o=>shop(o)+'|'+link(o.url)));
 const found=new Map();
 for(const o of [...observedRows(j,p),...(j.unresolved_candidates||[])]){
  const url=link(o.url),id=shop(o)+'|'+url;
  if(!url||confirmed.has(id)||o.identity_status!=='unresolved'||!Number.isFinite(o.price)||o.price<=0||!String(o.title||'').trim())continue;
  const old=found.get(id);
  if(!old||(!(old.verified_detail||old.price_in_detail)&&(o.verified_detail||o.price_in_detail)))found.set(id,o);
 }
 return [...found.values()].sort((a,b)=>Number(days(a)>p.maxDays)-Number(days(b)>p.maxDays)||Number(b.verified_detail)-Number(a.verified_detail)||a.price-b.price);
}
function unresolvedMarkup(j,p){
 const rows=unresolvedRows(j,p);
 return rows.map(o=>'<article class="offer">'+(img(o,'product-image')||'<div class="product-image blank">Фото</div>')+'<div class="offer-main"><div class="offer-meta">'+esc(markets.find(x=>x[0]===shop(o))?.[1]||'Магазин')+'</div><h3>'+esc(o.title)+'</h3><div class="offer-meta">'+esc(deliveryText(o))+' · Соответствие запросу не подтверждено</div></div><div class="offer-price"><strong>'+rub(o.price)+'</strong><small>'+((o.verified_detail||o.price_in_detail)?'Цена из карточки':'Цена из выдачи')+'</small><a href="'+esc(link(o.url))+'" target="_blank" rel="noopener noreferrer">Проверить в магазине ↗</a></div></article>').join('');
}
function renderUnresolved(){
 const rows=unresolvedRows(job,activePolicy);
 $('unresolvedSection').hidden=!rows.length;
 $('unresolvedCount').textContent=String(rows.length);
 updateHTML($('unresolvedOffers'),unresolvedMarkup(job,activePolicy));
}
function render(){
 if(!job)return;
 renderUnresolved();
 if(previewJob!==jobId||!previewReady)updatePreview();
 renderProgress();renderImprovement();
 $('interpretedQuery').hidden=!job.search_query||job.search_query===job.query;
 $('interpretedQuery').textContent=job.search_query&&job.search_query!==job.query?'Ищем: '+job.search_query:'';
 $('resultsHeading').textContent=job.query;$('jobState').textContent=job.state==='running'?(backgroundChecking()?(initialComparisonReady(offersOf(job),job.markets||{},activeShops,activePolicy)?'Предварительные результаты':'Частичные результаты'):'Поиск выполняется'):job.state==='finished'?'Поиск завершён':job.state==='cancelled'?'Поиск остановлен':job.error||'Поиск завершён с ошибкой';
 const all=offersOf(job).sort((a,b)=>a.price-b.price);const status=job.markets||{};
 if(job.comparison_kind==='selection'){renderSelection(all,status);return}
 // Reuse the approved comparison card in exact-model mode too. Never
 // put extra expensive listings in the main comparison.
 const group=modelComparisonGroup(all,activePolicy);
 if(group.best){
  $('marketStatuses').classList.toggle('selection-grid',true);
  const late=group.stores.some(s=>s.later&&s.later.price<group.best.price);
  updateHTML($('marketStatuses'),selectionRow(group)+fasterSelectionSection([group])+(late?'<button type="button" class="outline compare-late-toggle" id="selectionLate">'+(showLaterSelection?'Скрыть поздние предложения':'Показать более дешёвые варианты с поздней доставкой')+'</button>':'')+(late&&showLaterSelection?selectionRow({...group,stores:group.stores.map(s=>({...s,later:s.later&&s.later.price<group.best.price?s.later:undefined}))},true):''));
  const toggle=$('selectionLate');if(toggle)toggle.onclick=()=>{showLaterSelection=!showLaterSelection;render()};
  $('bestSummary').hidden=false;$('bestSummary').innerHTML='<span class="muted">Лучшая найденная цена · '+esc(deadline(activePolicy,new Date(scanDate)))+'</span><strong>'+rub(group.best.price)+'</strong><span>'+esc(deliveryText(group.best))+'</span>';
  $('extraSection').hidden=true;$('moreOffers').hidden=true;
  $('coverageNotice').hidden=running||activeShops.every(id=>status[id]?.coverage_complete===true);
  $('coverageNotice').textContent='Охват выдачи неполный; более низкие цены могут существовать.';
  $('retryResults').hidden=running||!missingShops().length;
  renderShops();return;
 }
 $('marketStatuses').classList.toggle('selection-grid',false);
 const summary=chooseOffers(all,activePolicy,false);
 const incomplete=activeShops.filter(id=>status[id]?.coverage_complete!==true);
 $('coverageNotice').hidden=running||!incomplete.length;
 const firstPageMissing=activeShops.filter(id=>status[id]?.retrieval_gap==='first_price_page_missing');
 $('coverageNotice').textContent=firstPageMissing.length?'Недоступна первая страница дешёвых предложений: '+firstPageMissing.map(id=>markets.find(x=>x[0]===id)?.[1]||id).join(', ')+'. Минимальная цена не подтверждена.':summary.best?'Показаны лучшие найденные предложения. Возможны более низкие цены.':'Полнота поиска не подтверждена; подходящие предложения могут существовать.';
 $('retryResults').hidden=running||!missingShops().length;$('retryResults').textContent='Повторить поиск там, где нет предложений';
 $('bestSummary').hidden=false;$('bestSummary').innerHTML='<span class="muted">Лучшая найденная цена · '+esc(deadline(activePolicy,new Date(scanDate)))+'</span><strong>'+ (summary.best?rub(summary.best.price):'Пока не найдено')+'</strong>'+(summary.best?'<span class="muted">'+esc(markets.find(x=>x[0]===shop(summary.best))?.[1]||'')+' · '+esc(deliveryText(summary.best))+' · '+(summary.best.verified_detail?'Цена подтверждена':'Цена из выдачи, требует проверки')+'</span>':'');
 updateHTML($('marketStatuses'),markets.filter(([id])=>activeShops.includes(id)||id in status).map(([id,name])=>{
 const group=summary.visible.filter(o=>shop(o)===id&&days(o)<=activePolicy.maxDays),best=group[0],m=status[id]||{};
 return '<article class="market-card"><div class="market-top"><strong>'+name+'</strong><span class="muted">'+esc(best&&!running?'Найдено':marketStage(m,running))+'</span></div>'+(best?'<div class="market-product">'+(img(best,'')||'<div class="product-image blank">Фото</div>')+'<h3>'+esc(best.title)+'</h3></div><div class="market-price">'+rub(best.price)+'</div><div class="market-detail">'+esc(deliveryText(best))+'</div><div class="market-detail">'+(best.verified_detail?'Подтверждено':'Цена из выдачи')+(best.condition?' · '+esc(best.condition):'')+'</div><a href="'+esc(link(best.url))+'" target="_blank" rel="noopener noreferrer">В магазин ↗</a>':'<div class="market-price">—</div><div class="market-detail">'+esc(emptyMarket(m,running))+'</div>')+'</article>';
 }).join(''));
 const filtered=all.filter(o=>($('marketFilter').value==='all'||shop(o)===$('marketFilter').value)&&(!$('verifiedFilter').checked||o.verified_detail));
 const selected=chooseOffers(filtered,activePolicy,expanded,$('sortFilter').value==='delivery'),compact=chooseOffers(filtered,activePolicy,false),full=chooseOffers(filtered,activePolicy,true);
 const shownKeys=new Set(summary.visible.filter(o=>days(o)<=activePolicy.maxDays).map(displayKey));
 const timely=selected.visible.filter(o=>days(o)<=activePolicy.maxDays&&!shownKeys.has(displayKey(o))),late=selected.visible.filter(o=>days(o)>activePolicy.maxDays);
 $('extraSection').hidden=!expanded&&!late.length&&!selected.outside;
 $('offersHeading').textContent='Другие предложения';$('count').textContent=(timely.length+late.length+(selected.outside?1:0))+' предлож.';
 $('offers').innerHTML=(timely.length?renderCards(timely):'')+(late.length?'<h3 class="group-title">Позже, но дешевле</h3>'+renderCards(late):'')+(selected.outside?'<h3 class="group-title">Дешевле, но доставка дольше</h3>'+renderCards([selected.outside]):'');
 const extra=full.visible.filter(o=>days(o)<=activePolicy.maxDays&&!shownKeys.has(displayKey(o))).length;$('moreOffers').hidden=extra<=0;$('moreOffers').textContent=expanded?'Скрыть дополнительные предложения':'Показать выгодные варианты · '+extra;
 renderShops();
}
function missingShops(){return shopsWithoutOffers(activeShops,offersOf(job||{}),activePolicy)}
function shopsWithoutOffers(ids,offers,p){return ids.filter(id=>!offers.some(o=>shop(o)===id&&days(o)<=p.maxDays))}
function renderShops(){const status=job?.markets||{};const homes={ozon:'https://www.ozon.ru/',wb:'https://www.wildberries.ru/',ym:'https://market.yandex.ru/'};
 $('shopDetails').innerHTML=markets.map(([id,name])=>'<article class="historyrow"><div><strong>'+name+'</strong><p class="muted">'+esc(states[status[id]?.state]||'Поиск не запускался')+' · '+esc(status[id]?.message||'Публичный поиск')+'</p></div><a href="'+homes[id]+'" target="_blank" rel="noopener noreferrer">Открыть</a></article>').join('');
 $('retryMissing').hidden=!job||running||!missingShops().length;$('retryMissing').textContent='Повторить поиск там, где нет предложений';
}
$('moreOffers').onclick=()=>{expanded=!expanded;render()};
$('retryMissing').onclick=$('retryResults').onclick=()=>{if(!running&&missingShops().length)startSearch(missingShops())};
$('showReport').onclick=()=>{if(!job){alert('Поиск ещё не запускался');return}const report=JSON.stringify({query:activeQuery,policy:activePolicy,markets:job.markets,errors:job.errors,timings:job.timings},null,2);const url=URL.createObjectURL(new Blob([report],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='marketradar-search-report.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};

for(const id of ['marketFilter','sortFilter','verifiedFilter'])$(id).onchange=render;
const currentTabJob=tabJobId();const last=currentTabJob?historyRows().find(x=>x.id===currentTabJob):null;if(last){$('query').value=last.query;activeQuery=last.query;activePolicy=last.policy||readPolicy();activeShops=last.shops||Object.keys(last.result?.markets||{});scanDate=last.scanDate||new Date(last.created).toISOString();jobId=last.id;job=last.result;retainedOffers=last.retainedOffers||[];retainedMarkets=last.retainedMarkets||{};$('results').hidden=false;render();if(last.result?.state==='running'){running=true;updateSearchButton();subscribe(++generation)}}
})();
