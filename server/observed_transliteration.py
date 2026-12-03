"""Catalog-derived transliteration proposals, never a product acceptance gate.

Do not maintain product, brand or model dictionaries. The phonetic skeleton
is deliberately lossy, so proposals require multiple independent title
observations, two distinct cross-script name spans and an unchanged anchor.
The original requested object and all numeric constraints remain in the query.
"""
import re
from collections import defaultdict
from itertools import combinations

_CYR = dict(zip("абвгдежзийклмнопрстуфхцчшщъыьэюя",
                ("a","b","v","g","d","e","j","z","i","y","k","l","m","n",
                 "o","p","r","s","t","u","f","h","ts","ch","sh","shch","",
                 "y","","e","yu","ya")))
_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def phonetic_key(value):
    text = value.casefold().replace("ё", "е")
    text = "".join(_CYR.get(c, c) for c in text)
    # General English orthographic approximations, not known product names.
    text = re.sub(r"sch", "sh", text)
    text = re.sub(r"ph", "f", text)
    text = re.sub(r"g(?=[eiy])", "j", text)
    text = re.sub(r"c(?=[eiy])", "s", text)
    text = text.replace("qu", "k").replace("c", "k").replace("x", "ks")
    text = re.sub(r"(.)\1+", r"\1", text)
    return re.sub(r"[^a-z]|[aeiouy]", "", text)


def _anchor(word, title_words):
    if word in title_words:
        return True
    # Inflected forms may differ by a short ending. This is only evidence
    # for spelling discovery, not evidence that the object itself is sold.
    return (len(word) >= 5 and word.isalpha() and
            any(t.isalpha() and t.startswith(word) and 0 < len(t)-len(word) <= 3
                for t in title_words))


def propose_from_cards(query, cards, *, ignored=()):
    parts = list(_WORD.finditer(query))
    words = [p.group().casefold().replace("ё","е") for p in parts]
    if not 3 <= len(words) <= 10:
        return "", 0
    ignored = set(ignored)
    spans = defaultdict(list)
    for i in range(len(words)):
        for end in range(i+1, min(i+3, len(words))+1):
            segment = words[i:end]
            if not all(re.fullmatch(r"[а-я]+", w) for w in segment):
                break
            key = phonetic_key("".join(segment))
            if len(key) >= 3:
                spans[key].append((i,end))
    proposals = defaultdict(set)
    for card in cards:
        url = str(card.get("url") or "")
        if not url:
            continue
        tokens = _WORD.findall(str(card.get("title") or ""))
        title_words = {t.casefold().replace("ё","е") for t in tokens}
        options = set()
        for token in tokens:
            if not re.fullmatch(r"[A-Za-z]{4,40}", token):
                continue
            for i,end in spans.get(phonetic_key(token), []):
                options.add((i,end,token.casefold()))
        # Two independent name spans are required. A single phonetic match
        # can confuse an ordinary word with a brand.
        for left,right in combinations(sorted(options),2):
            if left[1] > right[0] or left[2] == right[2]:
                continue
            keep = [w for i,w in enumerate(words)
                    if not (left[0] <= i < left[1] or right[0] <= i < right[1])
                    and w not in ignored and not w.isdecimal()]
            if not keep or not all(_anchor(w,title_words) for w in keep):
                continue
            candidate = query
            for i,end,value in (right,left):
                candidate = candidate[:parts[i].start()] + value + candidate[parts[end-1].end():]
            proposals[candidate].add(url)
    supported = [(candidate,len(urls)) for candidate,urls in proposals.items() if len(urls)>=3]
    if len(supported) != 1:
        return "", 0
    return supported[0]
