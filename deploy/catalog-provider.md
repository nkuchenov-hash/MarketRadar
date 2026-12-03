# Optional catalog provider (ParserData)

The normal storefront and Ozon sidecar configuration remains unchanged. This
adapter is off by default. It runs in automatic WB/Market searches only when
the operator sets both:

- `MARKETRADAR_CATALOG_PROVIDER=parserdata`
- `MARKETRADAR_PARSERDATA_TOKEN` (server-side secret; never commit or expose it)

The search endpoint returns catalog cards. A card without a delivery date
is an observation only, not an eligible offer. Dates in catalog cards have
no verified region unless separately enriched. Coverage is always partial.

For optional additional billable offer lookups, the operator must also set:

- `MARKETRADAR_PARSERDATA_OFFERS=true`
- `MARKETRADAR_PARSERDATA_REGION` (actual configured provider region ID)
- `MARKETRADAR_PARSERDATA_MAX_OFFER_LINKS` (positive maximum number of links
  submitted for enrichment per provider search, per marketplace)

This budget is not a global search timeout or a proof of minimum price.
The audit reports how many links were omitted because of the budget.
If region enrichment is enabled, only returned offers for that exact region
with a known delivery date enter comparison. A price and delivery date
must be from the same offer. Conditional card prices remain separate.

These responses are provider evidence, not proof of the price visible on
a storefront detail page or at checkout. The adapter does not replace
direct storefront verification. No paid calls run in automated tests.

API reference: https://parserdata.ru/docs.html

Live acceptance requires authorized credentials, a region, approved budget,
and comparison against actual marketplace offers. No credentials or paid
requests are needed for the offline mock tests.
