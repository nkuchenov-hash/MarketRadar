"""Public-storefront integration smoke. No mocked prices or customer credentials."""
import asyncio,json,sys,time
from pathlib import Path
from server import mobile_cloud as m

def retrieval_acceptance(market):
    """Smoke usability is not evidence that the cheapest page was read."""
    audit=market.get("audit",{})
    engines=[audit]
    for name in ("fast","deep"):
        if isinstance(audit.get(name),dict):engines.append(audit[name])
    observations=[]
    for engine in engines:
        html=engine.get("public_html",engine)
        if isinstance(html,dict) and html.get("source")=="public_html":
            observations.append(bool(html.get("first_page_available")) and 1 in html.get("pages_visited",[]) and bool(html.get("sort_requested")))
        if engine.get("sort_ui_confirmed") is True and engine.get("browser_page_path")!="/showcaptcha" and engine.get("dom_snapshots",0)>0:
            observations.append(True)
    return any(observations)


async def main():
    shop=sys.argv[1]
    query=sys.argv[2]
    start=time.monotonic()
    job=m.start_job(query,[shop],max_days=3,search_mode="auto")
    jid=job["id"]
    task=m.TASKS[jid]
    first=None
    while not task.done():
        await asyncio.wait([task],timeout=.25)
        status=m.job_status(jid)
        if first is None and any(type(o.get("delivery_days")) is int and 0<=o["delivery_days"]<=3 for o in status["offers"]):
            first=round(time.monotonic()-start,3)
    await task
    status=m.job_status(jid)
    offers=status["offers"]
    timely=[o for o in offers if type(o.get("delivery_days")) is int and 0<=o["delivery_days"]<=3]
    report={"shop":shop,"query":query,"seconds":round(time.monotonic()-start,3),
            "first_timely_seconds":first,"state":status["state"],"market":status["markets"][shop],
            "offers":offers,"observed_candidates":status.get("observed_candidates",[]),
            "unresolved":status.get("unresolved_candidates",[]),"errors":status["errors"],
            "usable":bool(timely),"first_price_page_observed":retrieval_acceptance(status["markets"][shop]),"manual_price_parity_verified":False}
    Path("live-search-evidence.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k not in ("observed_candidates","unresolved")},ensure_ascii=False),flush=True)
    # Smoke gate only; titles, price provenance and checkout region still
    # require independent manual review before commercial acceptance.
    return 0 if timely and status["state"]=="finished" and report["first_price_page_observed"] else 2
if __name__=="__main__":
    sys.exit(asyncio.run(main()))
