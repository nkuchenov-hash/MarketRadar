"""Server-side offline semantic identity assessment of public product cards.

A local multilingual NLI model evaluates the title AND the available card text.
It is not a price estimator; missing evidence remains uncertain. No account
data, browser cookies or API key are sent to an external inference service.
"""
from __future__ import annotations

import asyncio
import os
import re
from functools import lru_cache
from pathlib import Path
import threading

_LOCK = threading.Lock()


def enabled(shop_id: str) -> bool:
    return shop_id in {v.strip() for v in os.getenv(
        "CLOUD_SEMANTIC_MARKETS", "").split(",") if v.strip()}


@lru_cache(maxsize=1)
def _runtime():
    import onnxruntime as ort
    from tokenizers import Tokenizer
    root = Path(os.getenv("CLOUD_SEMANTIC_MODEL_DIR", "/app/identity-model"))
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(root / "model.onnx"),
                                   sess_options=options,
                                   providers=["CPUExecutionProvider"])
    tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=256, strategy="only_first")
    tokenizer.enable_padding()
    return session, tokenizer


def _scores(query: str, cards: list[dict]):
    import numpy as np
    hypotheses = (
        f"Продаваемый предмет — это {query}.",
        f"Продаваемый предмет является аксессуаром или запчастью для {query}.",
        f"Продаваемый предмет является другим товаром, не {query}.",
    )
    out = []
    # One model instance, bounded CPU/memory and actual batched inference.
    with _LOCK:
        session, tokenizer = _runtime()
        names = {item.name for item in session.get_inputs()}
        for begin in range(0, len(cards), 8):
            pairs = []
            for card in cards[begin:begin+8]:
                title = str(card.get("title", ""))[:350]
                context = str(card.get("context", ""))[:1800]
                # Keep independent title and contextual evidence. In the real
                # NLI smoke test, appending a long explanatory phrase changed
                # the correct speaker to a false accessory classification.
                premise = f"В продаже: {title}."
                full = f"{title}. {context}"
                pairs.extend((text, hypothesis)
                             for text in (premise, full)
                             for hypothesis in hypotheses)
            encoded = tokenizer.encode_batch(pairs)
            ids = np.asarray([x.ids for x in encoded], dtype=np.int64)
            mask = np.asarray([x.attention_mask for x in encoded], dtype=np.int64)
            inputs = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in names:
                inputs["token_type_ids"] = np.asarray(
                    [x.type_ids for x in encoded], dtype=np.int64)
            logits = session.run(None, {k: v for k, v in inputs.items() if k in names})[0]
            values = np.exp(logits - logits.max(axis=1, keepdims=True))
            probs = values / values.sum(axis=1, keepdims=True)
            out.extend(tuple(float(p) for p in row)
                       for row in probs[:, 0].reshape(-1, 6))
    return out


# The classifier is not an authority on SKU identity. A literal heading is
# structural evidence, but can also name an item the seller does not include.
# Explicit exclusion grammar applies to the actual query, never a named SKU.
def _explicit_conflict(query: str, context: str) -> bool:
    from .core import normalize
    target = normalize(query)
    if not target:
        return False
    s = normalize(context)
    target = r"\b" + re.escape(target) + r"\b"
    return bool(re.search(
        r"(?:\bбез\s+" + target + r"|" +
        target + r"\s+не\s+(?:входит|включен[ао]?|поставляется)|" +
        r"\bне\s+является\s+" + target + r")", s))


def _positive(same: float, accessory: float, different: float) -> bool:
    return same >= .20 and same - accessory >= .12 and same - different >= .10


def _conflicting(same: float, accessory: float, different: float) -> bool:
    return max(accessory, different) >= same + .12


def _decide(query: str, card: dict, scores: tuple[float, ...]) -> str:
    from .core import normalize
    from .mobile_cloud import exact_product
    title, context = str(card.get("title", "")), str(card.get("context", ""))
    if not exact_product(query, title):
        return "reject"
    if _explicit_conflict(query, context):
        return "reject"
    ts, ta, td, cs, ca, cd = scores
    q, t = normalize(query), normalize(title)
    literal = bool(q and f" {q} " in f" {t} ")
    title_positive = _positive(ts, ta, td)
    context_positive = _positive(cs, ca, cd)
    # Disagreement requires better evidence. Neither a literal name nor a
    # product-specific phrase may override contradictory classifier evidence.
    if _conflicting(ts, ta, td) or _conflicting(cs, ca, cd):
        return "unclear"
    if title_positive or (literal and context_positive):
        return "match"
    return "unclear"


async def assess(query: str, cards: list[dict]) -> list[str]:
    """Evaluate each card with actual NLI and explicit product evidence.

    Match is a combined evidence decision, not a claim that NLI alone
    verified the product. Price is independently extracted from the store.
    """
    if not cards:
        return []
    scores = await asyncio.to_thread(_scores, query, cards)
    if len(scores) != len(cards):
        raise RuntimeError("Missing semantic decisions")
    return [_decide(query,card,row) for card,row in zip(cards,scores)]
