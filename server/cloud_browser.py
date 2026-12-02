"""Server-side Chromium search. Preserve every observed product before ranking.

Only public pages are used. Blocked or partial pages remain explicitly partial.
No account or browser cookies are transported from Android.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
from urllib.parse import urljoin, urlparse, parse_qsl, urlencode, urlunparse
from .core import host_allowed, market_of, is_product_link, canonical, BLOCK_WORDS


def browser_failure_code(exc):
    """Expose the transport error class/code, never a request URL or secret."""
    match=re.search(r"\b(?:net::)?ERR_[A-Z0-9_]{3,80}\b",str(exc))
    return match.group(0) if match else type(exc).__name__


def available():
    if os.getenv("CLOUD_BROWSER_ENABLED", "false").lower() not in ("1", "true", "yes"):
        return False, "Облачный браузер ещё не развёрнут на сервере"
    try:
        from playwright.async_api import async_playwright  # noqa: F401
    except ImportError:
        return False, "На сервере не установлен Playwright"
    return True, "Облачный Chromium: публичный поиск по цене"


def sorted_search_url(url: str) -> str:
    """Request storefront price sorting; verify/record it separately."""
    market = market_of(url)
    p = urlparse(url)
    if not market or not (p.path.endswith("/search") or "search" in p.path):
        return url
    params = dict(parse_qsl(p.query, keep_blank_values=True))
    if market == "Яндекс Маркет":
        params["how"] = "aprice"
    elif market == "Wildberries":
        params["sort"] = "priceup"
    elif market == "Ozon":
        params["sorting"] = "price"
    # Stable parameter ordering prevents duplicate page visits when the storefront
    # reorders query arguments (e.g. page=2&how=aprice vs how=aprice&page=2).
    return urlunparse(p._replace(query=urlencode(sorted(params.items()))))


def next_listing_page(current,controls,visited):
    """Only follow an observed, same-query, forward pagination link."""
    cur=urlparse(current)
    query=dict(parse_qsl(cur.query))
    market=market_of(current)
    try:page=int(query.get("page","1"))
    except ValueError:return ""
    choices=[]
    term={"Wildberries":"search","Яндекс Маркет":"text","Ozon":"text"}.get(market)
    if not term or not query.get(term):return ""
    for item in controls:
        link=item.get("url","")
        if not link or not host_allowed(link) or market_of(link)!=market:continue
        dest=urlparse(link)
        params=dict(parse_qsl(dest.query))
        if dest.path.rstrip("/")!=cur.path.rstrip("/") or params.get(term)!=query.get(term):continue
        try:n=int(params.get("page","0"))
        except ValueError:continue
        if n!=page+1:continue
        normalized=sorted_search_url(link)
        if normalized not in visited:choices.append(normalized)
    return choices[0] if choices else ""

def _amount(value):
    """Integer-ruble purchase amounts; zero denotes absent/invalid evidence."""
    if isinstance(value, dict):
        for key in ("value", "amount", "price", "minPrice"):
            if key in value:
                return _amount(value[key])
        return 0
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value) if 1 <= value <= 50_000_000 else 0
    if isinstance(value, str):
        raw=value.strip()
        # Explicit currency text only, not dimensions, negative values,
        # dates or unrelated text with embedded digits.
        match=re.fullmatch(r"(\d{1,3}(?:[\s\u00a0\u202f]\d{3})+|\d{1,8})(?:[.,]\d{2})?\s*(?:₽|руб(?:лей|\.)?)?",raw,re.I)
        if not match:return 0
        n=int(re.sub(r"\s","",match.group(1)))
        return n if 1 <= n <= 50_000_000 else 0
    return 0


def network_products(payload, origin: str, max_nodes=60000, market: str | None = None):
    """Preserve first-party listings, including WB's documented numeric product route."""
    market = market or market_of(origin)
    products = []
    visited = 0
    todo = [(payload, 0)]
    while todo and visited < max_nodes:
        node, depth = todo.pop()
        visited += 1
        if isinstance(node, list):
            # JSON is acyclic; max_nodes bounds traversal even for deep feeds.
            # A fixed depth cutoff silently loses genuine product records.
            todo.extend((x, depth + 1) for x in reversed(node))
            continue
        if not isinstance(node, dict):
            continue
        todo.extend((x, depth + 1) for x in node.values() if isinstance(x, (list, dict)))
        title = next((node.get(k) for k in ("title", "name", "productName", "displayName")
                      if isinstance(node.get(k), str) and len(node[k]) > 7), "")
        if not title:
            continue
        raw = next((node.get(k) for k in ("url", "productUrl", "link", "shareUrl", "webUrl")
                    if isinstance(node.get(k), str) and node[k]), "")
        if not raw and market == "Wildberries":
            product_id = node.get("id")
            if isinstance(product_id, int) and 100000 <= product_id < 10**12:
                raw = f"/catalog/{product_id}/detail.aspx"
        if not raw:
            continue
        storefront = ("https://www.wildberries.ru/" if market == "Wildberries"
                      else "https://market.yandex.ru/" if market == "Яндекс Маркет"
                      else "https://www.ozon.ru/")
        candidate_url = urljoin(storefront, raw) if raw.startswith("/") else urljoin(origin, raw)
        if not is_product_link(market, candidate_url):
            continue
        amount = 0
        if market == "Wildberries":
            # WB first-party JSON amounts ending in U and sizes[].price.total
            # are provided in kopecks, unlike storefront ruble prices.
            for key in ("salePriceU", "priceU"):
                value = node.get(key)
                if isinstance(value, (int, float)) and value >= 100:
                    amount = _amount(value / 100)
                    if amount:break
            if not amount:
                sizes = node.get("sizes", [])
                for size in sizes if isinstance(sizes,list) else []:
                    if not isinstance(size,dict):continue
                    price_data = size.get("price",{})
                    if not isinstance(price_data,dict):continue
                    value = price_data.get("total") or price_data.get("product")
                    if isinstance(value,(int,float)) and value >= 100:
                        amount = _amount(value / 100)
                        if amount:break
        if not amount:
            for key in ("discountedPrice", "finalPrice", "salePrice", "price", "minPrice"):
                if key in node:
                    amount = _amount(node[key])
                    if amount:
                        break
        # Keep first-party JSON image evidence when the virtualized DOM card
        # has not yet appeared.
        image_url = ""
        for image_key in ("imageUrl", "image_url", "pictureUrl", "thumbnailUrl", "photoUrl"):
            candidate = node.get(image_key)
            if isinstance(candidate, str) and candidate:
                image = urljoin(origin, candidate)
                parsed_image = urlparse(image)
                if parsed_image.scheme == "https" and parsed_image.hostname:
                    image_url = image[:900]
                    break
        # Preserve actual product description and attributes from this same
        # linked JSON record, never surrounding unrelated catalogue records.
        descriptions = [str(node[k])[:750] for k in
                        ("description", "shortDescription", "brand", "subjectName",
                         "categoryName", "model", "vendorCode", "name")
                        if isinstance(node.get(k), str) and node[k].strip()]
        products.append({"url": canonical(candidate_url), "title": title[:240],
                         "context": " | ".join(descriptions)[:1800], "price": amount, "source": "network",
                         "brand": str(node.get("brand") or "")[:120] if isinstance(node.get("brand"),str) else "",
                         "model": str(node.get("model") or node.get("vendorCode") or "")[:120] if isinstance(node.get("model") or node.get("vendorCode"),str) else "",
                         "manufacturer_model": str(node.get("model") or "")[:120] if isinstance(node.get("model"),str) else "",
                         "category": next((node[k][:160] for k in ("categoryName","subjectName","productType")
                                           if isinstance(node.get(k),str) and node[k].strip()),""),
                         "identity_metadata_source":"product_record",
                         "pack_count": next((node[k] for k in ("packCount","quantityInPack") if type(node.get(k)) is int and 0<node[k]<=100000),None),
                         "compatible_models": [v[:160] for v in node.get("compatibleModels",[])[:30] if isinstance(v,str)] if isinstance(node.get("compatibleModels"),list) else [],
                         "image_url": image_url})
    return products, visited


def detail_identity_record(url, heading, documents):
    """Read identity only from JSON-LD Product records tied to this page.

    Do not use an offer price, related product, seller SKU as model, or a
    record belonging to another product. A missing field stays missing.
    """
    from .core import normalize
    if not heading or not market_of(url) or not is_product_link(market_of(url),url):
        return {}
    def string(value):
        return value.strip()[:160] if isinstance(value,str) else ""
    def named(value):
        return string(value.get("name")) if isinstance(value,dict) else string(value)
    target=canonical(url)
    found=[]
    for document in documents[:40]:
        if not isinstance(document,str) or len(document)>500000:continue
        try:root=json.loads(document)
        except (ValueError,TypeError,RecursionError):continue
        pending=[root]
        visited=0
        while pending and visited<200:
            record=pending.pop()
            visited+=1
            if isinstance(record,list):
                pending.extend(record[:200])
                continue
            if not isinstance(record,dict):continue
            for key in ("@graph","mainEntity"):
                if isinstance(record.get(key),(list,dict)):pending.append(record[key])
            kinds=record.get("@type",[])
            if isinstance(kinds,str):kinds=[kinds]
            if not isinstance(kinds,list) or not any(isinstance(v,str) and v.rsplit("/",1)[-1]=="Product" for v in kinds):continue
            raw=record.get("url") or record.get("@id")
            if not isinstance(raw,str):continue
            link=urljoin(url,raw)
            if market_of(link)!=market_of(url) or canonical(link)!=target:continue
            if normalize(string(record.get("name")))!=normalize(heading):continue
            data={"brand":named(record.get("brand")),
                  "manufacturer_model":named(record.get("model")),
                  "category":string(record.get("category"))}
            if any(data.values()):found.append(data)
    if not found:return {}
    merged={}
    for field in ("brand","manufacturer_model","category"):
        values={normalize(row[field]):row[field] for row in found if row[field]}
        if len(values)>1:return {"identity_metadata_source":"conflicting_records"}
        merged[field]=next(iter(values.values()),"")
    return {**merged,"identity_metadata_source":"product_record"}

# Independent of site CSS frameworks. Each product link is always preserved,
# even when price and title cannot be associated with its tile.
_DOM_SNAPSHOT = r"""(mode = false) => {
    const incremental=mode===true;
    const searchScan=incremental||mode==='full_search';
    const products = [];
    // Only search scans keep a per-document cache; detail pages and fixture
    // calls always read the complete document. Mutation tracking is local
    // to this page and resets on navigation.
    let cache=null;
    if(incremental){
        const id=Symbol.for('marketradar.listing.delta.v1');
        if(!window[id]){
            const state={records:new WeakMap(),dirty:new WeakSet(),generation:0};
            const invalidate=changes=>{
                for(const mutation of changes){
                    let node=mutation.target.nodeType===1?mutation.target:mutation.target.parentElement;
                    for(;node;node=node.parentElement)state.dirty.add(node);
                }
            };
            state.observer=new MutationObserver(invalidate);
            state.observer.observe(document.documentElement,{
                subtree:true,childList:true,characterData:true,attributes:true,
                attributeFilter:['href','title','aria-label','alt','src','srcset','data-src','data-srcset','data-original','data-lazy-src','class','style','hidden','data-nm-id','data-testid']
            });
            state.invalidate=invalidate;
            window[id]=state;
        }
        cache=window[id];
        cache.invalidate(cache.observer.takeRecords());
        cache.generation++;
    }
    let unchangedAnchors=0;
    const path = /\/(?:product\/|product--|card\/|offer\/|catalog\/\d+\/detail)/i;
    const price = /(?<![\d.,-])(\d{1,3}(?:[\s\u00a0\u202f]\d{3})+|\d{1,8})(?:[.,]\d{2})?\s*(?:₽|руб)/gi;
    // Index product cardinality bottom-up once, instead of repeatedly
    // traversing the entire growing grid for each anchor and ancestor.
    const counts=new WeakMap(), keys=new WeakMap(), productLinks=[];
    for(const a of document.querySelectorAll('a[href]')){
        try{
            const u=new URL(a.href);
            if(!path.test(u.pathname))continue;
            const key=u.origin+u.pathname.replace(/\/$/,'');
            keys.set(a,key);
            if(u.protocol==='https:')productLinks.push(a);
            for(let node=a;node;node=node.parentElement){
                const prior=counts.get(node);
                if(prior===2||prior===key)break;
                counts.set(node,prior===undefined?key:2);
            }
        }catch(e){}
    }
    const uniqueProducts=node=>{const n=counts.get(node);return n===2?2:n===undefined?0:1;};
    const tileRecords=new WeakMap();
    const textCache=new WeakMap();
    const readText=node=>{
        if(!node)return '';
        if(!textCache.has(node))textCache.set(node,node.innerText||'');
        return textCache.get(node);
    };
    for (const a of productLinks) {
        const previous=cache?.records.get(a);
        // Keep rechecking incomplete tiles periodically: lazy loaded images,
        // dates and prices may become available without changing their URL.
        if(previous && previous.key===keys.get(a) && previous.root.contains(a)
                && uniqueProducts(previous.root)<=1
                && !cache.dirty.has(a) && !cache.dirty.has(previous.root)
                && cache.generation-previous.generation<(previous.complete?16:3)){
            unchangedAnchors++;
            continue;
        }
        let tile = a.closest('[data-testid*="product"],[data-nm-id],article,li,.product-card');
        if(tile && uniqueProducts(tile)>1)tile=null;
        if (!tile) {
            let node = a;
            for(let i = 0; i < 8 && node.parentElement; i++) {
                node = node.parentElement;
                if(uniqueProducts(node)>1)break;
                const txt = readText(node).trim();
                price.lastIndex = 0;
                if(txt.length > 12 && txt.length < 2200 && price.test(txt)){
                    tile = node; break;
                }
            }
        }
        // Never attribute the cheapest price of a multi-product list to
        // every child anchor. Unknown price is preferable to a false minimum.
        const fallback = uniqueProducts(a.parentElement||a)>1 ? readText(a) :
            (readText(a.parentElement)||readText(a));
        const context = (readText(tile) || fallback || '')
            .trim().slice(0,2200);
        const titleCandidates = [
            a.getAttribute('title'), a.getAttribute('aria-label'), a.innerText,
            tile?.querySelector('h3,h2,[data-auto*="snippet-title"],[data-testid*="title"]')?.innerText,
            a.querySelector('img')?.alt, tile?.querySelector('img')?.alt
        ];
        const properTitle = s => {
            const v = (s||'').trim();
            return v.length >= 8 && !/(?:₽|руб\.?|в\s+сплит)/i.test(v) &&
                !/^(?:цена\s+с\s+картой|сплит|пэй|в\s+корзину|купить)/i.test(v);
        };
        const title = (titleCandidates.find(properTitle) ||
            titleCandidates.find(s=>!!(s||'').trim()) || '').trim().slice(0,300);
        // Photo, title and CTA anchors often refer to the same tile. Keep
        // different tiles independent because seller/price/delivery can differ.
        const recordRoot=tile||a;
        const cacheRoot=tile||a.parentElement||a;
        const remember=record=>{
            if(cache)cache.records.set(a,{key:keys.get(a),root:cacheRoot,
                generation:cache.generation,complete:!!(record.price&&record.delivery_hint&&record.image_url)});
        };
        let records=tileRecords.get(recordRoot);
        if(!records){records=new Map();tileRecords.set(recordRoot,records);}
        const key=keys.get(a);
        const prior=records.get(key);
        if(prior&&prior.context===context){
            if(properTitle(title)&&(!properTitle(prior.title)||title.length>prior.title.length))prior.title=title;
            remember(prior);
            continue;
        }
        price.lastIndex = 0;
        const matches = [...context.matchAll(price)];
        // A split/instalment payment is not the full purchase price.
        // WB and Yandex may show "Оплата частями 3 577 ₽" beside the
        // complete 12 990 ₽ price. Choosing the lowest monetary number
        // would falsely turn a payment into the cheapest product.
        const upfront = matches.filter(m => {
            const before = context.slice(
                context.lastIndexOf('\n',m.index)+1, m.index).trim();
            const after = context.slice(m.index+m[0].length,
                                        m.index+m[0].length+40);
            const fullPriceCue = /(?:цена(?: товара)?|стоимость|итого|к оплате|с кошельком|без скидки)\s*[:—-]?\s*$/i.test(before);
            const partBefore = /(?:оплата\s+частями|плат[её]ж(?:а|ей|и)?\s+по|в\s+сплит|в\s+рассрочк[а-я]*|рассрочк[а-я]*|в\s+кредит|ежемесячн|за\s+месяц|в\s+мес|частями\s+по)(?:\s|$|[:—-])/i.test(before);
            const multiplied = /\d{1,2}\s*[×xх*]\s*$/i.test(before);
            const partAfter = /^\s*(?:в\s+сплит|сплит|в\s+рассрочк[а-я]*|за\s+месяц|\/\s*мес|в\s+мес|ежемесячно)/i.test(after);
            // A WB business-account price is not the consumer Wallet price.
            const restOfLine=context.slice(m.index+m[0].length,context.indexOf('\n',m.index+m[0].length)<0?context.length:context.indexOf('\n',m.index+m[0].length));
            const business=/для\s+бизнеса|для\s+юр(?:идических)?\s*лиц/i.test(before+' '+restOfLine);
            return !business && !multiplied && !partAfter && (!partBefore || fullPriceCue);
        });
        const prices = upfront.map(m => Number(m[1].replace(/\D/g,'')))
            .filter(n => n >= 1 && n <= 50000000);
        // Product images may be lazy-loaded, protocol-relative or stored
        // in <picture> source/srcset rather than a populated <img src>.
        // Only inspect a node containing at most this one product, never
        // steal a neighbouring product's image from the whole grid.
        // Real storefronts frequently put the photo and title/price in
        // sibling branches of one tile. Start at the anchor and climb while
        // the ancestor contains no OTHER product. Stopping at the first
        // price-bearing node can otherwise miss every lazy-loaded WB image.
        // Never borrow a photo from a neighbouring card/grid.
        let imageRoot = tile || a;
        let scope = a;
        for (let depth = 0; scope && depth < 10; depth++, scope = scope.parentElement) {
            if (uniqueProducts(scope) > 1) break;
            if (scope.querySelector('img,picture source,[style*="background"]'))
                imageRoot = scope;
        }
        function safeImage(raw) {
            if (!raw || /^data:|^blob:/i.test(raw)) return '';
            try {
                const u = new URL(raw.startsWith('//') ? 'https:' + raw : raw,
                                  document.baseURI);
                return u.protocol === 'https:' ? u.href : '';
            } catch(e) { return ''; }
        }
        let imageUrl = '';
        const imageNodes = [
            ...(imageRoot?.querySelectorAll('img') || []),
            ...(imageRoot?.querySelectorAll('picture source') || [])
        ].slice(0, 15);
        for (const img of imageNodes) {
            const srcset = s => (s || '').split(',')[0].trim().split(/\s+/)[0];
            const possibilities = [
                img.getAttribute('data-src'),
                img.getAttribute('data-original'),
                img.getAttribute('data-lazy-src'),
                img.currentSrc,
                img.getAttribute('src'),
                srcset(img.getAttribute('srcset')),
                srcset(img.getAttribute('data-srcset'))
            ];
            for (const raw of possibilities) {
                imageUrl = safeImage(raw);
                if (imageUrl) break;
            }
            if (imageUrl) break;
        }
        if (!imageUrl && imageRoot) {
            const backgrounds = [imageRoot,
                ...imageRoot.querySelectorAll('[style*="background"]')].slice(0,15);
            for (const el of backgrounds) {
                const css = getComputedStyle(el).backgroundImage || '';
                const match = css.match(/url\(["']?([^"')]+)["']?\)/i);
                if (match) imageUrl = safeImage(match[1]);
                if (imageUrl) break;
            }
        }
        const date = context.match(/(?:сегодня|завтра|послезавтра|через\s*\d{1,2}\s*дн|\d{1,2}\s*(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря|янв\.?|фев\.?|мар\.?|апр\.?|июн\.?|июл\.?|авг\.?|сен\.?|окт\.?|нояб?\.?|дек\.?))/i);
        // Record the actual WB Wallet label from the same visible tile.
        // Do not infer a discount merely from the marketplace name.
        const priceCondition=/(^|\.)wildberries\.ru$/.test(location.hostname) &&
            /с\s+WB\s+кошельком/i.test(context) ? 'с WB Кошельком':'';
        const minPrice=prices.length?Math.min(...prices):0;
        const explicitPurchase=upfront.some(m=>{
            if(Number(m[1].replace(/\D/g,''))!==minPrice)return false;
            const before=context.slice(context.lastIndexOf('\n',m.index)+1,m.index);
            return /(?:цена(?: товара)?|стоимость(?: товара)?|итого|к оплате)\s*[:—-]?\s*$/i.test(before);
        });
        const record={url:a.href, title, context,
            price_condition:priceCondition,price_scope:explicitPurchase?'explicit_purchase':'',
            price:prices.length ? Math.min(...prices) : 0,
            image_url:/^https:\/\//i.test(imageUrl)?imageUrl:'',
            delivery_hint:date?date[0]:'',
            source:'dom'};
        records.set(key,record);
        remember(record);
        products.push(record);
    }
    const body = (document.body?.innerText || '').slice(0,120000);
    price.lastIndex = 0;
    const prices = [...body.matchAll(price)].map(m => Number(m[1].replace(/\D/g,'')))
        .filter(n => n >= 1 && n <= 50000000);
    const scroll = document.scrollingElement || document.documentElement;
    const controls=[];
    const nextLabel=/^(?:показать ещё|показать еще|загрузить ещё|загрузить еще|следующая(?: страница)?|далее|next|›|→)$/i;
    for(const el of document.querySelectorAll('a[href*="page="],a[rel="next"],nav a[href],a[aria-label],button,[role="button"]')){
        if(el.disabled||el.getAttribute('aria-disabled')==='true')continue;
        const paging=(el.tagName==='A'&&/[?&]page=\d+/.test(el.href||''))||el.rel==='next';
        // Thousands of cart/favorite buttons are unrelated to pagination.
        // textContent avoids forcing layout for them. The visible label is
        // still read for a possible next/load-more control.
        const rough=(el.textContent||'').replace(/\s+/g,' ').trim();
        const aria=(el.getAttribute('aria-label')||'').trim();
        if(!paging&&!nextLabel.test(rough)&&!nextLabel.test(aria)&&
                !/(?:показать|загрузить|следующая|далее|next|›|→)/i.test(rough))continue;
        const label=(el.innerText||aria).trim();
        if(paging||nextLabel.test(label)){
            controls.push({tag:el.tagName,url:el.href||'',label:label.slice(0,70)});
            if(controls.length>=100)break;
        }
    }
    const h1=[...document.querySelectorAll('h1')].map(el=>(el.innerText||'').trim())
        .find(t=>t.length>=8&&/[a-zа-яё]{3,}/i.test(t))?.slice(0,300)||'';
    const primaryImg=document.querySelector('meta[property="og:image"]')?.content||'';
    let primaryPrice=0;
    if(!searchScan){
    for(const node of document.querySelectorAll(
        '[itemprop="price"][content],meta[property="product:price:amount"],meta[property="og:price:amount"]')){
        const n=Number((node.content||'').replace(',', '.'));
        if(n>=1&&n<=50000000){primaryPrice=primaryPrice?Math.min(primaryPrice,n):n;}
    }
    for(const node of document.querySelectorAll('script[type="application/ld+json"]')){
        try{
            const input=JSON.parse(node.textContent||'null');
            const todo=[input];let checked=0;
            while(todo.length&&checked++<80){
                const item=todo.pop();
                if(Array.isArray(item)){todo.push(...item.slice(0,80));continue;}
                if(!item||typeof item!=='object')continue;
                if(item.offers)todo.push(item.offers);
                const type=String(item['@type']||'').toLowerCase();
                if(type==='offer'||type==='aggregateoffer'){
                    const n=Number(item.price||item.lowPrice);
                    if(n>=1&&n<=50000000)
                        primaryPrice=primaryPrice?Math.min(primaryPrice,n):n;
                }
                if(item['@graph'])todo.push(item['@graph']);
            }
        }catch(e){}
    }
    }
    // A WB product page is rendered by the client. Its actual purchase
    // price may not appear in JSON-LD or meta tags at all. Read only visible
    // final-price elements of the main product purchase block; never a
    // global minimum or the prices of recommendations.
    const wbDetail=/(^|\.)wildberries\.ru$/.test(location.hostname)
        && /\/catalog\/\d+\/detail/.test(location.pathname);
    let detailPriceSource='',detailText='',detailDelivery='',detailVisiblePrice=0,purchaseEvidence={};
    if(wbDetail){
        const visible=el=>!!el&&el.getClientRects().length>0&&
            getComputedStyle(el).visibility!=='hidden';
        const readPrice=el=>{
            if(!visible(el)||el.closest('del,s,[class*="old-price"],[class*="installment"],[class*="recommend"],[class*="carousel"]'))return 0;
            const t=(el.innerText||el.textContent||'').trim();
            if(/частями|рассроч|платеж|платёж|\/\s*мес|в\s+мес|×/i.test(t))return 0;
            if(!/^\d[\d\s\u00a0\u202f]*\s*(?:₽|руб\.?)?$/i.test(t))return 0;
            const n=Number(t.replace(/\D/g,''));
            return n>=1&&n<=50000000?n:0;
        };
        const roots=[...document.querySelectorAll(
            '.product-page__aside,.product-page__price-block,.product-page__buy-block,.product-page__order-block,.product-page__price,.product-page__right')].filter(visible);
        // The actual main price-block is accepted only on a detail page
        // with its own heading, outside linked recommendation cards.
        const blocks=[...document.querySelectorAll('.price-block')].filter(el=>
            visible(el)&&!el.closest('article,li,.product-card,[data-nm-id],[class*="recommend"],[class*="carousel"]'));
        const areas=roots.length?roots:blocks.length===1?blocks:[];
        if(h1){
            for(const root of areas){
                for(const el of root.querySelectorAll('.price-block__final-price,[data-testid="final-price"],[data-testid="product-price"],.price-block__price-new,[class*="price-block__final"],[class*="priceBlock"][class*="final"],[itemprop="price"]')){
                    const n=readPrice(el);
                    if(n){detailVisiblePrice=n;break;}
                }
                if(detailVisiblePrice)break;
            }
        }
        if(detailVisiblePrice){
            primaryPrice=detailVisiblePrice;
            detailPriceSource='wb_visible_buybox';
        }else{
            // A general meta/JSON-LD offer could refer to another variant.
            // Do not claim that it independently confirms WB checkout price.
            primaryPrice=0;
        }
        const about=[...document.querySelectorAll('.product-page__header,.product-page__characteristics,.product-page__description,.product-page__options,.product-page__details')].filter(visible);
        detailText=[h1,...about.map(el=>el.innerText||'')].join('\n').slice(0,6000);
        const deliveryText=areas.map(el=>el.innerText||'').join('\n');
        purchaseEvidence={roots:roots.length,blocks:blocks.length,areas:areas.length,
            visibleFinalPrice:detailVisiblePrice,hasHeading:!!h1,
            buyboxText:deliveryText.slice(0,500)};
        const delivery=deliveryText.match(/(?:сегодня|завтра|послезавтра|через\s*\d{1,2}\s*дн|\d{1,2}\s*(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря))/i);
        detailDelivery=delivery?delivery[0]:'';
    }
    const ymDetail=location.hostname==='market.yandex.ru' && /\/(?:card|product(?:--[^/]+)?)\//.test(location.pathname);
    if(ymDetail){
        // Metadata and JSON-LD elsewhere on the page may refer to another
        // product, variant or a partial payment. They cannot confirm a price.
        primaryPrice=0;
        const visible=el=>!!el&&el.getClientRects().length>0&&getComputedStyle(el).visibility!=='hidden';
        const excluded='article,[data-zone-name="recommendations"],[data-zone-name="product-snippet"],[data-auto="snippet"],[class*="carousel"],[class*="recommend"],[class*="installment"],[data-auto*="installment"],del,s';
        const roots=[...document.querySelectorAll('[data-zone-name="buybox"],[data-auto="buybox"],[data-auto="offer-buybox"],[data-zone-name="offerPurchase"]')].filter(el=>visible(el)&&!el.closest(excluded));
        const values=new Set();
        for(const root of roots){
            for(const el of root.querySelectorAll('[data-auto="price-value"],[data-auto="mainPrice"],[data-auto="offer-price"],[data-testid="final-price"],[itemprop="price"]')){
                if(!visible(el)||el.closest(excluded))continue;
                const text=(el.innerText||'').trim();
                if(!/^\d[\d\s\u00a0\u202f]*\s*(?:₽|руб\.?)?$/i.test(text))continue;
                const n=Number(text.replace(/\D/g,''));
                if(n>=1&&n<=50000000)values.add(n);
            }
        }
        if(h1&&values.size===1){primaryPrice=[...values][0];detailPriceSource='ym_visible_buybox';}
        purchaseEvidence={roots:roots.length,visibleFinalPrice:primaryPrice,hasHeading:!!h1,distinctVisiblePrices:values.size};
    }
    if(ymDetail && h1){
        const visible=el=>!!el&&el.getClientRects().length>0&&getComputedStyle(el).visibility!=='hidden';
        // Read delivery only from visible purchase/delivery widgets, never recommendations.
        const nodes=[...document.querySelectorAll('[data-zone-name="delivery"],[data-zone-name="deliveryInfo"],[data-zone-name="delivery-options"],[data-auto="delivery-info"],[data-auto="delivery-date"],[data-auto="deliveryBadge"],[data-auto="offer-delivery"],[data-zone-name="offerDelivery"]')].filter(el=>visible(el)&&!el.closest('[data-zone-name="recommendations"],[data-zone-name="product-snippet"],[data-auto="snippet"],[class*="carousel"]'));
        const dates=new Set();
        for(const el of nodes){
            const t=(el.innerText||'').trim();
            if(t.length>500||/с\s+\d{1,2}\s+|(?:\d{1,2})\s*[-–—]\s*\d{1,2}/i.test(t))continue;
            const m=t.match(/(?:послезавтра|сегодня|завтра|через\s+\d{1,2}\s+(?:дня|дней|день)|\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря))/i);
            if(m)dates.add(m[0].toLowerCase());
        }
        if(dates.size===1)detailDelivery=[...dates][0];
    }
    if(cache)cache.dirty=new WeakSet();
    return {title:document.title || '', heading:h1, primary_price:primaryPrice,
        primary_image:primaryImg,body,detail_price_source:detailPriceSource,
        detail_text:detailText,detail_delivery:detailDelivery,purchase_evidence:purchaseEvidence,
        products, product_anchor_count:productLinks.length, unchanged_anchors:unchangedAnchors, visible_prices:[...new Set(prices)].sort((a,b)=>a-b).slice(0,100),
        scroll_y:scroll.scrollTop, scroll_height:scroll.scrollHeight,
        viewport:window.innerHeight, controls};
}"""


def browser_proxy(market: str | None):
    """Optional per-store proxy for server-side Chromium.

    Credentials are read exclusively from the VPS environment and never sent
    to the Android client or inserted into browser diagnostics.
    Unconfigured stores keep their existing direct connection.
    """
    slug = {"Ozon": "OZON", "Wildberries": "WB",
            "Яндекс Маркет": "YM"}.get(market)
    if not slug:
        return None
    prefix = "MARKETRADAR_" + slug + "_PROXY"
    server = os.getenv(prefix + "_SERVER", "").strip()
    if not server:
        return None
    parsed = urlparse(server)
    if (parsed.scheme not in ("http", "https", "socks5") or
            not parsed.hostname or parsed.username or parsed.password or
            parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise ValueError("Неверный формат адреса браузерного прокси")
    proxy = {"server": server}
    username = os.getenv(prefix + "_USERNAME", "")
    password = os.getenv(prefix + "_PASSWORD", "")
    if username:
        proxy["username"] = username
        proxy["password"] = password
    elif password:
        raise ValueError("Для прокси задан пароль без имени пользователя")
    return proxy


def browser_cdp_url(market: str | None) -> str:
    """Select a secure remote Chromium for one storefront, if provisioned.

    Ozon can use a separate browser host/egress while WB and Yandex keep
    the existing Beget Chromium. Endpoint credentials stay in server env.
    An unconfigured market preserves the original shared CDP or local flow.
    """
    slug = {"Ozon": "OZON", "Wildberries": "WB",
            "Яндекс Маркет": "YM"}.get(market)
    dedicated = (os.getenv(f"MARKETRADAR_{slug}_CHROMIUM_CDP_URL", "").strip()
                 if slug else "")
    return dedicated or os.getenv("MARKETRADAR_CHROMIUM_CDP_URL", "").strip()


def merge_purchase_observation(old, new):
    """Keep price, delivery and payment condition from the same observation."""
    a,b=_amount(old.get("price")),_amount(new.get("price"))
    old_date,new_date=old.get("delivery_hint"),new.get("delivery_hint")
    # Prefer a complete observation. A cheaper price with no date is not
    # evidence of the other observation's delivery estimate.
    replace=bool(b and (not a or (bool(new_date),-b)>(bool(old_date),-a)))
    if replace:
        for field in ("price","delivery_hint","price_condition","price_scope","source"):
            old[field]=new.get(field,"")
    elif a and a==b:
        if not old_date and new_date:old["delivery_hint"]=new_date
        if new.get("price_condition") and not old.get("price_condition"):
            old["price_condition"]=new["price_condition"]
        if new.get("price_scope")=="explicit_purchase":old["price_scope"]="explicit_purchase"
    return old


def merge_identity_observation(old,new):
    """Merge only corroborating fields of the same linked product record."""
    prior=old.get("identity_metadata_source")
    incoming=new.get("identity_metadata_source")
    if prior=="conflicting_records" or incoming=="conflicting_records":
        old["identity_metadata_source"]="conflicting_records"
        return old
    if incoming!="product_record":return old
    names=("brand","manufacturer_model","category","pack_count","net_mass_g","net_volume_ml","compatible_models")
    def comparable(k,v):
        if k=="compatible_models":return sorted({str(s).strip().casefold() for s in v})
        return v.strip().casefold() if isinstance(v,str) else v
    if prior=="product_record" and any(old.get(k) and new.get(k) and comparable(k,old[k])!=comparable(k,new[k]) for k in names):
        old["identity_metadata_source"]="conflicting_records"
        return old
    for k in names:
        if new.get(k):old[k]=new[k]
    old["identity_metadata_source"]="product_record"
    return old


def merge_browser_and_public_evidence(fallback: dict, browser_records: dict) -> dict:
    """Retain observed Chromium cards when public HTML is used after a denial.

    A browser record must never be erased by a later HTTP failure. The merged
    result remains partial and cannot be advertised as a successful UI crawl.
    """
    if not browser_records:
        return fallback
    combined = {}
    for item in fallback.get("links", []):
        url = item.get("url", "")
        if url:
            combined[canonical(url)] = dict(item)
    for item in browser_records.values():
        url = item.get("url", "")
        if not url:
            continue
        key = canonical(url)
        previous = combined.get(key)
        if previous is None:
            combined[key] = dict(item)
            continue
        for field in ("title", "context", "image_url"):
            if not previous.get(field) and item.get(field):
                previous[field] = item[field]
        merge_purchase_observation(previous,item)
        merge_identity_observation(previous,item)
        if item.get("native_rank") is not None:previous["native_rank"]=item["native_rank"]
    records = sorted(combined.values(), key=lambda x: (
        not bool(x.get("price")), x.get("price") or 10**12, x["url"]))
    fallback["links"] = records
    fallback["coverage_complete"] = False
    fallback["state"] = "partial"
    audit = fallback.setdefault("audit", {})
    audit["chromium_preserved_products"] = len(browser_records)
    audit["merged_unique_products"] = len(records)
    audit["output_truncated_products"] = 0
    return fallback


def host_memory_bytes():
    try:
        with open("/proc/meminfo",encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):return int(line.split()[1])*1024
    except (OSError,ValueError,IndexError):pass
    return 0


def browser_parallelism():
    configured=max(1,min(int(os.getenv("CLOUD_BROWSER_PARALLEL","2")),3))
    override=os.getenv("CLOUD_RETAIL_BROWSER_PARALLEL")
    if override is not None:return max(1,min(int(override),3))
    host=host_memory_bytes()
    # Do not automatically overcommit the measured small VPS. The independent
    # first-party catalog and Ozon transports still run concurrently.
    if host and host<6*1024**3 and os.getenv("MARKETRADAR_OZON_MCP_URL","").strip():
        return 1
    if configured==1 and os.getenv("MARKETRADAR_OZON_MCP_URL","").strip():
        if host<6*1024**3:return configured
        for path in ("/sys/fs/cgroup/memory.max","/sys/fs/cgroup/memory/memory.limit_in_bytes"):
            try:
                with open(path) as f:limit=int(f.read().strip())
                if limit>=3*1024**3:return 2
                break
            except (OSError,ValueError):continue
    return configured


class CloudBrowser:
    """Limited parallel Chromium workers, full listing scans and evidence ledger."""
    _slots = asyncio.Semaphore(browser_parallelism())
    # Persistent Chromium refuses to launch two processes using one profile.
    # Serialize only searches sharing a storefront profile; other stores remain parallel.
    _profile_locks = {key: asyncio.Lock() for key in ("wb", "ozon", "ym", "diagnostic")}

    def __init__(self, market=None):
        self.playwright = self.browser = self.context = None
        self.acquired = False
        self.profile_lock = None
        self.profile_wait_seconds=0
        self.slot_wait_seconds=0
        self.display_process = None
        self.market = market
        self.headful = os.getenv("CLOUD_BROWSER_HEADFUL", "false").lower() in ("true","1","yes")
        self.persistent = os.getenv("CLOUD_BROWSER_PERSISTENT", "false").lower() in ("true","1","yes")

    async def fresh_display(self):
        """Recover a failed local X server without altering storefront networking."""
        executable=shutil.which("Xvfb")
        if not executable:
            raise RuntimeError("Xvfb unavailable")
        proc=await asyncio.create_subprocess_exec(
            executable,"-displayfd","1","-screen","0","1440x900x24","-nolisten","tcp",
            stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
        self.display_process=proc
        try:
            line=await asyncio.wait_for(proc.stdout.readline(),timeout=5)
            display=line.decode("ascii").strip()
            if not display.isdigit() or proc.returncode is not None:
                raise RuntimeError("Xvfb did not start")
            return {**os.environ,"DISPLAY":":"+display}
        except BaseException:
            await self.stop_display()
            raise

    async def stop_display(self):
        proc=self.display_process
        self.display_process=None
        if proc is not None and proc.returncode is None:
            try:proc.terminate()
            except ProcessLookupError:pass
            try:await asyncio.wait_for(proc.wait(),timeout=3)
            except asyncio.TimeoutError:
                try:proc.kill()
                except ProcessLookupError:pass
                await proc.wait()

    async def start(self):
        ok, reason = available()
        if not ok:
            raise RuntimeError(reason)
        try:
            if self.persistent and not browser_cdp_url(self.market):
                profile = {"Wildberries": "wb", "Ozon": "ozon",
                           "Яндекс Маркет": "ym"}.get(self.market, "diagnostic")
                lock = self._profile_locks[profile]
                started=time.monotonic()
                await lock.acquire()
                self.profile_wait_seconds=round(time.monotonic()-started,3)
                self.profile_lock = lock
            # Waiting for the same shop's profile must not occupy another shop's slot.
            started=time.monotonic()
            await self._slots.acquire()
            self.slot_wait_seconds=round(time.monotonic()-started,3)
            self.acquired = True
            from playwright.async_api import async_playwright
            self.playwright = await async_playwright().start()
            cdp = browser_cdp_url(self.market)
            if cdp:
                # A persistent Chromium worker may run in a network where
                # storefronts actually serve public pages. Endpoint credentials
                # are server-side secrets and are never logged or sent to mobile.
                if not (cdp.startswith("wss://") or
                        cdp.startswith("ws://127.0.0.1:") or
                        cdp.startswith("http://127.0.0.1:")):
                    raise RuntimeError("Удалённый Chromium должен использовать WSS")
                try:
                    self.browser = await self.playwright.chromium.connect_over_cdp(
                        cdp, timeout=30000)
                except Exception as exc:
                    # Remote browser URLs may contain API tokens. Playwright's
                    # exception text can echo the full endpoint; never expose
                    # those credentials in an API job or a CI artifact.
                    raise RuntimeError(
                        "Remote Chromium connection failed: " +
                        type(exc).__name__) from None
            elif self.persistent:
                # Preserve first-party storefront state on the VPS between
                # searches, as a normal installed browser does. One Chromium
                # process at a time is required for each profile directory.
                profile = {"Wildberries":"wb","Ozon":"ozon",
                           "Яндекс Маркет":"ym"}.get(self.market, "diagnostic")
                profile_dir = os.path.join(
                    os.getenv("CLOUD_BROWSER_PROFILE_DIR", "/app/data/browser-profiles"),profile)
                os.makedirs(profile_dir,mode=0o700,exist_ok=True)
                options=dict(locale="ru-RU", viewport={"width":1280,"height":900},
                             service_workers="allow",proxy=browser_proxy(self.market),
                             args=["--disable-dev-shm-usage"])
                try:
                    self.context=await self.playwright.chromium.launch_persistent_context(
                        profile_dir,headless=not self.headful,**options)
                except Exception as exc:
                    self.startup_failure=type(exc).__name__
                    # Restore the originally configured headed browser after
                    # a Docker restart leaves its shared X server unavailable.
                    if self.headful:
                        try:
                            env=await self.fresh_display()
                            self.context=await self.playwright.chromium.launch_persistent_context(
                                profile_dir,headless=False,env=env,timeout=12000,**options)
                            self.startup_mode="headed_private_display"
                        except Exception as second:
                            self.startup_failure+=","+type(second).__name__
                            await self.stop_display()
                    if self.context is None:
                        self.headful=False
                        try:
                            self.context=await self.playwright.chromium.launch_persistent_context(
                                profile_dir,headless=True,**options)
                            self.startup_mode="headless_persistent"
                        except Exception as second:
                            self.startup_failure+=","+type(second).__name__
                            self.browser=await self.playwright.chromium.launch(
                                headless=True,proxy=browser_proxy(self.market),
                                args=["--disable-dev-shm-usage"])
                            self.startup_mode="headless_isolated"
            else:
                try:
                    self.browser = await self.playwright.chromium.launch(
                        headless=not self.headful, proxy=browser_proxy(self.market),
                        args=["--disable-dev-shm-usage"])
                except Exception as exc:
                    if not self.headful:raise
                    self.startup_failure=type(exc).__name__
                    self.headful=False
                    self.browser=await self.playwright.chromium.launch(
                        headless=True,proxy=browser_proxy(self.market),
                        args=["--disable-dev-shm-usage"])
                    self.startup_mode="headless_isolated"
            if self.context is None:
                # Apply per-store network routing to remote CDP contexts too.
                # Previously proxy configuration only affected local launches,
                # leaving remote Chromium on its potentially blocked exit IP.
                context_options = {
                    "locale": "ru-RU",
                    "viewport": {"width": 1280, "height": 900},
                    "service_workers": "allow",
                }
                if cdp:
                    proxy = browser_proxy(self.market)
                    if proxy:
                        context_options["proxy"] = proxy
                self.context = await self.browser.new_context(**context_options)
        except BaseException:
            await self.close()
            raise

    async def close(self):
        try:
            # Close every layer even if a disconnected browser/context throws.
            # Otherwise a failed context close leaks the driver and browser.
            self.close_failures=[]
            for resource,method in ((self.context,"close"),(self.browser,"close"),(self.playwright,"stop")):
                if resource is None:continue
                try:
                    await asyncio.wait_for(getattr(resource,method)(),timeout=6)
                except Exception as exc:
                    self.close_failures.append(method+":"+type(exc).__name__)
        finally:
            try:
                await self.stop_display()
            finally:
                self.context = self.browser = self.playwright = None
            if self.profile_lock is not None:
                lock = self.profile_lock
                self.profile_lock = None
                if lock.locked():
                    lock.release()
            if self.acquired:
                self.acquired = False
                self._slots.release()

    async def snapshot(self, url: str) -> dict:
        if not host_allowed(url):
            raise ValueError("Недопустимый URL для облачного браузера")
        if not self.context:
            return {"state": "error", "url": url, "text": "", "links": []}
        search = "search" in urlparse(url).path.lower()
        if search:self.listing_effective_url=""
        target = sorted_search_url(url) if search else url
        use_shop_ui = (search and market_of(target) in ("Wildberries","Ozon","Яндекс Маркет")
                       and os.getenv("CLOUD_BROWSER_HUMAN_FLOW","true").lower()
                       in ("true","yes","1"))
        capturing_search = [not use_shop_ui]
        navigation = {}
        page = await self.context.new_page()
        ledger = {}
        raw_count = 0
        raw_dom_anchors=0
        unchanged_dom_anchors=0
        snapshot_seconds=0
        observer_seconds=0
        unchanged_observations=0
        observation_signatures={}
        network_count = 0
        visited_snapshots = 0
        blocked_http = []
        network_tasks = set()
        page_text = ""
        visual_prices = set()
        title = ""
        complete = False
        diagnostic = ""
        ssr_attempted = False
        last_snapshot = {}
        visited_pages = {target}
        page_count = 1
        load_more_count = 0
        max_scrolls = int(os.getenv("CLOUD_SEARCH_SCROLLS", "28")) if search else 0
        max_scrolls = min(80, max(0, max_scrolls))
        fast=hasattr(self,"fast_scrolls")
        if search and fast:
            max_scrolls=min(max_scrolls,max(0,int(self.fast_scrolls)))
        elif search and getattr(self,"deep_scan",False):
            max_scrolls=max(28,max_scrolls)
        page_budget=1 if fast else 6
        scroll_on_page=0
        limited_page=False
        # Full crawls end on exhausted pagination or demonstrated lack of progress.
        more_progress=None
        stalled_more=0
        wb_detail = not search and market_of(target) == "Wildberries" and is_product_link("Wildberries",target)

        def preserve(item):
            nonlocal raw_count,unchanged_observations
            raw_count += 1
            raw_url = item.get("url", "")
            if not is_product_link(market_of(target), raw_url):
                return
            key = canonical(raw_url)
            signature=tuple(str(item.get(k,"")) for k in ("source","title","context","brand","model","manufacturer_model","category","identity_metadata_source","pack_count","compatible_models","net_mass_g","net_volume_ml","price","delivery_hint","price_condition","price_scope","image_url"))
            observation_key=(key,item.get("source","unknown"))
            if observation_signatures.get(observation_key)==signature:
                unchanged_observations+=1
                return
            observation_signatures[observation_key]=signature
            existing = ledger.get(key)
            amount = _amount(item.get("price", 0))
            if existing is None:
                ledger[key] = {"url": key, "title": str(item.get("title",""))[:300],
                               "context": str(item.get("context",""))[:1800],
                               "brand": str(item.get("brand") or "")[:120], "model": str(item.get("model") or "")[:120],
                               "manufacturer_model": str(item.get("manufacturer_model") or "")[:120],
                               "category": str(item.get("category") or "")[:160],
                               "identity_metadata_source": item.get("identity_metadata_source",""),
                               "pack_count": item.get("pack_count"),
                               "compatible_models": item.get("compatible_models",[]),
                               "net_mass_g":item.get("net_mass_g"),"net_volume_ml":item.get("net_volume_ml"),
                               "price": amount, "source": item.get("source","unknown"),
                               "price_condition": str(item.get("price_condition",""))[:100],
                               "price_scope":item.get("price_scope",""),
                               "image_url": str(item.get("image_url",""))[:900],
                               "delivery_hint": str(item.get("delivery_hint",""))[:100]}
            else:
                for field in ("brand","model"):
                    if not existing.get(field) and item.get(field):existing[field]=str(item[field])[:120]
                merge_identity_observation(existing,item)
                new_title=str(item.get("title",""))[:300]
                def quality(s):
                    if not s.strip():
                        return -1000
                    if (re.search(r"₽|\bруб\b",s,re.I) or
                            re.search(r"^(цена с картой|сплит|пэй|купить|в корзину)",s,re.I)):
                        return -100
                    return min(200,len(s.strip()))
                if quality(new_title) > quality(existing["title"]):
                    existing["title"] = new_title
                if len(str(item.get("context",""))) > len(existing["context"]):
                    existing["context"] = str(item["context"])[:1800]
                if not existing.get("image_url") and item.get("image_url"):
                    existing["image_url"] = str(item["image_url"])[:900]
                merge_purchase_observation(existing,{**item,"price":amount})

        network_truncated = [0]
        network_parse_errors = [0]
        network_pending = [0]

        async def parse_response(response):
            nonlocal network_count
            try:
                if not capturing_search[0]:
                    return
                resource = response.request.resource_type
                if response.status in (403, 429, 498, 503) and (
                    resource == "document" or (market_of(response.url) == market_of(target)
                    and resource in ("xhr", "fetch") and
                    any(part in response.url.lower() for part in
                        ("search", "catalog", "products", "feed")))):
                    blocked_http.append(response.status)
                target_market = market_of(target)
                source_market = market_of(response.url)
                if target_market == "Wildberries" and source_market is None:
                    source_host = urlparse(response.url).hostname or ""
                    if source_host == "wb.ru" or source_host.endswith(".wb.ru"):
                        source_market = "Wildberries"
                if not search or source_market != target_market:
                    return
                if resource not in ("xhr", "fetch"):
                    return
                headers = response.headers
                if "json" not in headers.get("content-type","").lower():
                    return
                # Content-Length is often absent or reports the compressed transfer
                # size. Parse the response instead of silently dropping large feeds.
                # An incomplete traversal must be visible in the coverage audit.
                data = await response.json()
                found, visited = network_products(data, response.url, market=source_market)
                if visited >= 60000:
                    network_truncated[0] += 1
                network_count += len(found)
                for item in found:
                    preserve(item)
            except Exception:
                # Failed JSON decoding must invalidate completeness, not vanish.
                network_parse_errors[0] += 1

        def on_response(response):
            if not search or not capturing_search[0] or response.request.resource_type not in ("xhr","fetch"):
                return
            task = asyncio.create_task(parse_response(response))
            network_tasks.add(task)
            task.add_done_callback(network_tasks.discard)

        async def browser_evidence(fallback,response):
            # Public HTML may still contain real cards, but cannot pretend
            # that the shopper-style browser workflow actually succeeded.
            audit=fallback.setdefault("audit",{})
            audit["browser_headful"]=self.headful
            audit["browser_persistent"]=self.persistent
            audit["browser_navigation"]=dict(navigation)
            audit["browser_http_status"]=response.status if response else None
            try:
                audit["browser_page_title"]=(await page.title())[:120]
            except Exception:
                audit["browser_page_title"]=""
            audit["browser_page_path"]=urlparse(page.url).path[:180]
            audit["sort_ui_confirmed"]=bool(navigation.get("sort_ui_selected"))
            return fallback

        native_result_urls=set()
        async def capture_native_results(native_page):
            # Preserve the normal search results before the price sort.
            if not host_allowed(native_page.url) or market_of(native_page.url)!=market_of(target):
                return
            try:
                raw=await native_page.evaluate(_DOM_SNAPSHOT,True)
                if any(w in str(raw.get("body","")).lower() for w in BLOCK_WORDS):
                    return
                sort_params=dict(parse_qsl(urlparse(native_page.url).query))
                native_order=not any(sort_params.get(k) in ("aprice","priceup","price") for k in ("how","sort","sorting"))
                for item in raw.get("products",[]):
                    preserve(item)
                    key=canonical(str(item.get("url") or ""))
                    if key not in ledger:continue
                    if native_order and key not in native_result_urls:
                        ledger[key]["native_rank"]=len(native_result_urls)
                        native_result_urls.add(key)
                if search and getattr(self,"listing_observer",None) and ledger:
                    self.listing_effective_url=native_page.url
                    self.listing_observer(list(ledger.values()),False)
            except Exception:
                pass

        page.on("response", on_response)
        try:
            if use_shop_ui:
                from .human_navigation import open_search_via_ui
                import inspect
                navigation_kwargs={"on_search_start":lambda:capturing_search.__setitem__(0,True)}
                if "on_native_results" in inspect.signature(open_search_via_ui).parameters:
                    navigation_kwargs["on_native_results"]=capture_native_results
                response,navigation = await open_search_via_ui(
                    page,market_of(target),target,**navigation_kwargs)
                if search and not native_result_urls:
                    await capture_native_results(page)
            else:
                response = await page.goto(target, wait_until="domcontentloaded", timeout=35000)
            if (search and response
                    and response.status in (403,429,498,503)):
                # Try the ordinary public search in Chromium BEFORE SSR.
                # Some storefronts reject price-sort query parameters while
                # serving the unsorted listing. SSR must not preempt this
                # browser recovery path merely because HTML is available.
                blocked_sorted_response = response
                if (market_of(target) in ("Wildberries", "Ozon")
                        and url != target):
                    try:
                        plain = await page.goto(
                            url, wait_until="domcontentloaded", timeout=22000)
                        navigation["plain_search_fallback"] = True
                        navigation["plain_search_http_status"] = (
                            plain.status if plain else None)
                        if plain:
                            response = plain
                    except Exception as exc:
                        navigation["plain_search_error"] = type(exc).__name__
                if not response or response.status in (403,429,498,503):
                    ssr_attempted = True
                    from .public_html import fetch_public_search_html
                    fallback = await self.public_catalog_fallback(target) if getattr(self,"public_catalog_fallback",None) else await asyncio.to_thread(fetch_public_search_html,target)
                    if fallback:
                        if network_tasks:
                            _, pending = await asyncio.wait(network_tasks, timeout=4)
                            network_pending[0] = len(pending)
                        return await browser_evidence(
                            merge_browser_and_public_evidence(fallback, ledger),
                            blocked_sorted_response)
            await page.wait_for_timeout(1800)
            if not host_allowed(page.url) or market_of(page.url) != market_of(url):
                return {"state": "error", "url": url, "title": "", "text": "",
                        "links": [], "diagnostic": "Недопустимый редирект"}
            unchanged = 0
            previous = (-1, -1, -1)
            exhausted_products=None
            at_end_unchanged=0
            while True:
                try:
                    started=time.monotonic()
                    snapshot = await page.evaluate(_DOM_SNAPSHOT,search)
                    snapshot_seconds+=time.monotonic()-started
                except Exception as e:
                    diagnostic = type(e).__name__
                    break
                last_snapshot = snapshot
                visited_snapshots += 1
                title = snapshot.get("title", "")
                if not page_text or len(snapshot.get("body","")) > len(page_text):
                    page_text = snapshot.get("body","")
                visual_prices.update(snapshot.get("visible_prices", []))
                raw_dom_anchors+=snapshot.get("product_anchor_count",len(snapshot.get("products",[])))
                unchanged_dom_anchors+=snapshot.get("unchanged_anchors",0)
                for product in snapshot.get("products", []):
                    preserve(product)
                # Optional consumer of the live listing ledger. The caller
                # can finish an automatic bounded comparison early; explicit
                # deep search and Ozon do not install this callback.
                observer=getattr(self,"listing_observer",None)
                if search and observer and not blocked_http and not any(w in page_text.lower() for w in BLOCK_WORDS):
                    started=time.monotonic()
                    self.listing_effective_url=page.url
                    stop=observer(list(ledger.values()),bool(navigation.get("sort_ui_selected")))
                    observer_seconds+=time.monotonic()-started
                    if stop:
                        diagnostic="Завершён этап получения выдачи; охват неполный"
                        break
                # Dynamic banners, countdowns and ads can change body text
                # or document height forever. Track unique cards and actual
                # forward scrolling instead of unrelated text length.
                progress = (len(ledger), int(snapshot.get("scroll_y", 0))//50,
                            int(snapshot.get("viewport",0)))
                if progress == previous:
                    unchanged += 1
                else:
                    unchanged = 0
                previous = progress
                if not search:
                    retail_detail = wb_detail or (market_of(target) == "Яндекс Маркет" and is_product_link("Яндекс Маркет",target))
                    if retail_detail and not blocked_http:
                        # Product identity, price and delivery often hydrate separately.
                        # Do not stop on the first rendered price or on metadata alone.
                        # Do not reload or interact with access challenges.
                        for _ in range(12):
                            if (last_snapshot.get("heading") and last_snapshot.get("primary_price")
                                    and last_snapshot.get("detail_delivery")):
                                break
                            if any(word in page_text.lower() for word in BLOCK_WORDS):
                                break
                            await page.wait_for_timeout(650)
                            later = await page.evaluate(_DOM_SNAPSHOT)
                            last_snapshot = later
                            title = later.get("title","")
                            page_text = later.get("body","")
                            visited_snapshots += 1
                    complete = True
                    break
                if blocked_http or any(w in page_text.lower() for w in BLOCK_WORDS):
                    diagnostic="Магазин ограничил доступ к выдаче"
                    break
                at_end = snapshot.get("scroll_y",0) + snapshot.get("viewport",0) >= \
                    snapshot.get("scroll_height",0) - 100
                if at_end:
                    at_end_unchanged=at_end_unchanged+1 if exhausted_products==len(ledger) else 0
                    exhausted_products=len(ledger)
                else:
                    at_end_unchanged=0
                    exhausted_products=None
                page_limit=fast and scroll_on_page>=max_scrolls
                if unchanged>=4 or (at_end and at_end_unchanged>=2) or page_limit:
                    controls=snapshot.get("controls",[])
                    next_url=next_listing_page(page.url,controls,visited_pages)
                    if next_url and (not fast or page_count<page_budget):
                        if page_limit and not (at_end and unchanged>=2):limited_page=True
                        visited_pages.add(next_url)
                        page_count+=1
                        await page.goto(next_url,wait_until="domcontentloaded",timeout=25000)
                        await page.wait_for_timeout(1200)
                        unchanged=0
                        previous=(-1,-1,-1)
                        exhausted_products=None
                        at_end_unchanged=0
                        scroll_on_page=0
                        continue
                    if page_limit:
                        diagnostic="Достигнут предел прокруток страницы"
                        break
                    more = next((x for x in controls if x.get("tag") in ("BUTTON", "DIV")
                                 and "ещ" in x.get("label","").lower()), None)
                    if more:
                        # Dynamic ad heights must not reset a failed load-more attempt.
                        current=(len(ledger),str(more.get("label","")))
                        stalled_more=stalled_more+1 if current==more_progress else 0
                        more_progress=current
                        if stalled_more>=2:
                            diagnostic="Дополнительная выдача не загружается"
                            break
                        label = more["label"]
                        clicked = await page.evaluate("""label => {
                            for(const el of document.querySelectorAll('button,[role="button"]')){
                                if((el.innerText||'').trim()===label){el.click();return true;}
                            }
                            return false;
                        }""", label)
                        if clicked:
                            load_more_count += 1
                            unchanged = 0
                            previous = (-1, -1, -1)
                            exhausted_products=None
                            at_end_unchanged=0
                            await page.wait_for_timeout(950)
                            continue
                    complete = at_end and not bool(next_url or more or limited_page)
                    if not complete:
                        diagnostic = "Дополнительные страницы выдачи не завершены"
                    break
                # Scroll like a desktop shopper. Some storefronts use nested
                # virtualized grids, so retain a DOM fallback only when the
                # viewport and loaded product list stop advancing.
                scroll_on_page+=1
                await page.mouse.move(960, 710)
                await page.mouse.wheel(0, 780)
                await page.wait_for_timeout(500)
                if unchanged >= 1:
                    await page.evaluate("""() => {
                    const doc=document.scrollingElement||document.documentElement;
                    let scrollTarget=doc;
                    for(const el of document.querySelectorAll('main,[class*="scroll"],[data-scroll]')){
                        if(el.scrollHeight>el.clientHeight+350&&el.clientHeight>300 &&
                            /auto|scroll/.test(getComputedStyle(el).overflowY)){
                            if(el.scrollHeight-el.clientHeight>scrollTarget.scrollHeight-scrollTarget.clientHeight)
                                scrollTarget=el;
                        }
                    }
                    scrollTarget.scrollBy(0,Math.max(700,window.innerHeight*0.85));
                    }""")
                    await page.wait_for_timeout(250)
            # Reconcile the entire currently loaded document once on normal
            # completion. Delta caching is an optimization, not a coverage rule.
            if search and not blocked_http and not any(w in page_text.lower() for w in BLOCK_WORDS):
                try:
                    started=time.monotonic()
                    final_snapshot=await page.evaluate(_DOM_SNAPSHOT,"full_search")
                    snapshot_seconds+=time.monotonic()-started
                    for product in final_snapshot.get("products",[]):preserve(product)
                    if getattr(self,"listing_observer",None):
                        started=time.monotonic()
                        self.listing_effective_url=page.url
                        self.listing_observer(list(ledger.values()),bool(navigation.get("sort_ui_selected")))
                        observer_seconds+=time.monotonic()-started
                except Exception:
                    complete=False
            if network_tasks:
                _, pending = await asyncio.wait(network_tasks, timeout=4)
                network_pending[0] = len(pending)
            all_products = list(ledger.values())
            blocked = ((bool(blocked_http) and not all_products) or
                any(t in page_text.lower() for t in BLOCK_WORDS))
            # HTTP 200 can be a challenge shell or an empty hydrated grid.
            # Treat zero observed product links as missing browser evidence,
            # and try public SSR without claiming Chromium search succeeded.
            empty_search = bool(search and not all_products)
            if empty_search and not diagnostic:
                diagnostic = "Chromium returned no product cards (HTTP status alone is insufficient)"
            if (blocked or empty_search) and search and not ssr_attempted:
                ssr_attempted = True
                from .public_html import fetch_public_search_html
                fallback = await self.public_catalog_fallback(target) if getattr(self,"public_catalog_fallback",None) else await asyncio.to_thread(fetch_public_search_html,target)
                if fallback:
                    if network_tasks:
                        _, pending = await asyncio.wait(network_tasks, timeout=4)
                        network_pending[0] = len(pending)
                    return await browser_evidence(
                        merge_browser_and_public_evidence(fallback, ledger),
                        response)
            all_products.sort(key=lambda c:(c["price"] <= 0,
                                      c["price"] if c["price"] else 10**12,c["url"]))
            links = all_products
            seen_prices = {v["price"] for v in links if v["price"]}
            orphans = sorted(p for p in visual_prices if p not in seen_prices)[:20]
            identity={}
            if not search and not blocked and last_snapshot.get("heading"):
                try:
                    documents=await page.evaluate("""() => [...document.querySelectorAll('script[type="application/ld+json"]')].slice(0,40).map(x=>(x.textContent||'').slice(0,500001))""")
                    identity=detail_identity_record(page.url,last_snapshot["heading"],documents)
                except Exception:
                    pass
            return {
                **identity,
                "state": "blocked" if blocked else ("partial" if empty_search else "ok"),
                "url": page.url, "title": title[:250],
                "heading": str(last_snapshot.get("heading",""))[:300],
                "primary_price": _amount(last_snapshot.get("primary_price",0)),
                "primary_image": str(last_snapshot.get("primary_image",""))[:900],
                "detail_price_source": last_snapshot.get("detail_price_source",""),
                "detail_text": str(last_snapshot.get("detail_text",""))[:6000],
                "detail_delivery": str(last_snapshot.get("detail_delivery",""))[:100],
                "purchase_evidence": last_snapshot.get("purchase_evidence",{}),
                "text": page_text[:60000],
                "links": links,
                "price_fragments": [str(n)+" ₽" for n in sorted(visual_prices)[:70]],
                "diagnostic": diagnostic,
                "coverage_complete": bool(complete and not blocked
                                          and (not search or bool(links))
                                          and not navigation.get("plain_search_fallback")
                                          and (not use_shop_ui or navigation.get("sort_ui_selected"))
                                           and not network_truncated[0]
                                          and not network_parse_errors[0]
                                          and not network_pending[0]
                                          ),
                "audit": {
                    "raw_seen": raw_count, "unique_products": len(ledger),
                    "raw_dom_anchors":raw_dom_anchors,
                    "unchanged_dom_anchors":unchanged_dom_anchors,
                    "snapshot_seconds":round(snapshot_seconds,3),
                    "listing_observer_seconds":round(observer_seconds,3),
                    "browser_slot_wait_seconds":self.slot_wait_seconds,
                    "browser_profile_wait_seconds":self.profile_wait_seconds,
                    "browser_parallelism":browser_parallelism(),
                    "unchanged_observations_skipped":unchanged_observations,
                    "network_products": network_count,
                     "network_truncated_responses": network_truncated[0],
                    "network_parse_errors": network_parse_errors[0],
                    "network_pending_responses": network_pending[0],
                    "output_truncated_products": 0,
                    "dom_snapshots": visited_snapshots, "pages": page_count,
                    "load_more_clicks": load_more_count,
                    "page_scroll_limited":limited_page,
                    "priced_products": sum(x["price"] > 0 for x in links),
                    "unlinked_low_prices": orphans,
                    "native_search_observed": len(native_result_urls),
                    "sort_requested": bool(search),
                    "sort_ui_confirmed": bool(navigation.get("sort_ui_selected")),
                    "plain_search_fallback": bool(navigation.get("plain_search_fallback")),
                    "http_status": response.status if response else None,
                    # Explicit provenance for live acceptance: this ledger is
                    # populated by Chromium DOM and network responses, not SSR.
                    "source": "chromium",
                    "browser_http_status": response.status if response else None,
                    "blocked_statuses": blocked_http[:5],
                    "browser_headful": self.headful,
                    "browser_persistent": self.persistent,
                    "navigation": navigation,
                },
            }
        except Exception as exc:
            # A failed page turn, navigation or DOM evaluation must not discard
            # product evidence already captured from earlier pages or JSON feeds.
            # Keep the failure visible and never claim full search coverage.
            if network_tasks:
                _, pending = await asyncio.wait(network_tasks, timeout=2)
                network_pending[0] = len(pending)
            preserved = sorted(
                ledger.values(),
                key=lambda item: (
                    not bool(item.get("price")),
                    item.get("price") or 10**12,
                    item["url"],
                ),
            )
            return {
                "state": "timeout" if "Timeout" in type(exc).__name__ else "error",
                "url": page.url, "title": title, "text": page_text[:60000],
                "links": preserved,
                "diagnostic": type(exc).__name__ + ": " + str(exc)[:250],
                "coverage_complete": False,
                "audit": {
                    "failure_stage": "browser_snapshot",
                    "failure_code": browser_failure_code(exc),
                    "raw_seen": raw_count,
                    "unique_products": len(ledger),
                    "network_products": network_count,
                    "network_truncated_responses": network_truncated[0],
                    "network_parse_errors": network_parse_errors[0],
                    "network_pending_responses": network_pending[0],
                    "output_truncated_products": 0,
                    "dom_snapshots": visited_snapshots,
                    "pages": page_count,
                    "blocked_statuses": blocked_http[:5],
                    "navigation": navigation,
                },
            }
        finally:
            page.remove_listener("response", on_response)
            pending=list(network_tasks)
            for task in pending:
                if not task.done():
                    task.cancel()
            if pending:await asyncio.gather(*pending,return_exceptions=True)
            await page.close()
