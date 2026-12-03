"""Optional licensed catalog source. Disabled by default; no automatic paid calls.

Uses the published ParserData cards API. A provider listing is never marked
as a storefront detail verification. No credentials are recorded in audits.
"""
import asyncio
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx

from .core import is_product_link

BASE = "https://apimarket.parserdata.ru/api/v2/cards"
DOMAINS = {"wb": ("wildberries.ru", "Wildberries"),
           "ym": ("market.yandex.ru", "Яндекс Маркет")}
PENDING = {"PENDING", "WAIT", "WAITING", "RUNNING", "IN_PROGRESS", "PROCESSING", "NEW"}


def enabled(shop):
    return (shop in DOMAINS
            and os.getenv("MARKETRADAR_CATALOG_PROVIDER", "").lower() == "parserdata"
            and bool(os.getenv("MARKETRADAR_PARSERDATA_TOKEN", "").strip()))


def normalize_card(shop, raw, today=None):
    from .retail_fast import amount, days
    if not isinstance(raw, dict) or shop not in DOMAINS:
        return None
    url, title = str(raw.get("link") or ""), str(raw.get("title") or "").strip()
    price = amount(raw.get("price"))
    if not is_product_link(DOMAINS[shop][1], url) or not title or not price:
        return None
    today = today or datetime.now(ZoneInfo("Europe/Moscow")).date()
    label = str(raw.get("delivery_date") or "").strip()
    delta = days(label, today=today)
    if delta is None and label:
        try:
            target = date.fromisoformat(label)
            delta = (target - today).days
        except ValueError:
            pass
    if delta is not None and delta < 0:
        delta = None
    return {"url": url, "title": title, "price": price,
            "brand": str(raw.get("brand") or ""), "image_url": str(raw.get("image") or ""),
            "delivery_hint": label if delta is not None else "", "delivery_days": delta,
            "source": "catalog_provider", "price_condition": "",
            "provider": "parserdata"}


def delivery_lookup_config():
    """Additional billable calls require a distinct opt-in and explicit region/budget."""
    if os.getenv("MARKETRADAR_PARSERDATA_OFFERS", "").lower() not in ("1", "true"):
        return None
    try:
        region = int(os.environ["MARKETRADAR_PARSERDATA_REGION"])
        limit = int(os.environ["MARKETRADAR_PARSERDATA_MAX_OFFER_LINKS"])
    except (KeyError, ValueError):
        return None
    return (region, limit) if region > 0 and limit > 0 else None


def normalize_offer_group(shop, group, region, original, today=None):
    """Use one real offer's own price/date pair; never mix different sellers."""
    from .retail_fast import amount
    if not isinstance(group, dict) or group.get("status") != "OK":
        return []
    if group.get("domain") != DOMAINS[shop][0] or group.get("region") != region:
        return []
    if group.get("link") != original["url"]:
        return []
    data = group.get("data") or {}
    if not isinstance(data, dict) or data.get("out_of_stock") or data.get("not_found"):
        return []
    results = []
    for offer in group.get("offers") or []:
        if not isinstance(offer, dict) or not amount(offer.get("price")):
            continue
        quantity = offer.get("quantity")
        if type(quantity) in (int,float) and quantity <= 0:
            continue
        card = normalize_card(shop, {
            "link": original["url"], "title": data.get("title") or original["title"],
            "brand": data.get("brand") or original["brand"],
            "image": data.get("image") or original["image_url"],
            "price": offer["price"], "delivery_date": offer.get("delivery_date"),
        }, today)
        if card is None or card["delivery_days"] is None:
            continue
        card.update(provider_region=region, provider_offer=True,
                    listing_price=original["price"], seller=str(offer.get("shop") or ""),
                    card_price=amount(offer.get("card_price")) or None)
        results.append(card)
    return results


async def provider_delivery_rows(client, job, shop, cards, region, audit, on_page=None):
    """Submit one paid batch, paginate results without repeating the submission."""
    if not cards or job.get("state") != "running":
        return []
    endpoint = BASE.rsplit("/", 1)[0] + "/offers"
    originals = {c["url"]: c for c in cards}
    response = await client.post(endpoint + "/", json={
        "products": [{"link": url} for url in originals], "regions": [region]})
    response.raise_for_status()
    task = response.json().get("task_id")
    if type(task) is not int or task <= 0:
        raise ValueError("invalid provider offer task")
    page = 1
    rows = []
    while job.get("state") == "running":
        response = await client.get(endpoint + "/" + str(task), params={"page": page})
        response.raise_for_status()
        payload = response.json()
        status = str(payload.get("status") or "").upper()
        if status in PENDING:
            await asyncio.sleep(3)
            continue
        if status != "OK" or not isinstance(payload.get("results"), list):
            raise ValueError("provider offer result unavailable")
        page_rows = []
        for group in payload["results"]:
            if not isinstance(group, dict):
                continue
            original = originals.get(group.get("link"))
            if original:
                page_rows.extend(normalize_offer_group(shop, group, region, original))
        rows.extend(page_rows)
        audit["offer_pages"] = page
        if on_page is not None:
            on_page(page_rows)
        if not payload.get("next"):
            break
        page += 1
    return rows


async def run_catalog_provider(job, state, shop):
    from .retail_fast import observe_catalog_card
    from .mobile_cloud import strong_retail_listing_identity
    state.update(state="searching", phase="listing", coverage_complete=False,
                 audit={"source": "catalog_provider", "provider": "parserdata", "pages": 0})
    if not enabled(shop):
        state.update(state="error", phase="done", failure_type="provider_not_configured")
        return
    token = os.environ["MARKETRADAR_PARSERDATA_TOKEN"].strip()
    ledger = {}
    regional_rows = []
    config = delivery_lookup_config()
    policy = job.get("policy", {})
    max_days = policy.get("max_days", 3)
    def publish():
        valid = [x for x in ledger.values() if strong_retail_listing_identity(job["query"], x)]
        # A configured region is a hard evidence boundary: never fall back to
        # dates from an unspecified region or restore out-of-stock products.
        priced = ([r for r in regional_rows if strong_retail_listing_identity(job["query"], r)]
                  if config else valid)
        timely = [x for x in priced if x["delivery_days"] is not None and x["delivery_days"] <= max_days]
        best = min((x["price"] for x in timely), default=0)
        late = [x for x in priced if x["delivery_days"] is not None and x["delivery_days"] > max_days
                and policy.get("allow_late") and best
                and x["price"] * 100 <= best * (100-policy.get("discount_percent", 20))]
        eligible = timely + late
        job["offers"][:] = [o for o in job["offers"] if o.get("market_id") != shop] + [
            {"market_id": shop, "url": x["url"], "title": x["title"], "price": x["price"],
             "listing_price": x.get("listing_price", x["price"]), "brand": x["brand"], "image_url": x["image_url"],
             "provider_region": x.get("provider_region"), "seller": x.get("seller", ""),
             "card_price": x.get("card_price"),
             "delivery": x["delivery_hint"], "delivery_days": x["delivery_days"],
             "identity_evidence": "exact_title_model_and_specs", "identity_verified_ai": False,
             "verified_detail": False, "source": "catalog_provider",
             "note": "Цена и доставка из лицензированного API; страница магазина не проверена"}
            for x in eligible]
        state.update(candidates=len(ledger), matching_cards=len(valid),
                     best_found=min((x["price"] for x in eligible), default=0),
                     best_verified=0)
    try:
        async with httpx.AsyncClient(headers={"Authorization": "Token " + token},
                                     timeout=20, follow_redirects=False, trust_env=False) as client:
            response = await client.post(BASE + "/", json={"products": [{"name": job["query"]}],
                                                           "domain": [DOMAINS[shop][0]]})
            response.raise_for_status()
            task = response.json().get("task_id")
            if type(task) is not int or task <= 0:
                raise ValueError("invalid provider task")
            page = 1
            while job.get("state") == "running":
                response = await client.get(BASE + "/" + str(task), params={"page": page})
                response.raise_for_status()
                payload = response.json()
                status = str(payload.get("status") or "").upper()
                if status in PENDING:
                    await asyncio.sleep(3)
                    continue
                if status != "OK" or not isinstance(payload.get("results"), list):
                    raise ValueError("provider result unavailable")
                for group in payload["results"]:
                    if not isinstance(group, dict) or group.get("domain") != DOMAINS[shop][0] or group.get("status") != "OK":
                        continue
                    for raw in group.get("cards") or []:
                        card = normalize_card(shop, raw)
                        if card is None:
                            continue
                        ledger[card["url"]] = card
                        observe_catalog_card(job, shop, card)
                publish()
                state["audit"]["pages"] = page
                if not payload.get("next"):
                    break
                page += 1
            if config and job.get("state") == "running":
                region, limit = config
                candidates = sorted((x for x in ledger.values() if strong_retail_listing_identity(job["query"], x)), key=lambda x: x["price"])
                state["audit"].update(offer_region=region, offer_links_requested=min(limit, len(candidates)),
                                      offer_links_omitted=max(0, len(candidates)-limit))
                def accept_offer_page(rows):
                    if job.get("state") != "running":return
                    regional_rows.extend(rows)
                    publish()
                    if job["offers"]:
                        state["audit"].setdefault("first_offer_page",state["audit"].get("offer_pages"))
                await provider_delivery_rows(client, job, shop, candidates[:limit], region, state["audit"], on_page=accept_offer_page)
        state.update(state="partial" if ledger else "error", phase="done",
                     message="Каталог внешнего источника: " + str(len(ledger)))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        state.update(state="partial" if ledger else "error", phase="done",
                     failure_type=type(exc).__name__, message="Внешний источник недоступен")
