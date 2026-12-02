# Product taxonomy and evidence retrieval

Source: https://github.com/Shopify/product-taxonomy (MIT), pinned v2026-11.
The qualification workflow downloads the English/Russian categories and checks
SHA-256 before building a local index. Retain the upstream license when
redistributing the taxonomy. No restricted marketplace contest data is used.

The taxonomy supplies candidate category IDs, not product identities.
Structured marketplace category fields can map onto the same IDs in both
languages. Ambiguous leaf names remain a set; missing metadata stays unknown.
No category similarity alone may accept, reject, or set a price frontier.

Next integration boundary: use categories as retrieval/ranking evidence, retain
original query constraints, separately extract sold object, brand/model,
package quantity and explicitly declared compatibility. Obtain synonyms from
actual catalog evidence or a qualified language model, not hardcoded lists.
A category label does not prove a specific product is compatible or identical.
Keep real marketplace fixtures and category-disjoint holdout sets separate
from training. Measure cheapest-offer recall, false exact matches, latency,
delivery coverage and cross-market compatibility before release.

This change is an independent qualification prototype, not an enabled
production classifier. The real taxonomy probe reports candidate categories
and latency; it does not claim semantic accuracy without human review.

A configured local snapshot now provides optional inspection context from two or more distinct, agreeing, independently matched cards. Exact category mapping uses an inverted index. Category signals cannot change identity decisions, candidate eligibility or price ordering. Cross-script spelling variants are separately used for one bounded retry on an empty accessible market; the original query remains the identity gate.
