"""Experimental publication boundary for independently collected offers.

This deliberately does not change discovery, prices, delivery, or the Ozon
transport. It cannot prove recall: legacy candidate pruning still happens
upstream. Raw market observations are not confirmed offers.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict
from . import gigachat_identity


def evidence(job, offer):
    query=str(job.get("original_query") or job.get("query") or "")[:500]
    title=str(offer.get("title") or "")[:350]
    observed=job.get("_observed_catalog",{}).get((offer.get("market_id"),offer.get("url")),{})
    # Never attach another product's description, even if the URL was reused.
    context=str(observed.get("_identity_context") or "")[:1800] if observed.get("title")==title else ""
    return (query, title, context)


def pending(job):
    ledger=job.get("_publication_identity",{})
    by_market=defaultdict(list)
    for offer in sorted(job.get("offers",[]),key=lambda o:(o.get("price",0),o.get("market_id",""))):
        key=evidence(job,offer)
        if key not in ledger:
            by_market[offer.get("market_id","")].append(key)
    # Interleave stores, avoiding starvation by a cheaper category or store.
    seen=set()
    out=[]
    while by_market and len(out)<gigachat_identity.BATCH:
        for market in list(by_market):
            key=by_market[market].pop(0)
            if not by_market[market]:
                del by_market[market]
            if key not in seen:
                seen.add(key)
                out.append(key)
                if len(out)==gigachat_identity.BATCH:
                    break
    return out


async def refresh(job):
    if job.get("_publication_identity_error"):
        return False
    batch=pending(job)
    if not batch:
        return False
    try:
        # Fixed client endpoint and rate/budget guards are shared with the
        # semantic adapter. No URL, cookie, price or account data in the prompt.
        values=await gigachat_identity._instance().classify(
            [(q,{"title":t,"context":c}) for q,t,c in batch])
        if len(values)!=len(batch) or any(v not in ("match","reject","unclear") for v in values):
            raise gigachat_identity.IdentityUnavailable("Incomplete publication decisions")
        job.setdefault("_publication_identity",{}).update(zip(batch,values))
    except Exception as exc:
        # Fail closed for new evidence. No automatic retries or paid fallback.
        # Previously confirmed, unchanged evidence remains available.
        job["_publication_identity_error"]=type(exc).__name__
        return False
    return True


async def run(job, discovery_done):
    while True:
        if job.get("_publication_identity_error"):
            return
        if await refresh(job):
            continue
        if discovery_done.is_set():
            return
        await asyncio.sleep(.25)


def visible(job):
    ledger=job.get("_publication_identity",{})
    return [
        {**offer,"identity_verified_ai":True,"identity_evidence":"gigachat_publication"}
        for offer in job.get("offers",[]) if ledger.get(evidence(job,offer))=="match"
    ]


def market_status(job, offers):
    ledger=job.get("_publication_identity",{})
    output={}
    for shop,state in job.get("markets",{}).items():
        raw=[o for o in job.get("offers",[]) if o.get("market_id")==shop]
        shown=[o for o in offers if o.get("market_id")==shop]
        decisions=[ledger.get(evidence(job,o)) for o in raw]
        unconfirmed=sum(v!="match" for v in decisions)
        error=job.get("_publication_identity_error")
        status={**state,
            "best_found":min((o["price"] for o in shown),default=0),
            "best_verified":min((o["price"] for o in shown if o.get("verified_detail")),default=0),
            "identity_publication":{"matched":sum(v=="match" for v in decisions),
                "rejected":sum(v=="reject" for v in decisions),
                "unclear":sum(v=="unclear" for v in decisions),
                "pending":sum(v is None for v in decisions),
                "error":error}}
        if error or unconfirmed:
            status["coverage_complete"]=False
            if state.get("state") in ("complete","partial"):
                status["state"]="checking" if job.get("state")=="running" and not error and any(v is None for v in decisions) else "partial"
            status["message"]=("Подтверждённых предложений: "+str(len(shown))+
                               "; проверка соответствия неполная")
        output[shop]=status
    return output
