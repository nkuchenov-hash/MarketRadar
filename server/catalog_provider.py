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
    policy = job.get("policy", {})
    max_days = policy.get("max_days", 3)
    def publish():
        valid = [x for x in ledger.values() if strong_retail_listing_identity(job["query"], x)]
        timely = [x for x in valid if x["delivery_days"] is not None and x["delivery_days"] <= max_days]
        best = min((x["price"] for x in timely), default=0)
        late = [x for x in valid if x["delivery_days"] is not None and x["delivery_days"] > max_days
                and policy.get("allow_late") and best
                and x["price"] * 100 <= best * (100-policy.get("discount_percent", 20))]
        eligible = timely + late
        job["offers"][:] = [o for o in job["offers"] if o.get("market_id") != shop] + [
            {"market_id": shop, "url": x["url"], "title": x["title"], "price": x["price"],
             "listing_price": x["price"], "brand": x["brand"], "image_url": x["image_url"],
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
        state.update(state="partial" if ledger else "error", phase="done",
                     message="Каталог внешнего источника: " + str(len(ledger)))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        state.update(state="partial" if ledger else "error", phase="done",
                     failure_type=type(exc).__name__, message="Внешний источник недоступен")
