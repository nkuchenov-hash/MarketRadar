"""Bounded shopper search: first-party listing evidence first, shortlist verification second.

No synthetic protected API calls. Failed or ambiguous offers never become
confirmed prices. This opt-in adapter keeps Ozon's independent worker intact.
"""
from __future__ import annotations
import asyncio
from datetime import datetime, date
from statistics import median
import re
import time
from urllib.parse import quote, urlsplit, urlunsplit, parse_qsl, urlencode
from zoneinfo import ZoneInfo
from .core import MARKETS, is_product_link, normalize, canonical
from .cloud_browser import CloudBrowser, sorted_search_url, merge_identity_observation, merge_purchase_observation
from .public_html import fetch_public_search_html

MONTHS = ("января","февраля","марта","апреля","мая","июня","июля","августа","сентября","октября","ноября","декабря")
SHORT = ("янв","фев","мар","апр","мая","июн","июл","авг","сен","окт","ноя","дек")

def days(label, today=None):
    today = today or datetime.now(ZoneInfo("Europe/Moscow")).date()
    value = str(label or "").strip().lower().rstrip(".")
    if value in ("сегодня","завтра","послезавтра"):
        return ("сегодня","завтра","послезавтра").index(value)
    if m := re.fullmatch(r"через\s+(\d{1,2})\s+д(?:ень|ня|ней|н\.?)",value):
        return int(m[1])
    m = re.fullmatch(r"(\d{1,2})\s+([а-яё]+)",value)
    if not m:return None
    month = next((i+1 for i,n in enumerate(MONTHS) if m[2]==n or m[2]==SHORT[i] or (i==10 and m[2]=="нояб")),None)
    if month is None:return None
    try:
        target=date(today.year+(today.month==12 and month==1),month,int(m[1]))
        delta=(target-today).days
        return delta if delta>=0 else None
    except ValueError:return None

def amount(v):
    return int(v) if isinstance(v,(int,float)) and not isinstance(v,bool) and 1<=v<=50_000_000 else 0

def purchase_metadata(card):
    fields=("brand","manufacturer_model","category")
    data={k:str(card.get(k) or "")[:160] for k in fields}
    data["identity_metadata_source"]=card.get("identity_metadata_source","")
    count=card.get("pack_count")
    data["pack_count"]=count if type(count) is int and 0<count<=100000 else None
    for field in ("net_mass_g","net_volume_ml"):
        v=card.get(field)
        data[field]=v if data["identity_metadata_source"]=="product_record" and type(v) in (float,int) and 0<v<=1e9 else None
    targets=card.get("compatible_models")
    data["compatible_models"]=[v[:160] for v in targets[:30] if isinstance(v,str)] if isinstance(targets,list) else []
    return data


_ITEM_CONDITION_PATTERNS={
    "markdown":r"\b(?:уцен\w*|уц|markdown)\b",
    "used":r"\b(?:б у|бывш\w* в употреблен\w*|подержан\w*|used|pre owned)\b",
    "refurbished":r"\b(?:восстановлен\w*|refurbished|renewed|reconditioned)\b",
    "display":r"\b(?:витрин\w* образец|выставочн\w* образец|open box|display unit)\b",
}

def item_condition_labels(title):
    """Explicit sale condition, not a coupon or a lower observed price."""
    text=normalize(title)
    text=re.sub(r"\b(?:не|без|not)\s+(?:уцен\w*|восстановлен\w*|б у|used|refurbished|open box)\b"," ",text)
    return {kind for kind,pattern in _ITEM_CONDITION_PATTERNS.items() if re.search(pattern,text)}

def item_condition_conflict(query,title):
    return bool(item_condition_labels(title)-item_condition_labels(query))


def explicit_feature_identity(query,card):
    """Use a positive relation on the same product, not incidental mention.

    The primary sold object and all independent model/measurement constraints
    must remain in the heading. Only missing relation targets can be supplied.
    """
    from .mobile_cloud import (retail_terms,lexical_missing,grammatical_equivalent,
        retail_identity_evidence,comparison_kind,sold_object_relation_conflict)
    title=str(card.get("title",""))
    context=str(card.get("context",""))
    if retail_identity_evidence(query,title)!="unknown" or comparison_kind(query)!="selection":return False
    if typed_identity_conflict(query,card) or sold_object_relation_conflict(query,title):return False
    # Keep explicit "for" targets distinct from features.
    relation=re.search(r"\b(?:совместим\w* с|работает с|compatible with|supports|с|со|with)\s+(.+)$",normalize(query))
    if not relation:return False
    primary=retail_terms(normalize(query)[:relation.start()],query=True)
    related=retail_terms(relation.group(1),query=True)
    terms=retail_terms(title)
    if not primary or lexical_missing(primary,terms):return False
    missing=lexical_missing(related,terms)
    if not missing or any(any(c.isdigit() for c in w) for w in missing):return False
    specs={**physical_specs(query),**general_specs(query)}
    actual={**physical_specs(title),**general_specs(title)}
    if any(not v.issubset(actual.get(k,set())) for k,v in specs.items()):return False
    if not capacities(query).issubset(capacities(title)):return False
    if not explicit_pack_counts(query).issubset(explicit_pack_counts(title)):return False
    # Work with clause boundaries from raw text rather than a flattened
    # context that can attach a statement about one product to another.
    inclusion=relation.group(0).split()[0] in ("с","со","with")
    for clause in re.split(r"[\n\r;.!?]+",context):
        s=normalize(clause)
        if re.search(r"\b(?:не|нет|без|not|no|without)\b",s):continue
        if re.search(r"\b(?:опционально|отдельно|дополнительно|optional|sold separately)\b",s):continue
        # "With a module" is not "compatible with a module". A bare
        # inclusion request needs explicit presence, not compatibility.
        pattern=(r"(?:встроен\w*|оснащен\w*|оборудован\w*|в комплекте|включает|includes|built in|equipped with)\s+(.+)" if inclusion else
                 r"(?:работает с|совместим\w* с|поддерживает|поддержка|compatible with|supports)\s+(.+)")
        positive=re.fullmatch(pattern,s)
        if not positive:continue
        evidence=retail_terms(positive.group(1))
        if evidence and not lexical_missing(missing,evidence) and not lexical_missing(evidence,related):
            return True
    return False


def eligible_for_inspection(query,card):
    """Native relevance is permission to inspect, never proof of a match."""
    from .mobile_cloud import (retail_discovery_candidate,retail_identity_evidence,
        retail_card_match,metadata_retrieval_score,semantic_identity)
    title=str(card.get("title",""))
    if typed_identity_conflict(query,card) or retail_identity_evidence(query,title)=="conflict":return False
    if semantic_identity._explicit_conflict(query,str(card.get("context",""))):return False
    if retail_card_match(query,card) or retail_discovery_candidate(query,title):return True
    rank=card.get("native_rank")
    return ((type(rank) is int and rank>=0 and card.get("source") in ("dom","network","public_ssr"))
            or metadata_retrieval_score(query,card)>0)


def typed_identity_conflict(query,card):
    """Reject explicit manufacturer-code contradictions, not absent metadata."""
    from .mobile_cloud import retail_token_sequence,selection_model_code,retail_identity_evidence,retail_terms
    source=card.get("identity_metadata_source")
    if source=="conflicting_records":return True
    if source!="product_record":return False
    if explicit_substitute(query,card):return True
    requested=selection_model_code(query)
    observed=selection_model_code(str(card.get("manufacturer_model") or ""))
    if requested and observed and retail_token_sequence(requested)!=retail_token_sequence(observed):
        return True
    return False


def orthographic_key(value):
    """Deterministic cross-script transliteration; no pronunciation guesses."""
    # Latin and Cyrillic written forms only. Never remove vowels or collapse
    # arbitrary sound-alike names. The key is usable only with typed evidence.
    table={"а":"a","б":"b","в":"v","г":"g","д":"d","е":"e","ё":"yo","ж":"zh",
           "з":"z","и":"i","й":"y","к":"k","л":"l","м":"m","н":"n","о":"o",
           "п":"p","р":"r","с":"s","т":"t","у":"u","ф":"f","х":"kh","ц":"ts",
           "ч":"ch","ш":"sh","щ":"shch","ы":"y","э":"e","ю":"yu","я":"ya"}
    value=str(value or "").casefold()
    if not re.fullmatch(r"[a-zа-яё]+",value):return ""
    if re.search(r"[ъь]",value):return ""
    if re.fullmatch(r"[a-z]+",value):return value.replace("x","ks")
    if not re.fullmatch(r"[а-яё]+",value):return ""
    return "".join(table.get(c,c) for c in value)


def typed_script_identity(query,card):
    """Resolve a transliterated typed manufacturer with independent model evidence.

    Transliteration of a brand is not a synonym for the product category.
    The original model and every other requested constraint must still match.
    """
    from .mobile_cloud import retail_token_sequence,retail_terms,lexical_missing,retail_identity_evidence,retail_card_match,selection_model_code,sold_object_relation_conflict
    if card.get("identity_metadata_source")!="product_record":return False
    if typed_identity_conflict(query,card):return False
    title=str(card.get("title",""))
    if retail_identity_evidence(query,title)!="unknown":return False
    brand=str(card.get("brand") or "").strip()
    model=str(card.get("manufacturer_model") or "").strip()
    category=str(card.get("category") or "").strip()
    bt=retail_token_sequence(brand)
    if not (1<=len(bt)<=4) or not model or not category:return False
    # Numeric model is an independent anchor; a brand alone is insufficient.
    if not any(w.isdecimal() for w in retail_token_sequence(model)):return False
    if retail_identity_evidence(model,title)!="match":return False
    if lexical_missing(retail_terms(category),retail_terms(title)):return False
    if sold_object_relation_conflict(model,title):return False
    parts=list(re.finditer(r"[^\W_]+",query))
    alternatives=[]
    for i in range(len(parts)-len(bt)+1):
        segment=parts[i:i+len(bt)]
        words=[p.group().casefold() for p in segment]
        if words==bt:continue
        if not any(bool(re.search(r"[а-яё]",a))!=bool(re.search(r"[а-яё]",b)) for a,b in zip(words,bt)):continue
        if not all(orthographic_key(a) and orthographic_key(a)==orthographic_key(b) for a,b in zip(words,bt)):continue
        candidate=query[:segment[0].start()]+brand+query[segment[-1].end():]
        if retail_identity_evidence(candidate,title+" "+brand)=="match" and retail_terms(model,query=True).issubset(retail_terms(candidate,query=True)):
            alternatives.append(candidate)
    if len(set(alternatives))!=1:return False
    # The normalized title must pass ordinary identity checks with the
    # observed brand spelling, not a bypass around explicit conflicts.
    return retail_card_match(alternatives[0],card)


def typed_category_identity(query,card):
    """Supply an omitted sold-object name from its own typed category.

    A broad category or a related-product description is not identity.
    Require the complete requested model in both query and heading, a
    single explicit category, and every remaining buyer constraint.
    """
    from .mobile_cloud import (retail_terms,retail_token_sequence,lexical_missing,
        retail_identity_evidence,sold_object_relation_conflict,selection_model_code)
    if card.get("identity_metadata_source")!="product_record" or typed_identity_conflict(query,card):return False
    title=str(card.get("title",""))
    if retail_identity_evidence(query,title)!="unknown":return False
    model=str(card.get("manufacturer_model") or "").strip()
    brand=str(card.get("brand") or "").strip()
    category=str(card.get("category") or "").strip()
    if not model or not brand or not category:return False
    if len(model)>100 or len(brand)>80 or len(category)>80:return False
    if re.search(r"[/>,;&|]|\b(?:и|или|для|прочее|разное|and|or|for|other)\b",category,re.I):return False
    if re.search(r"\b(?:для|for|compatible with|совместим\w* с)\b",normalize(title)):return False
    q=retail_terms(query,query=True); t=retail_terms(title)
    md=retail_terms(model,query=True); bt=retail_terms(brand,query=True)
    ct=retail_terms(category,query=True)
    if not md or not ct or not bt or md & (ct|bt):return False
    if len(ct)>4 or not any(len(w)>=4 and not w.isdecimal() for w in md):return False
    # Require exact model spelling (not a phonetic approximation), plus
    # a real manufacturer in the heading, not a seller SKU.
    seq=retail_token_sequence(model)
    def contains(text):
        tokens=retail_token_sequence(text)
        return bool(seq and any(tokens[i:i+len(seq)]==seq for i in range(len(tokens)-len(seq)+1)))
    if not contains(query) or not contains(title) or not bt.issubset(t):return False
    if sold_object_relation_conflict(model,title):return False
    if retail_identity_evidence(model,title)!="match":return False
    missing=lexical_missing(q,t)
    if not missing or lexical_missing(missing,ct):return False
    # Category must be requested, not merely a parent that shares a word.
    if lexical_missing(ct,q):return False
    # All explicit numerical/quantity constraints must come from the title.
    required={**physical_specs(query),**general_specs(query)}
    actual={**physical_specs(title),**general_specs(title)}
    if any(not v.issubset(actual.get(k,set())) for k,v in required.items()):return False
    if not capacities(query).issubset(capacities(title)):return False
    if not explicit_pack_counts(query).issubset(explicit_pack_counts(title)):return False
    return retail_identity_evidence(query,title+" "+category)=="match"


def explicit_substitute(query,card):
    """A different typed manufacturer explicitly declares the requested target.

    This is not yet a compatible-product verdict: the sold category must
    also agree with an original product. Never use such a row as its price.
    """
    from .mobile_cloud import retail_terms
    if card.get("identity_metadata_source")!="product_record":return False
    brand=retail_terms(str(card.get("brand") or ""))
    q=retail_terms(query,query=True)
    targets=card.get("compatible_models")
    if not brand or brand.issubset(q) or not isinstance(targets,list):return False
    return any(len(t:=retail_terms(value,query=True))>=2 and t.issubset(q) and not brand.issubset(t)
               for value in targets if isinstance(value,str))


def retain_comparison_candidate(job,shop,card,query,*,verified_detail=False):
    from .mobile_cloud import retail_identity_evidence
    title=str(card.get("title") or card.get("name") or "")
    if typed_identity_conflict(query,card) or retail_identity_evidence(query,title)=="unknown":
        retain_unresolved(job,shop,card,verified_detail=verified_detail)


def observation_condition(shop,card):
    explicit=str(card.get("price_condition") or card.get("condition") or "")[:100]
    if explicit:return explicit
    regular=card.get("regular")
    if type(regular) in (float,int) and regular>amount(card.get("price")):
        return "Цена с Ozon Картой" if shop=="ozon" else "Условия цены уточняются"
    return ""


def observe_catalog_card(job,shop,card,*,detail=False):
    """Retain independently observed storefront cards for human inspection.
    This ledger is deliberately disjoint from accepted offers and price
    cutoffs. It is not a classification result or an assertion of coverage.
    """
    ledger=job.get("_observed_catalog")
    if ledger is None or job.get("_model_comparison") or not isinstance(card,dict):return
    market={"wb":"Wildberries","ym":"Яндекс Маркет","ozon":"Ozon"}.get(shop)
    url=str(card.get("url") or "")
    title=str(card.get("title") or card.get("name") or "").strip()
    p=amount(card.get("price"))
    if not market or not is_product_link(market,url) or not title or not p:return
    if not detail and card.get("source") not in ("dom","network","public_ssr"):return
    d=card.get("delivery")
    if not isinstance(d,dict):d={}
    n=d.get("days",card.get("delivery_days"))
    label=str(d.get("date") or card.get("delivery_hint") or "")[:100]
    if type(n) is not int:n=days(label)
    if n is not None and n<0:n=None
    key=(shop,url)
    old=ledger.get(key)
    if old and old["price_in_detail"] and not detail:return
    if old and not detail and not old.get("delivery_days") is None and n is None:return
    condition=observation_condition(shop,card)
    # Query overlap orders observations only; it cannot reject a result.
    query=str(job.get("original_query") or job.get("query") or "")
    words=lambda value:set(re.findall(r"[^\W_]{2,}",value.casefold()))
    q=words(query)
    score=len(q&words(title))
    item={"market_id":shop,"url":url,"title":title[:240],"price":p,
          "delivery_days":n,"delivery":label,
          "image_url":str(card.get("image_url") or card.get("image") or "")[:900],
          "condition":condition,"price_in_detail":bool(detail),
          "identity_status":"unresolved","verified_detail":False,"_rank":score}
    ledger[key]=item
    same=[k for k in ledger if k[0]==shop]
    if len(same)>160:
        victim=min(same,key=lambda k:(ledger[k]["price_in_detail"],ledger[k]["_rank"],ledger[k]["delivery_days"] is not None,-ledger[k]["price"]))
        del ledger[victim]


def retain_unresolved(job,shop,card,*,verified_detail=False):
    """Preserve accessible storefront evidence without claiming identity.
    
    All runtimes share the same rule; uncertain candidates never enter the
    accepted-offer ledger or change confirmed price cutoffs.
    """
    market={"wb":"Wildberries","ym":"Яндекс Маркет","ozon":"Ozon"}.get(shop)
    url=str(card.get("url") or "")
    title=str(card.get("title") or card.get("name") or "").strip()
    p=amount(card.get("price"))
    if not market or not is_product_link(market,url) or not title or not p:return
    if not verified_detail and card.get("source") not in ("dom","network","public_ssr"):
        return
    delivery=card.get("delivery")
    if not isinstance(delivery,dict):delivery={}
    n=card.get("delivery_days",delivery.get("days"))
    if type(n) is not int:n=days(card.get("delivery_hint"))
    if n is not None and n<0:return
    ledger=job.setdefault("_unresolved_catalog",{})
    entry={"market_id":shop,"url":url,"title":title[:240],"price":p,
           "delivery_days":n,"delivery":str(delivery.get("date") or card.get("delivery_hint") or "")[:100],
           "image_url":str(card.get("image_url") or card.get("image") or "")[:900],
           "condition":observation_condition(shop,card),
           "context":str(card.get("context") or card.get("identityContext") or "")[:1800],
           **purchase_metadata(card),
           "verified_detail":bool(verified_detail),"identity_status":"unresolved",
           "identity_verified_ai":False}
    key=(shop,url)
    old=ledger.get(key)
    if old is not None and old.get("verified_detail") and not verified_detail:return
    ledger[key]=entry
    # Bounded by number of independent records, not an asserted coverage limit.
    if len(ledger)>500:
        victim=min(ledger,key=lambda k:(bool(ledger[k].get("compatible_models")),ledger[k]["verified_detail"],-ledger[k]["price"]))
        del ledger[victim]


def candidates(rows, query, market, matches, *, card_matches=None):
    found={}
    for x in rows:
        u=x.get("url","")
        if x.get("identity_metadata_source")=="conflicting_records":continue
        if not is_product_link(market,u) or not (card_matches(query,x) if card_matches else matches(query,x.get("title",""))) or not amount(x.get("price")):
            continue
        if x.get("source") not in ("dom","network","public_ssr"):continue
        old=found.get(u)
        # A displayed delivery estimate must stay associated with its own price.
        if old is None or (not old.get("delivery_hint") and x.get("delivery_hint")):
            found[u]=x
    return sorted(found.values(),key=lambda x:amount(x["price"]))

def model_query_variants(query, rows, matches, max_variants=2):
    """Expand discovery using manufacturer codes observed in matching titles.
    Original query remains the identity gate; never add a product by SKU alone.
    """
    codes={}
    # Require an explicit hyphenated alphanumeric code containing both letters
    # and digits. Do not reinterpret E27, brightness, capacity or item numbers.
    pattern=r"(?<![A-Za-z0-9])([A-Za-z]{2,8}-[A-Za-z0-9]{3,14})(?![A-Za-z0-9])"
    for row in rows:
        title=row.get("title","")
        if not matches(query,title):continue
        for code in re.findall(pattern,title):
            if not any(c.isdigit() for c in code):continue
            code=code.upper()
            if code.lower() in query.lower():continue
            codes.setdefault(code,set()).add(row.get("url",""))
    return sorted(codes,key=lambda c:(-len(codes[c]),c))[:max_variants]

def listing_audit(rows,query,match,max_days=3,limit=25):
    """Small deterministic ledger of cheapest observations including rejection reasons."""
    out=[]
    for x in sorted(rows,key=lambda x:amount(x.get("price")) or 10**12):
        title=x.get("title","")
        if not match(query,title):continue
        d=days(x.get("delivery_hint"))
        out.append({"url":x.get("url"),"price":amount(x.get("price")),
                    "title":title[:160],"delivery_days":d,
                    "reason":"price_missing" if not amount(x.get("price")) else
                    "delivery_unknown" if d is None else "delivery_late" if d>max_days else "eligible_listing"})
        if len(out)>=limit:break
    return out

def shortlist(rows, limit=4, max_days=3, allow_late=False, discount_percent=20):
    timely=[x for x in rows if (d:=days(x.get("delivery_hint"))) is not None and d<=max_days]
    unknown=[x for x in rows if days(x.get("delivery_hint")) is None]
    reference=min((amount(x["price"]) for x in timely),default=0)
    late=[x for x in rows if (d:=days(x.get("delivery_hint"))) is not None and d>max_days and allow_late and (not reference or amount(x["price"])*100<=reference*(100-discount_percent))]
    # Low unknown/late candidates are checked, not silently discarded.
    pool=sorted(timely[:2]+sorted(unknown+late,key=lambda x:amount(x["price"]))[:2],key=lambda x:amount(x["price"]))
    pool+=timely+unknown+late
    selected=[]; seen=set()
    for x in pool:
        if x["url"] not in seen:
            seen.add(x["url"]);selected.append(x)
        if len(selected)>=limit:break
    return selected

def publishable(rows, max_days=3, allow_late=False, discount_percent=20):
    if not rows:return []
    floor=median([amount(x["price"]) for x in rows])*.55 if len(rows)>=3 else 0
    # A low price alone is not evidence of an installment. An explicitly
    # labelled whole purchase price can be published even below the heuristic
    # floor, still as listing-only; ambiguous tiles await detail verification.
    def admissible(x):
        return bool(amount(x["price"]) and (amount(x["price"])>=floor or x.get("price_scope")=="explicit_purchase"))
    timely=[x for x in rows if (d:=days(x.get("delivery_hint"))) is not None and d<=max_days and admissible(x)]
    reference=min((amount(x["price"]) for x in timely),default=0)
    late=[x for x in rows if allow_late and (d:=days(x.get("delivery_hint"))) is not None and d>max_days and admissible(x) and (not reference or amount(x["price"])*100<=reference*(100-discount_percent))]
    return timely+late

def trusted_detail_price(shop,detail):
    """Only a storefront-specific main purchase observation is verified."""
    expected={"wb":"wb_visible_buybox","ym":"ym_visible_buybox"}
    return (detail.get("state")=="ok" and bool(amount(detail.get("primary_price")))
            and shop in expected and detail.get("detail_price_source")==expected[shop])


def offer(shop,x,verified=False,detail=None):
    d=detail or {}
    p=amount(d.get("primary_price")) if verified else amount(x["price"])
    delivery=str(d.get("detail_delivery") or "" if verified else x.get("delivery_hint") or "")
    condition=str(x.get("price_condition") or "")[:100] if not verified or p==amount(x["price"]) else "Условия цены уточняются"
    return {"market_id":shop,"title":str(d.get("heading") or d.get("title") or x["title"])[:240] if verified else x["title"][:240],
            "url":x["url"],"price":p,"listing_price":amount(x["price"]),"detail_price":p if verified else None,
            "brand":str(d.get("brand") or x.get("brand") or "")[:120],"model":str(d.get("model") or x.get("model") or "")[:120],
            **purchase_metadata(d if d.get("identity_metadata_source")=="product_record" else x),
            "detail_price_source":str(d.get("detail_price_source") or "") if verified else "",
            "image_url":str(d.get("primary_image") or x.get("image_url") or "")[:900],
            "delivery":delivery[:100],"delivery_days":days(delivery),"delivery_city":None,
            "delivery_fee":None,"total_price":None,"verified_detail":verified,
            "identity_verified_ai":False,"identity_evidence":"title_rules_and_product_page" if verified else "title_rules",
            "condition":condition,"note":"Цена и доставка на странице товара; регион не подтверждён" if verified else "Цена и срок из поисковой карточки; регион и цена на странице товара не подтверждены"}

async def run_fast(job,state,shop,exact_product):
    market={"wb":"Wildberries","ym":"Яндекс Маркет"}[shop]
    from .mobile_cloud import retail_transport_query,retail_card_match,retail_exact_product
    url=sorted_search_url(MARKETS[market]["search"].format(q=quote(retail_transport_query(job.get("_transport_query") or retail_query_phrase(job["query"])))))
    t=time.monotonic(); engine=None; ledger={}; confirmed={}; provisional={}; issues=[]
    policy=job.get("policy",{})
    max_days=policy.get("max_days",3); allow_late=policy.get("allow_late",False); discount_percent=policy.get("discount_percent",20)
    state["coverage_complete"]=False
    state["audit"]={"source":"retail_fast","coverageComplete":False}
    state["phase"]="listing"
    def rows():return candidates(list(ledger.values()),job["query"],market,exact_product)
    def ingest(data):
        for x in data.get("links",[]):
            if not isinstance(x,dict) or not x.get("url"):continue
            observe_catalog_card(job,shop,x)
            old=ledger.get(x["url"])
            # Prefer an actual rendered card with a complete price/delivery
            # observation over an earlier public-HTML snapshot of that URL.
            fresh_dom=(x.get("source")=="dom" and amount(x.get("price")) and
                       days(x.get("delivery_hint")) is not None and
                       exact_product(job["query"],x.get("title","")))
            if old is None or fresh_dom or (not old.get("delivery_hint") and x.get("delivery_hint")):
                ledger[x["url"]]=x
        state["candidates"]=len(ledger)
        state["matching_cards"]=len(rows())
    def sync():
        # Replace rather than append: contradictory detail observations must
        # retract an unverified tile, and each URL gets at most one result.
        combined={**provisional,**confirmed}
        job["offers"][:]=[x for x in job["offers"] if x.get("market_id")!=shop]+list(combined.values())
        state["best_found"]=min((x["price"] for x in combined.values()),default=0)
        state["best_verified"]=min((x["price"] for x in confirmed.values()),default=0)
    def publish():
        provisional.clear()
        for x in publishable(rows(),max_days,allow_late,discount_percent):
            provisional[x["url"]]=offer(shop,x)
        sync()
        if provisional and "first_offer_seconds" not in state["audit"]:
            state["audit"]["first_offer_seconds"]=round(time.monotonic()-t,3)
        state["message"]="Найдено предложений: "+str(len(provisional)+len(confirmed))+"; проверяем лучшие"
    data={}
    try:
        if shop=="ym":
            # This public HTML transport has already returned real prices on
            # the VPS. Use it before waiting for a shared browser slot.
            try:
                data=await asyncio.wait_for(asyncio.to_thread(fetch_public_search_html,url,max_pages=3,request_timeout=5,retries=1),timeout=12)
                ingest(data);publish()
                state["audit"]["public_html"]=data.get("audit",{})
            except Exception as e:issues.append("public_html:"+type(e).__name__)
        engine=CloudBrowser()
        engine.market=market
        engine.fast_scrolls=12
        try:
            await asyncio.wait_for(engine.start(),timeout=35)
            state["audit"]["browser_startup"]={"mode":getattr(engine,"startup_mode","configured"),
                                                "fallback":getattr(engine,"startup_failure","")}
        except Exception as exc:
            issues.append("browser_start:"+type(exc).__name__)
            # Public HTML is a separate transport: still try it if Chromium
            # cannot start, rather than aborting before the fallback.
            try:
                data=await asyncio.wait_for(asyncio.to_thread(fetch_public_search_html,url,max_pages=3,request_timeout=5,retries=1),timeout=15)
                ingest(data);publish()
                state["audit"]["startup_html_fallback"]=data.get("audit",{})
            except Exception as e:issues.append("startup_html:"+type(e).__name__)
            return
        # WB's live rendered listing has returned 280 products even though
        # direct HTTP was refused. Keep its existing isolated profile.
        # Do not let one successful HTML card suppress the actual shopper
        # search. HTML can be stale or incomplete even when it returns prices.
        try:
            data=await asyncio.wait_for(engine.snapshot(url),timeout=40)
            ingest(data);publish()
            state["audit"]["browser"]=data.get("audit",{})
        except Exception as e:
            issues.append("listing_browser:"+type(e).__name__)
        # One bounded alternative normal storefront search if the initial
        # listing gave no exact candidates. Never try to bypass access checks.
        if not publishable(rows(),max_days,allow_late,discount_percent):
            state.update(state="searching",phase="retry",retry_attempt=1,message="Повторяем поиск")
            try:
                u=urlsplit(url)
                plain=urlunsplit(u._replace(query=urlencode([(k,v) for k,v in parse_qsl(u.query) if k not in ("how","sort","sorting")])))
                data=await asyncio.wait_for(engine.snapshot(plain),timeout=22)
                ingest(data);publish()
                state["audit"]["browser_retry"]=data.get("audit",{})
            except Exception as e:issues.append("listing_retry:"+type(e).__name__)
            if shop=="wb" and not publishable(rows(),max_days,allow_late,discount_percent):
                try:
                    data=await asyncio.wait_for(asyncio.to_thread(fetch_public_search_html,url,max_pages=2,request_timeout=4,retries=0),timeout=9)
                    ingest(data);publish()
                    state["audit"]["public_html_retry"]=data.get("audit",{})
                except Exception as e:issues.append("html_retry:"+type(e).__name__)
        # Search the observed manufacturer model separately when the first
        # normal search returned products. This is discovery, not a workaround
        # for a refusal: do not start it on a blocked or unavailable listing.
        variants=model_query_variants(job["query"],rows(),exact_product)
        if shop=="wb" and variants and data.get("state")=="ok":
            state["audit"]["model_query_variants"]=variants
            for variant in variants[:1]:
                try:
                    alternate=sorted_search_url(MARKETS[market]["search"].format(q=quote(variant)))
                    found=await asyncio.wait_for(engine.snapshot(alternate),timeout=30)
                    ingest(found);publish()
                    state["audit"]["model_search"]=found.get("audit",{})
                    state["audit"]["model_search_cards"]=len(found.get("links",[]))
                except Exception as e:issues.append("model_search:"+type(e).__name__)
        state["audit"]["cheapest_matching_listings"]=listing_audit(list(ledger.values()),job["query"],exact_product,max_days)
        state.update(state="checking",phase="details")
        # No fixed eight-product ceiling. Give the quick mode a fixed time
        # budget, then narrow the remaining candidates by a verified timely
        # price rather than the number of cards already visited.
        async def check(x):
            try:return await asyncio.wait_for(engine.snapshot(x["url"]),timeout=30)
            except Exception as e:
                issues.append("detail:"+type(e).__name__);return {}
        all_rows=rows()
        picks=shortlist(all_rows,len(all_rows),max_days,allow_late,discount_percent) if all_rows else []
        state["detail_total"]=len(picks)
        late=[]
        pruned=0
        denied=0
        for offset in range(0,len(picks),2):
            if job["state"]!="running":break
            reference=min((o["price"] for o in confirmed.values() if o["delivery_days"]<=max_days),default=0)
            batch=[]
            for x in picks[offset:offset+2]:
                d=days(x.get("delivery_hint"))
                ceiling=reference*(1-discount_percent/100) if d is not None and d>max_days else reference
                if ceiling and amount(x["price"])>ceiling*1.05:
                    pruned+=1
                else:batch.append(x)
            if not batch:continue
            pages=await asyncio.gather(*(check(x) for x in batch))
            denied=denied+len(pages) if all(d.get("state")=="blocked" for d in pages) else 0
            for x,d in zip(batch,pages):
                state["checked"]+=1
                if d.get("state")!="ok":continue
                title=d.get("heading") or d.get("title") or ""
                if title and not exact_product(job["query"],title):
                    # Generic shell title isn't contradictory identity evidence.
                    if d.get("heading"):provisional.pop(x["url"],None)
                    continue
                p=amount(d.get("primary_price"))
                dd=days(d.get("detail_delivery"))
                if not p or dd is None or not exact_product(job["query"],title):continue
                if not trusted_detail_price(shop,d):continue
                o=offer(shop,x,True,d)
                provisional.pop(x["url"],None)
                if dd<=max_days:confirmed[x["url"]]=o
                elif allow_late:late.append(o)
            reference=min((x["price"] for x in confirmed.values() if x["delivery_days"]<=max_days),default=0)
            if allow_late and reference:
                for o in late:
                    if o["price"]*100<=reference*(100-discount_percent):confirmed[o["url"]]=o
                    else:confirmed.pop(o["url"],None)
            sync()
            if denied>=4:
                state["audit"]["detail_access_limited"]=True
                break
        state["audit"]["detail_pruned"]=pruned
        state["audit"]["detail_remaining"]=max(0,len(picks)-state["checked"]-pruned)
    except asyncio.CancelledError:raise
    except Exception as e:issues.append(type(e).__name__)
    finally:
        if engine:
            try:await engine.close()
            except Exception as e:issues.append("close:"+type(e).__name__)
        state["audit"].update({"seconds":round(time.monotonic()-t,3),"scanned":len(ledger),"candidates":len(rows()),"checked":state["checked"],"issues":issues,"coverageComplete":False})
        state["phase"]="done"
        state["state"]="partial" if ledger or provisional or confirmed else "blocked"
        state["message"]=f"Подтверждено карточек: {len(confirmed)}; из выдачи: {len(provisional)}. Полнота и регион не гарантированы."
        sync()

async def reuse_public_catalog(job,url):
    """Reuse the active job's identical public search, never another user's data."""
    key=sorted_search_url(url)
    task=(job.get("_public_catalog_tasks") or {}).get(key)
    if task is not None:
        from copy import deepcopy
        return deepcopy(await asyncio.shield(task))
    return await asyncio.to_thread(fetch_public_search_html,key)


async def run_public_catalog(job,state,shop,exact_product):
    """Stream first-party HTML results as each page becomes available."""
    from .mobile_cloud import retail_transport_query,retail_query_phrase,retail_card_match,retail_exact_product,effective_catalog_query
    market={"wb":"Wildberries","ym":"Яндекс Маркет","ozon":"Ozon"}[shop]
    url=sorted_search_url(MARKETS[market]["search"].format(q=quote(retail_transport_query(job.get("_transport_query") or job["query"]))))
    t=time.monotonic()
    policy=job.get("policy",{})
    max_days=policy.get("max_days",3)
    state.update(phase="listing",coverage_complete=False,audit={"source":"public_catalog","coverageComplete":False})
    ledger={}
    rows=[]
    offers=[]
    loop=asyncio.get_running_loop()
    active=True
    def publish(cards):
        nonlocal rows,offers
        if not active or job.get("state","running")!="running":return
        for card in cards:
            if not isinstance(card,dict) or not card.get("url"):continue
            observe_catalog_card(job,shop,card)
            prior=ledger.get(card["url"])
            if prior is None:ledger[card["url"]]=dict(card)
            else:
                merge_purchase_observation(prior,card)
                merge_identity_observation(prior,card)
                if card.get("context") and not prior.get("context"):prior["context"]=card["context"]
        shared=job.get("_fast_catalog_cards")
        if shared is not None:shared.update(ledger)
        actual_url=next((str(c.get("storefront_search_url")) for c in cards if isinstance(c,dict) and c.get("storefront_search_url")),"")
        effective=effective_catalog_query(job,shop,list(ledger.values()),actual_url)
        rows=candidates(list(ledger.values()),effective,market,exact_product,
                        card_matches=retail_card_match if exact_product is retail_exact_product else None)
        if exact_product is retail_exact_product:
            from .mobile_cloud import retail_identity_evidence
            accepted_urls={x["url"] for x in rows}
            for card in ledger.values():
                if card["url"] not in accepted_urls:
                    retain_comparison_candidate(job,shop,card,effective)
        eligible=publishable(rows,max_days,policy.get("allow_late",False),policy.get("discount_percent",20))
        later=[x for x in rows if (d:=days(x.get("delivery_hint"))) is not None and d>max_days]
        if job.get("comparison_kind")=="selection":
            eligible=[x for x in rows if days(x.get("delivery_hint")) is not None]
        elif later and later[0] not in eligible:eligible.append(later[0])
        offers=[offer(shop,x) for x in eligible]
        for x in offers:
            if not exact_product(effective,x["title"]):x["identity_evidence"]="explicit_card_features"
        job["offers"][:]=[o for o in job["offers"] if o.get("market_id")!=shop]+offers
        state.update(candidates=len(ledger),matching_cards=len(rows),checked=0,
                     listing_timely_matches=sum(1 for c in rows if (d:=days(c.get("delivery_hint"))) is not None and 0<=d<=max_days),
                     listing_late_matches=len(later),
                     listing_unknown_delivery_matches=sum(days(c.get("delivery_hint")) is None for c in rows),
                     best_found=min((o["price"] for o in offers),default=0),best_verified=0)
        if offers:
            state["audit"].setdefault("first_offer_seconds",round(time.monotonic()-t,3))
    def on_page(cards):
        try:loop.call_soon_threadsafe(publish,cards)
        except RuntimeError:pass
    try:
        # Stream the first page immediately; do not make a second identical
        # six-page HTML request when the browser later needs its fallback.
        shared=job.get("_public_catalog_tasks")
        if shared is None:
            data=await asyncio.to_thread(fetch_public_search_html,url,max_pages=3,request_timeout=5,retries=0,on_page=on_page)
        else:
            task=asyncio.create_task(asyncio.to_thread(fetch_public_search_html,url,on_page=on_page))
            shared[url]=task
            try:data=await asyncio.shield(task)
            except asyncio.CancelledError:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
                raise
        publish(data.get("links",[]))
        state.update(state="partial" if ledger else "blocked")
        state["audit"]["public_html"]=data.get("audit",{})
        if data.get("audit",{}).get("rate_limited"):
            state["failure_type"]="storefront_rate_limit"
    except asyncio.CancelledError:raise
    except Exception as exc:
        state.update(state="partial" if offers else "error",failure_type=type(exc).__name__)
    finally:
        active=False
        state["audit"]["seconds"]=round(time.monotonic()-t,3)
        state["phase"]="done"


async def run_specialist(job,state,shop,exact_product,endpoint):
    """Private external worker contract; provider rows are not product-page evidence."""
    import httpx
    t=time.monotonic()
    state.update(coverage_complete=False,phase="listing",audit={"source":"specialist","coverageComplete":False})
    policy=job.get("policy",{})
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(80,connect=5),trust_env=False,follow_redirects=False) as client:
            response=await client.post(endpoint.rstrip("/")+"/search",json={"query":job.get("_transport_query") or job["query"],"max_days":policy.get("max_days",3),"allow_late":policy.get("allow_late",False),"discount_percent":policy.get("discount_percent",20)})
            response.raise_for_status()
            data=response.json()
        market={"wb":"Wildberries","ym":"Яндекс Маркет"}[shop]
        valid=[]
        for x in data.get("offers",[]):
            if not isinstance(x,dict) or not is_product_link(market,str(x.get("url",""))) or not amount(x.get("price")):continue
            title=str(x.get("title",""))
            brand=x.get("brand") if isinstance(x.get("brand"),str) else ""
            if not exact_product(job["query"],title+" "+brand[:120]):continue
            d=x.get("delivery_days")
            if type(d) is not int or d<0:continue
            valid.append({"market_id":shop,"title":str(x["title"])[:240],"url":x["url"],"price":amount(x["price"]),
                          "brand":brand[:120],"model":str(x.get("model") or "")[:120],
                          "price_regular":x.get("price_regular"),"condition":str(x.get("condition",""))[:100],
                          "delivery":str(x.get("delivery",""))[:100],"delivery_days":d,
                          "delivery_fee":x.get("delivery_fee"),"total_price":x.get("total_price"),"image_url":str(x.get("image_url",""))[:900],
                          "verified_detail":False,"note":"Цена и доставка из отдельного источника; карточка магазина не проверена"})
        max_days=policy.get("max_days",3)
        timely=[x for x in valid if x["delivery_days"]<=max_days]
        best=min((x["price"] for x in timely),default=0)
        offers=timely+[x for x in valid if x["delivery_days"]>max_days and policy.get("allow_late",False) and best and x["price"]*100<=best*(100-policy.get("discount_percent",20))]
        if job.get("comparison_kind")=="selection":offers=valid
        job["offers"].extend(offers)
        state.update(state="partial" if offers else "blocked",candidates=len(valid),best_found=min((x["price"] for x in offers),default=0),best_verified=0,message="Отдельный сервис: найдено "+str(len(offers)))
        state["audit"]={"source":"specialist","provider":data.get("audit",{}),"seconds":round(time.monotonic()-t,3),"coverageComplete":False}
    except asyncio.CancelledError:raise
    except Exception as e:
        state.update(state="error",message="Отдельный сервис недоступен",failure_type=type(e).__name__)
    finally:
        state["phase"]="done"


def clean_worker_brand(value):
    brand=str(value or "").strip()[:120]
    if re.fullmatch(r"(?:бренд\s*(?:проверен|подтвержден|подтверждён|не указан|неизвестен)|нет бренда|без бренда|no brand|unknown|verified brand|brand verified|original|оригинал)",brand,re.I):
        return ""
    return brand

async def run_ozon_progressive(job,state,exact_product,legacy):
    """Negotiate an optional stream with the existing private Ozon worker.

    Old workers use their original adapter. Do not start a second search
    after a streaming request has been accepted.
    """
    import os
    import json
    import httpx
    endpoint=os.environ.get("MARKETRADAR_OZON_MCP_URL","").rstrip("/")
    requested_kind=job.get("comparison_kind","model")
    supported=False
    try:
        async with httpx.AsyncClient(timeout=1.5,trust_env=False) as probe:
            health=await probe.get(endpoint+"/health")
            capabilities=health.json() if health.is_success else {}
            # A cancelled earlier job can leave its browser call running.
            # Wait for the worker's own readiness signal, never spam /search.
            while capabilities.get("busy") is True:
                if job["state"]!="running":return
                state.update(state="pending",phase="queue",message="Ozon: ожидание свободного сервиса")
                await asyncio.sleep(2)
                if job["state"]!="running":return
                try:
                    health=await probe.get(endpoint+"/health")
                    if not health.is_success:raise RuntimeError("Worker health unavailable")
                    capabilities=health.json()
                except Exception:
                    # Do not submit a new request to a worker last seen busy.
                    state.update(state="partial",phase="done",coverage_complete=False,
                                 failure_type="sidecar_busy_health_unavailable")
                    return
            streaming=capabilities.get("streaming") is True
            supported=requested_kind in capabilities.get("comparisonKinds",["model"])
    except Exception:
        streaming=False
    if not streaming:
        await legacy(job,state,exact_product)
        state.setdefault("audit",{})["comparison_supported"]=requested_kind=="model"
        return
    start=time.monotonic()
    state.update(state="searching",message="Поиск Ozon",coverage_complete=False,
                 audit={"source":"ozon_mcp","transport":"ndjson","comparison_supported":supported})
    ledger={}
    observed=set()
    assessed=set()
    raw_records={}
    rejected={}
    rejection_examples=[]
    observed_headings={}
    max_days=job.get("policy",{}).get("max_days",3)
    def reject(reason,example=None):
        rejected[reason]=rejected.get(reason,0)+1
        state["offer_rejections"]=dict(rejected)
        if example is not None and len(rejection_examples)<16:
            rejection_examples.append({"reason":reason,**example})
    def identity_query():
        identity=job.get("_ozon_identity_query",job["query"])
        if not job.get("_model_comparison"):
            identity=job.get("_query_spelling",{}).get("query") or identity
        return identity
    def accept(o):
        if job["state"]!="running" or not isinstance(o,dict):return
        title=str(o.get("name") or "")
        url=str(o.get("url") or "")
        p=amount(o.get("price"))
        d=o.get("delivery") or {}
        n=d.get("days")
        fee=d.get("fee")
        key=(url,p,str(n),str(fee))
        identity=identity_query()
        signature=(key,identity,title,str(o.get("identityContext") or ""),str(o.get("brand") or ""),
                   str(o.get("manufacturer_model") or ""),str(o.get("category") or ""),
                   str(o.get("compatible_models") or ""),str(o.get("identity_metadata_source") or ""))
        if signature in assessed:return
        assessed.add(signature)
        observed.add(key)
        raw_records[key]=o
        if not is_product_link("Ozon",url) or not p:
            reject("invalid_product_or_price");return
        observe_catalog_card(job,"ozon",o,detail=True)
        from .mobile_cloud import remember_script_retrieval
        observed_headings[url]={"url":url,"title":title}
        remember_script_retrieval(job,"ozon",list(observed_headings.values()))
        identity=identity_query()
        card={**o,"title":title,"context":str(o.get("identityContext") or "")[:1800],
              "brand":clean_worker_brand(o.get("brand"))}
        from .mobile_cloud import retail_card_match,retail_identity_evidence,retail_terms,semantic_identity
        contradicted=(retail_identity_evidence(identity,title)=="conflict" or
                      semantic_identity._explicit_conflict(identity,card["context"]) or typed_identity_conflict(identity,card))
        matched=not contradicted and exact_product(identity,title)
        direct_match=matched
        if not matched and not contradicted and capabilities.get("identityContext") is True:
            matched=retail_card_match(identity,card)
        if not matched:
            retain_comparison_candidate(job,"ozon",card,identity,verified_detail=True)
            reject("identity",{"query":identity,"title":title[:240],"url":url,
                "evidence":retail_identity_evidence(identity,title),
                "missing_terms":sorted(retail_terms(identity,query=True)-retail_terms(title)),
                "price":p,"delivery_days":n});return
        if type(n) is not int or n<0:
            reject("unknown_delivery");return
        # A known arrival date is useful even when the shipping fee is
        # unspecified. Never fabricate free shipping or a total.
        if type(fee) not in (int,float) or not 0<=fee<=50_000_000:
            fee=None
            state["unknown_delivery_fee"]=state.get("unknown_delivery_fee",0)+1
        regular=o.get("regular")
        conditional=type(regular) in (int,float) and regular>p
        x={"market_id":"ozon","title":title[:240],"url":url,"price":p,
           "listing_price":o.get("listingPrice"),"detail_price":p,"detail_price_source":"ozon_mcp",
           **purchase_metadata(o),"brand":clean_worker_brand(o.get("brand")),"model":str(o.get("model") or "")[:120],
           "image_url":str(o.get("image") or "")[:900],"delivery":str(d.get("date") or "")[:100],
           "delivery_days":n,"delivery_fee":fee,"total_price":p+fee if fee is not None else None,
           "price_regular":regular,"delivery_city":o.get("city"),"verified_detail":True,
           "identity_verified_ai":False,"identity_evidence":"title_rules_and_product_page" if direct_match else "explicit_card_features",
           "condition":"Цена с Ozon Картой" if conditional else "",
           "note":"Цена проверена в карточке Ozon"+("; стоимость доставки не указана" if fee is None else "")}
        key=(url,p,n,fee)
        if key in ledger:return
        ledger[key]=x
        job["offers"].append(x)
        if n<=max_days:
            if "first_offer_seconds" not in state:
                state["first_offer_seconds"]=round(time.monotonic()-start,3)
            state["best_found"]=state["best_verified"]=min(
                (v["price"] for v in ledger.values() if v["delivery_days"]<=max_days),default=0)
        state["message"]="Найдено предложений: "+str(len(ledger))
    def finish(result):
        # A correction from another shop may arrive after an earlier offer
        # event. Reassess the existing records once, without another search.
        before=list(raw_records.values())
        if before and any(signature[1]!=identity_query() for signature in assessed):
            own={id(o) for o in ledger.values()}
            job["offers"][:]=[o for o in job["offers"] if id(o) not in own]
            ledger.clear()
            assessed.clear()
            rejected.clear()
            rejection_examples.clear()
            state.update(best_found=0,best_verified=0)
            for o in before:accept(o)
        for o in result.get("offers",[]):accept(o)
        for o in result.get("observations",[]):accept(o)
        audit=result.get("audit",{})
        state.update(audit={**audit,"source":"ozon_mcp","transport":"ndjson","comparison_supported":supported and (requested_kind=="model" or audit.get("comparisonKind")==requested_kind)},
                     candidates=int(audit.get("candidates",0)),checked=int(audit.get("checked",0)),
                     state="partial",phase="done",coverage_complete=False)
        state["audit"]["offers_received"]=len(observed)
        state["audit"]["offers_accepted"]=len(ledger)
        state["audit"]["offer_rejections"]=dict(rejected)
        state["message"]="Найдено предложений: "+str(len(ledger)) if ledger else "Ozon не вернул предложений с подтверждённой датой и идентичностью"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(125,connect=5),trust_env=False) as client:
            async with client.stream("POST",endpoint+"/search",headers={"Accept":"application/x-ndjson"},
                                     json={"query":job["query"],"comparison_kind":job.get("comparison_kind","model")}) as response:
                state["sidecar_http_status"]=response.status_code
                response.raise_for_status()
                if "application/x-ndjson" not in response.headers.get("content-type",""):
                    await response.aread()
                    finish(response.json())
                    return
                done=False
                async for line in response.aiter_lines():
                    if job["state"]!="running":return
                    if not line.strip():continue
                    if len(line)>2_000_000:raise ValueError("Oversized worker event")
                    event=json.loads(line)
                    kind=event.get("event")
                    if kind=="scan":
                        scanned=int(event.get("scanned",0))
                        matches=int(event.get("matches",0))
                        state["candidates"]=state.get("candidates",0)+max(0,matches)
                        state["audit"]["scanned"]=state["audit"].get("scanned",0)+max(0,scanned)
                        state["phase"]="listing"
                    elif kind=="progress":
                        phase=event.get("phase")
                        if phase in ("listing","detail"):state["phase"]=phase
                        if type(event.get("checked")) is int and event["checked"]>=0:
                            state["checked"]=max(state.get("checked",0),event["checked"])
                    elif kind in ("offer","observation"):
                        accept(event.get("offer"))
                    elif kind=="done":
                        finish(event["result"])
                        done=True
                        break
                    elif kind=="error":
                        raise RuntimeError("Ozon worker stream failed")
                if not done:raise RuntimeError("Incomplete Ozon worker stream")
    except asyncio.CancelledError:raise
    except Exception as exc:
        state.update(state="partial" if ledger else "error",phase="done",
                     failure_type=type(exc).__name__,coverage_complete=False,
                     message="Поток Ozon прерван; сохранены найденные предложения" if ledger else "Ozon временно недоступен")
        job["errors"].append("Ozon stream: "+type(exc).__name__)
    finally:
        state["sidecar_response_seconds"]=round(time.monotonic()-start,3)
        state.setdefault("audit",{}).update(offers_received=len(observed),offers_accepted=len(ledger),offer_rejections=dict(rejected),identity_query=identity_query(),rejection_examples=rejection_examples)


# Shared quantity normalization and cross-market comparison evidence.
# Explicit physical quantities are not interchangeable (e.g. watts and lumens).
_SPEC_RE = re.compile(r'(?<![\w.,])(\d+(?:[.,]\d+)?)\s*(квт|ватт(?:а|ов)?|вт|люмен(?:а|ов|ы)?|лм|w|lm|kw)\b', re.I)
def physical_specs(text):
    found={}
    for number,unit in _SPEC_RE.findall(text.lower()):
        n=float(number.replace(',','.'))
        family='lumen' if unit.startswith('люмен') or unit in ('лм','lm') else 'watt'
        if unit in ('квт','kw'):n*=1000
        found.setdefault(family,set()).add(n)
    return found

_CAPACITY_RE=re.compile(r'(?<![\w.,])(\d+(?:[.,]\d+)?)\s*(tb|gb|тб|гб)\b',re.I)

def capacities(text):
    return {(float(n.replace(",",".")), "tb" if unit.lower() in ("tb","тб") else "gb")
            for n,unit in _CAPACITY_RE.findall(text)}

# Unit families must remain explicit, even when a model suggests a plausible
# but unstated unit. Normalize common unit aliases, not product names.
_GENERAL_UNIT_MAP={
    "мм":("length",1),"mm":("length",1),"см":("length",10),"cm":("length",10),
    "м":("length",1000),"m":("length",1000),"метр":("length",1000),"метра":("length",1000),"метров":("length",1000),
    "мл":("volume",1),"ml":("volume",1),"л":("volume",1000),"l":("volume",1000),"литр":("volume",1000),"литра":("volume",1000),"литров":("volume",1000),
    "г":("mass",1),"g":("mass",1),"кг":("mass",1000),"kg":("mass",1000),
    "в":("voltage",1),"v":("voltage",1),"вольт":("voltage",1),
    "а":("current",1),"a":("current",1),"ампер":("current",1),
    "ма":("current",.001),"ma":("current",.001),
    "мач":("charge",1),"mah":("charge",1),"мaч":("charge",1),
    "гц":("frequency",1),"hz":("frequency",1),"кгц":("frequency",1000),"khz":("frequency",1000),"мгц":("frequency",1000000),"mhz":("frequency",1000000),
}
_GENERAL_UNIT_RE=re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*("+"|".join(re.escape(s) for s in sorted(_GENERAL_UNIT_MAP,key=len,reverse=True))+r")\b",re.I)

def general_specs(text):
    found={}
    for number,unit in _GENERAL_UNIT_RE.findall(text):
        family,factor=_GENERAL_UNIT_MAP[unit.lower()]
        found.setdefault(family,set()).add(round(float(number.replace(",","."))*factor,8))
    return found

def capacity_variant(query):
    # Ozon's sidecar requires each numeric token literally, so a translated
    # spelling is a distinct storefront query, not a different capacity.
    return _CAPACITY_RE.sub(lambda m:m.group(1)+" "+({"tb":"ТБ","gb":"ГБ","тб":"TB","гб":"GB"}[m.group(2).lower()]),query)

def match_text(text, *, general_quantities=False):
    # Canonicalize explicit quantities before tokenization. No product synonyms.
    def canonical(m):
        n=float(m.group(1).replace(',','.'))
        unit=m.group(2).lower()
        if unit in ('квт','kw'):n*=1000
        family='лм' if unit.startswith('люмен') or unit in ('лм','lm') else 'вт'
        return format(n,'g')+' '+family
    text=_SPEC_RE.sub(canonical,text)
    text=_CAPACITY_RE.sub(lambda m:format(float(m.group(1).replace(",",".")),"g")+("tb" if m.group(2).lower() in ("tb","тб") else "gb"),text)
    # Match equivalent measures without letting "500 g" and "0.5 kg"
    # create contradictory lexical numeric/model anchors. Preserve family.
    def general(m):
        family,factor=_GENERAL_UNIT_MAP[m.group(2).lower()]
        number=round(float(m.group(1).replace(",","."))*factor,8)
        return " quantity_"+family+"_"+format(number,".12g").replace(".","_decimal_")+" "
    return _GENERAL_UNIT_RE.sub(general,text) if general_quantities else text


def explicit_pack_counts(text):
    return {int(n) for n in re.findall(r"(?<!\d)(\d{1,5})\s*(?:шт(?:ук[аи]?)?|pcs|pieces|ед(?:иниц[аы]?)?)\b",normalize(text))}


def pack_comparison(offer):
    """Seller-stated unit counts only; do not assume one or guess nested packs."""
    typed=offer.get("pack_count")
    typed=typed if type(typed) is int and 0<typed<=100000 else None
    title=str(offer.get("title") or offer.get("name") or "")
    counts=explicit_pack_counts(title)
    nested=bool(re.search(r"\d\s*(?:[xх×*]|(?:упаков\w*|комплект\w*|набор\w*|packs?)\s+(?:по|of))\s*\d",title,re.I))
    if nested or len(counts)>1 or (typed and counts and typed not in counts):
        return {"pack_count":None,"unit_price":None,"quantity_source":"ambiguous"}
    target=re.search(r"\b(?:для|for|compatible with|совместим\w* с)\b",title,re.I)
    # A number in the target name or target description can be a
    # compatibility parameter rather than a quantity of the sold object.
    trailing=re.search(r"[,;]\s*\d{1,5}\s*(?:шт(?:ук[аи]?)?|pcs|pieces|ед(?:иниц[аы]?)?)\.?\s*$",title,re.I)
    if target and not typed and explicit_pack_counts(title[target.start():]) and not trailing:
        return {"pack_count":None,"unit_price":None,"quantity_source":"ambiguous"}
    n=typed or next(iter(counts),None)
    if type(n) is not int or n<=0:return {"pack_count":None,"unit_price":None,"quantity_source":"unknown"}
    p=offer.get("price")
    unit=round(p/n,2) if type(p) in (int,float) and 0<p<=50_000_000 else None
    return {"pack_count":n,"unit_price":unit,"quantity_source":"structured" if typed else "seller_title"}


_NET_CONTENT_RE=re.compile(r"\b(?:масса\s+нетто|вес\s+нетто|объ[её]м\s+нетто|net\s+(?:weight|volume|content))\s*[:=]?\s*(\d+(?:[.,]\d+)?)\s*(кг|kg|г|g|мл|ml|л|l)\b",re.I)

def content_comparison(offer):
    """Normalize stated net contents only; no commodity-specific vocabulary."""
    title=str(offer.get("title") or offer.get("name") or "")
    content={}
    for number,unit in _NET_CONTENT_RE.findall(title):
        family,factor=_GENERAL_UNIT_MAP[unit.lower()]
        content.setdefault(family,set()).add(round(float(number.replace(",","."))*factor,8))
    # These typed fields must describe total net content of the sold pack,
    # not an individual unit, product capacity or shipping weight.
    for field,family in (("net_mass_g","mass"),("net_volume_ml","volume")):
        v=offer.get(field)
        if offer.get("identity_metadata_source")=="product_record" and type(v) in (float,int) and 0<v<=1e9:
            content.setdefault(family,set()).add(round(v,8))
    price=offer.get("price")
    valid_price=type(price) in (int,float) and 0<price<=50_000_000
    result={}
    for family,key,price_key in (("mass","net_mass_g","price_per_kg"),("volume","net_volume_ml","price_per_l")):
        values=content.get(family,set())
        value=next(iter(values)) if len(values)==1 else None
        if value is not None and value<=0:value=None
        result[key]=value
        result[price_key]=round(price*1000/value,2) if value and valid_price else None
    return result


def package_key(card):
    p=pack_comparison(card)
    if p["pack_count"] is not None:return ("count",p["pack_count"])
    if p["quantity_source"]=="ambiguous":return ("ambiguous",str(card.get("url") or card.get("title") or ""))
    content=content_comparison(card)
    if content["net_mass_g"] or content["net_volume_ml"]:
        return ("content",content["net_mass_g"],content["net_volume_ml"])
    return ("unspecified",None)


def pack_price_cutoff_allowed(query,card):
    """Do not use a total-price cutoff on an unrequested pack variant."""
    required=explicit_pack_counts(query)
    count=pack_comparison(card)["pack_count"]
    if required:return count in required
    return package_key(card)==("unspecified",None)


def declared_compatible(query,card,anchor):
    """A seller-declared compatible substitute is not an original match."""
    from .mobile_cloud import retail_terms,semantic_identity,grammatical_equivalent
    if any(x.get("identity_metadata_source")!="product_record" for x in (card,anchor)):return False
    if semantic_identity._explicit_conflict(query,str(card.get("context",""))):return False
    context=normalize(str(card.get("context",""))+" "+str(card.get("title","")))
    negatives=re.findall(r"\b(?:без|нет|не поддерживает|не работает с|не совместим\w* с|not compatible with)\s+([^\W_]+)",context)
    if any(grammatical_equivalent(term,n) for term in retail_terms(query,query=True) for n in negatives):return False
    brand=normalize(str(anchor.get("brand") or ""))
    model=normalize(str(anchor.get("manufacturer_model") or ""))
    other=normalize(str(card.get("brand") or ""))
    category=normalize(str(anchor.get("category") or ""))
    if not brand or not model or not other or brand==other or not category:return False
    if normalize(str(card.get("category") or ""))!=category:return False
    target=normalize(brand+" "+model)
    if not retail_terms(target,query=True).issubset(retail_terms(query,query=True)):return False
    targets=card.get("compatible_models")
    if not isinstance(targets,list) or not any(isinstance(v,str) and normalize(v)==target for v in targets):return False
    if not card.get("title") or not anchor.get("title"):return False
    for extractor in (physical_specs,general_specs):
        actual=extractor(str(card["title"]));required=extractor(query)
        if any(not values.issubset(actual.get(k,set())) for k,values in required.items()):return False
    if not capacities(query).issubset(capacities(card["title"])):return False
    required=explicit_pack_counts(query)
    if required and pack_comparison(card)["pack_count"] not in required:return False
    return True


def purchase_comparison(job,offers,unresolved):
    """Presentation only. Alternatives cannot change the confirmed frontier."""
    q=job.get("_query_spelling",{}).get("query") or job.get("query","")
    max_days=job.get("policy",{}).get("max_days",3)
    def enrich(o,role):
        return {**o,**pack_comparison(o),**content_comparison(o),"comparison_role":role}
    matched=[enrich(o,"matched") for o in offers]
    compatible=[enrich(o,"seller_declared_compatible") for o in unresolved
                if o.get("compatible_models") and any(declared_compatible(q,o,a) for a in matched)]
    def priority(o):
        day=o.get("delivery_days")
        return (type(day) is not int or not 0<=day<=max_days,
                o["unit_price"] is None,o["unit_price"] if o["unit_price"] is not None else o["price"],o["price"])
    # Never compare numeric values expressed in different units.
    def by_basis(rows):
        result={}
        for key in ("unit_price","price_per_kg","price_per_l"):
            result[key]=sorted((o for o in rows if o[key] is not None),
                key=lambda o:(type(o.get("delivery_days")) is not int or not 0<=o["delivery_days"]<=max_days,o[key],o["price"]))
        return result
    return {"matched":sorted(matched,key=lambda o:(type(o.get("delivery_days")) is not int or not 0<=o["delivery_days"]<=max_days,o["price"])),
            "compatible":sorted(compatible,key=lambda o:(type(o.get("delivery_days")) is not int or not 0<=o["delivery_days"]<=max_days,o["price"])),
            "matched_by_basis":by_basis(matched),"compatible_by_basis":by_basis(compatible)}



def typed_model_key(query, card):
    """Use only the sold object's own typed fields, never a seller SKU.

    The query must specify exactly the observed manufacturer and model.
    Additional buyer requirements cannot be inferred from these three fields.
    """
    from .mobile_cloud import retail_terms
    if card.get("identity_metadata_source")!="product_record":return None
    brand=normalize(str(card.get("brand") or ""))
    model=normalize(str(card.get("manufacturer_model") or ""))
    category=normalize(str(card.get("category") or ""))
    if not all((brand,model,category)):return None
    if not any(c.isdigit() for c in model):return None
    if physical_specs(query) or general_specs(query) or capacities(query) or explicit_pack_counts(query):return None
    q=retail_terms(query,query=True)
    b=retail_terms(brand)
    md=retail_terms(model)
    if not b or not md or q!=b|md:return None
    return (brand,model,category)


def typed_model_candidate(query, card, key):
    from .mobile_cloud import (retail_identity_evidence, semantic_identity, sold_object_relation_conflict,
                              retail_terms, lexical_missing, _RETAIL_EDITION, edition_number_pairs)
    if typed_model_key(query,card)!=key:return False
    title=str(card.get("title",""))
    if not title or retail_identity_evidence(query,title)=="conflict":return False
    if semantic_identity._explicit_conflict(query,str(card.get("context",""))) or explicit_substitute(query,card):return False
    # Positive heading evidence: the exact requested model is actually
    # stated OR the named sold category is stated without another model.
    # A model found only in a compatibility target is not positive evidence.
    brand,model,category=key
    relation=re.search(r"\b(?:для|for|compatible with|совместим\w* с)\b",normalize(title))
    if relation:return False
    if sold_object_relation_conflict(model,title):return False
    terms=retail_terms(title)
    md=retail_terms(model)
    if (terms&_RETAIL_EDITION)!=(md&_RETAIL_EDITION):return False
    if not lexical_missing(md,terms):
        return edition_number_pairs(model).issubset(edition_number_pairs(title))
    # Do not supply a missing or different numbered model from free text.
    if any(any(c.isdigit() for c in w) for w in terms):return False
    return not lexical_missing(retail_terms(category),terms)


def reconcile_typed_model(job):
    """Second pass over existing observations; no new model or network call.

    Only independent, already accepted records can establish an anchor.
    An ambiguous anchor or contradictory product-page evidence is fail-closed.
    Never upgrade price provenance or use an unresolved offer to prune search.
    """
    from .mobile_cloud import retail_card_match, merge_market_offers
    query=job.get("_query_spelling",{}).get("query") or job.get("query","")
    groups={}
    for o in job.get("offers",[]):
        key=typed_model_key(query,o)
        if key and typed_model_candidate(query,o,key) and retail_card_match(query,o):
            groups.setdefault(key,[]).append(o)
    # A contradictory category/model among otherwise accepted records must
    # not be resolved by a popularity vote.
    if len(groups)!=1:return 0
    key,anchors=next(iter(groups.items()))
    if len({canonical(o["url"]) for o in anchors if o.get("url")})<2 or not any(o.get("verified_detail") for o in anchors):return 0
    existing={(o.get("market_id"),canonical(o["url"])) for o in job["offers"] if o.get("url")}
    changed=set()
    count=0
    for (shop,url),card in job.get("_unresolved_catalog",{}).items():
        if canonical(url) in job.get("_identity_rejected_urls",{}).get(shop,set()):continue
        if (shop,canonical(url)) in existing or not typed_model_candidate(query,card,key):continue
        if not amount(card.get("price")) or type(card.get("delivery_days")) is not int or card["delivery_days"]<0:continue
        detail=job.get("_detail_cache",{}).get(shop,{}).get(url)
        if isinstance(detail,dict) and detail.get("state")=="ok":
            heading=detail.get("heading") or detail.get("title")
            if not heading or not typed_model_candidate(query,{**detail,"title":heading},key):continue
        if shop not in job.get("markets",{}):continue
        # The unresolved ledger did not certify checkout price or region.
        # Keep the original observed price, condition and arrival date.
        job["offers"].append({**card,"identity_status":"matched",
            "identity_evidence":"corroborated_product_record",
            "verified_detail":False,"identity_verified_ai":False,
            "note":"Модель сверена по структурированным данным; цена не подтверждена отдельно"})
        existing.add((shop,canonical(url)))
        changed.add(shop)
        count+=1
    max_days=job.get("policy",{}).get("max_days",3)
    for shop in changed:
        merge_market_offers(job,shop)
        state=job["markets"][shop]
        timely=[o["price"] for o in job["offers"] if o.get("market_id")==shop and type(o.get("delivery_days")) is int and 0<=o["delivery_days"]<=max_days]
        state["best_found"]=min(timely,default=0)
        state["coverage_complete"]=False
        state.setdefault("audit",{})["typed_model_reconciliation"]=count
        if state.get("state")=="complete":state["state"]="partial"
    return count




def selection_identity_key(card):
    """Model code alone is not a globally unique product identifier.

    Without typed manufacturer evidence use the literal normalized title.
    Uncertain variants must not suppress a different manufacturer's offers.
    """
    from .mobile_cloud import selection_model_code,retail_token_sequence,retail_terms,_RETAIL_EDITION
    title=str(card.get("title") or "")
    code=selection_model_code(title)
    if not code or card.get("identity_metadata_source")=="conflicting_records":return None
    if card.get("identity_metadata_source")=="product_record":
        brand=tuple(retail_token_sequence(str(card.get("brand") or "")))
        model=tuple(retail_token_sequence(str(card.get("manufacturer_model") or "")))
        category=tuple(retail_token_sequence(str(card.get("category") or "")))
        if brand and category and model==tuple(retail_token_sequence(code)):
            measurements=tuple(sorted((k,tuple(sorted(v))) for k,v in {**physical_specs(title),**general_specs(title)}.items()))
            editions=tuple(sorted(retail_terms(title)&_RETAIL_EDITION))
            return ("typed",brand,model,category,package_key(card),measurements,tuple(sorted(capacities(title))),editions,tuple(sorted(item_condition_labels(title))))
    return ("literal",tuple(retail_token_sequence(str(card.get("title") or ""))),package_key(card))


def same_selection_identity(a,b):
    key=selection_identity_key(a)
    return key is not None and key==selection_identity_key(b)


def discovered_card_match(job,code,card,*,target_query=None):
    """Reuse a model's established features only on the same typed sold item.

    A seller code, similar title, or another manufacturer's identical model
    number cannot establish equivalence. Missing buyer-specified measurements
    and quantities must still be explicit on the local card.
    """
    from .mobile_cloud import (retail_card_match,exact_discovered_listing,retail_identity_evidence,
        retail_token_sequence,retail_terms,lexical_missing,grammatical_equivalent,
        selection_model_code,_RETAIL_EDITION,semantic_identity)
    query=job["query"]
    title=str(card.get("title",""))
    if typed_identity_conflict(query,card):return False
    if target_query:
        requested_brand=retail_terms(target_query,query=True)-retail_terms(code,query=True)
        if requested_brand and card.get("identity_metadata_source")=="product_record" and card.get("brand"):
            if requested_brand!=retail_terms(str(card["brand"]),query=True):return False
        elif requested_brand and lexical_missing(requested_brand,retail_terms(title)):return False
    if exact_discovered_listing(query,code,title) and retail_card_match(query,card):return True
    if card.get("identity_metadata_source")!="product_record":return False
    if selection_model_code(title)!=code or retail_identity_evidence(query,title)=="conflict":return False
    if semantic_identity._explicit_conflict(query,str(card.get("context",""))):return False
    combined=normalize(title+" "+str(card.get("context","")))
    negatives=re.findall(r"\b(?:без|нет|не поддерживает|не работает с|не совместим\w* с|not compatible with)\s+([^\W_]+)",combined)
    if any(grammatical_equivalent(term,n) for term in retail_terms(query,query=True) for n in negatives):return False
    if re.search(r"\b(?:для|for|compatible with|совместим\w* с)\b",normalize(title)):return False
    def key(c):
        if c.get("identity_metadata_source")!="product_record":return None
        values=tuple(tuple(retail_token_sequence(str(c.get(k) or ""))) for k in ("brand","manufacturer_model","category"))
        if not all(values) or values[1]!=tuple(retail_token_sequence(code)):return None
        return values
    identity=key(card)
    if not identity:return False
    category=set(identity[2])
    if lexical_missing(category,retail_terms(title)):return False
    # Variant measurements are never inherited from a different listing.
    required={**physical_specs(query),**general_specs(query)}
    actual={**physical_specs(title),**general_specs(title)}
    if any(not v.issubset(actual.get(k,set())) for k,v in required.items()):return False
    if not capacities(query).issubset(capacities(title)):return False
    if not explicit_pack_counts(query).issubset(explicit_pack_counts(title)):return False
    for anchor in job.get("offers",[])+job.get("_shared_offers",[]):
        if anchor.get("url")==card.get("url") or not anchor.get("url") or key(anchor)!=identity:continue
        if not retail_card_match(query,anchor):continue
        other=str(anchor.get("title",""))
        if lexical_missing(category,retail_terms(other)):continue
        if (retail_terms(title)&_RETAIL_EDITION)!=(retail_terms(other)&_RETAIL_EDITION):continue
        if {**physical_specs(title),**general_specs(title)}!={**physical_specs(other),**general_specs(other)}:continue
        if capacities(title)!=capacities(other) or package_key(card)!=package_key(anchor):continue
        return True
    return False


def reconcile_discovered_listings(job):
    """Reuse the original shop ledger before launching another model query.
    A known compatible model is identified elsewhere by positive evidence;
    the local card must still identify the same model/category without conflict.
    """
    from .mobile_cloud import selection_model_targets,exact_discovered_listing,SHOP_IDS,merge_market_offers
    ledgers=job.get("_listing_ledgers",{})
    seen=job.setdefault("_ledger_reconciled",set())
    max_days=job.get("policy",{}).get("max_days",3)
    for shop,query,code in selection_model_targets(job):
        cards=ledgers.get(shop)
        if not cards or (shop,query,code) in seen:continue
        seen.add((shop,query,code))
        def matches(q,title):return exact_discovered_listing(job["query"],code,title)
        rows=candidates(cards,query,SHOP_IDS[shop],matches,
            card_matches=lambda q,c:discovered_card_match(job,code,c,target_query=query))
        timely=[c for c in rows if (d:=days(c.get("delivery_hint"))) is not None and 0<=d<=max_days]
        late=[c for c in rows if (d:=days(c.get("delivery_hint"))) is not None and d>max_days]
        picks=timely[:1]+late[:1]
        if timely:
            fastest=min(timely,key=lambda c:(days(c.get("delivery_hint")),c["price"]))
            if days(fastest.get("delivery_hint"))<days(timely[0].get("delivery_hint")):picks.append(fastest)
        # A contradicted/checked product must not be reintroduced by the raw
        # listing cache. The positive card evidence remains listing-only.
        detail=job.get("_detail_cache",{}).get(shop,{})
        existing={o.get("url") for o in job["offers"] if o.get("market_id")==shop}
        reused=0
        for c in picks:
            url=c["url"]
            if url in existing or canonical(url) in job.get("_identity_rejected_urls",{}).get(shop,set()):continue
            page=detail.get(url)
            if isinstance(page,dict) and page.get("state")=="ok":
                heading=page.get("heading") or page.get("title") or ""
                checked_card={**page,"title":heading,"context":page.get("detail_text") or page.get("text","")}
                if not discovered_card_match(job,code,checked_card,target_query=query):continue
                verified=trusted_detail_price(shop,page) and days(page.get("detail_delivery")) is not None
                row=offer(shop,c,verified,page)
            else:row=offer(shop,c)
            job["offers"].append({**row,"matched_selection_model":code,"identity_evidence":"corroborated_model_listing"})
            reused+=1
        if reused:
            merge_market_offers(job,shop)
            audit=job["markets"][shop].setdefault("audit",{})
            audit["reused_model_listings"]=audit.get("reused_model_listings",0)+reused




def retrieval_acceptance(market):
    """Evidence of the first price-sorted page, not proof of a minimum."""
    audit=market.get("audit",{})
    engines=[audit]
    for name in ("fast","deep"):
        if isinstance(audit.get(name),dict):engines.append(audit[name])
    for engine in engines:
        html=engine.get("public_html",engine)
        if isinstance(html,dict) and html.get("source")=="public_html":
            if html.get("first_page_available") and 1 in html.get("pages_visited",[]) and html.get("sort_requested"):
                return True
        if engine.get("sort_ui_confirmed") is True and engine.get("browser_page_path") not in ("/showcaptcha",None) and engine.get("dom_snapshots",0)>0:
            return True
    return False


def retrieval_gap(market):
    """Report a known first-page gap even if another page yielded offers."""
    if retrieval_acceptance(market):return ""
    audit=market.get("audit",{})
    engines=[audit]+[audit[k] for k in ("fast","deep") if isinstance(audit.get(k),dict)]
    for engine in engines:
        html=engine.get("public_html",engine)
        if isinstance(html,dict) and html.get("source")=="public_html" and html.get("first_page_available") is False:
            return "first_price_page_missing"
    return ""


