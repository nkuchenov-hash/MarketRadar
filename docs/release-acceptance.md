# MarketRadar release acceptance — 2 December 2026

This checklist tracks release gates, not a calendar estimate.

1. Identity and purchase evidence: eliminate fabricated title/price assumptions; preserve price/delivery provenance; keep originals, declared compatible products and unknowns separate; verify independently observed same-model records. Run all old regressions and new holdouts. Do not waive unresolved semantic tests.
2. Retrieval stability and speed: measure first usable offer and total duration; repeated real WB/Market requests, deployed Ozon service requests; distinguish access denial from an empty result. Never enforce a shopper-wide elapsed-time deadline. No bypass of access restrictions.
3. Deployment: use existing scoped backend deployment channel; new worker modules and any additional server mounts require administrator-authorized update. Do not extend release privileges implicitly or claim a code commit is deployed.
4. Production acceptance: simultaneous three-store search for varied queries, including exact model, descriptive category, misspellings, consumables, low-priced items, package/net content, accessories requested vs accessories returned. Inspect offer identity, price condition, delivery region and completeness. No publication as ready until these gates pass.

Current evidence: latest fully checked Python suite before typed-ledger changes had 193 passing and 11 failing tests. Four previous fixtures were corrected to require actual purchase-price provenance and preserve literal URL evidence; remaining semantic gaps are not waived. Node Ozon no-total-deadline changes passed isolated fixtures but are not installed on VPS. WB live public tests remain intermittent; Market and existing deployed Ozon have returned usable results. Current branch is not production.
