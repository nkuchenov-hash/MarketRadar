"""Offline bilingual category retrieval; suggestions, never identity verdicts.

Shopify taxonomy is loaded from a pinned, independently licensed snapshot.
No network access, product-specific dictionaries or per-query model calls.
"""
from collections import Counter, defaultdict
from functools import lru_cache
import gzip
import json
import math
import os
import re
import unicodedata

def words(value):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold().replace("ё","е"))

def features(value):
    out = set()
    for word in words(value):
        if len(word) < 3 or word.isdecimal():
            continue
        out.add("w:" + word)
        out.update("g:" + word[i:i+3] for i in range(len(word)-2))
    return out

def read_categories(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as file:
        doc = json.load(file)
    result = {}
    for vertical in doc["verticals"]:
        for row in vertical["categories"]:
            key = row["id"]
            full = row["full_name"]
            if not isinstance(key, str) or not isinstance(full, str) or not full:
                raise ValueError("Invalid taxonomy row")
            if key in result:
                raise ValueError("Duplicate taxonomy ID")
            result[key] = full
    if not result:
        raise ValueError("Empty taxonomy")
    return result

class CategoryIndex:
    def __init__(self, languages):
        self.labels = {}
        self.paths = {}
        self.postings = defaultdict(list)
        self.idf = {}
        self.length = {}
        for lang, categories in languages.items():
            for key, path in categories.items():
                self.labels.setdefault(key, {})[lang] = path
                leaf = path.rsplit(" > ", 1)[-1]
                fs = features(leaf)
                doc = (key,lang)
                self.paths[doc] = path
                self.length[doc] = max(1,len(fs))
                for f in fs:
                    self.postings[f].append(doc)
        for f, docs in self.postings.items():
            self.idf[f] = math.log1p(len(self.paths) / len(docs)) * (2 if f.startswith("w:") else 1)

    def rank(self, text, limit=8):
        if not isinstance(text,str) or not text or limit <= 0:
            return []
        query = features(text[:500])
        scores = defaultdict(float)
        for f in sorted(query):
            for doc in self.postings.get(f, ()):
                scores[doc] += self.idf[f]
        by_id = {}
        for doc, score in scores.items():
            key, lang = doc
            # Normalize by category label length. Unmatched query words may
            # be a brand/model and must not automatically exclude a category.
            score /= math.sqrt(self.length[doc])
            by_id[key] = max(score, by_id.get(key, 0))
        return [{"category_id":key,"labels":dict(self.labels[key]),"score":round(score,6)}
                for key,score in sorted(by_id.items(),key=lambda x:(-x[1],x[0]))[:limit]]

    def exact_ids(self, text):
        """Map an explicit category field across languages, not a title."""
        needle = words(text)
        if not needle:
            return []
        # Path-qualified category fields disambiguate duplicated leaf labels.
        full = {key for (key,_), path in self.paths.items() if words(path)==needle}
        if full:
            return sorted(full)
        return sorted({key for (key,_), path in self.paths.items()
                       if words(path.rsplit(" > ",1)[-1])==needle})

@lru_cache(maxsize=2)
def load_index(ru_path,en_path):
    ru, en = read_categories(ru_path), read_categories(en_path)
    if ru.keys() != en.keys():
        raise ValueError("Taxonomy locales disagree on IDs")
    return CategoryIndex({"ru":ru,"en":en})

def configured_index():
    ru = os.getenv("MARKETRADAR_TAXONOMY_RU", "")
    en = os.getenv("MARKETRADAR_TAXONOMY_EN", "")
    if not ru or not en:
        return None
    return load_index(ru,en)

def category_evidence(index, query, card):
    """The card category is usable only if it is structured store evidence."""
    hypotheses = index.rank(query)
    label = card.get("category")
    if card.get("identity_metadata_source") != "product_record" or not isinstance(label,str):
        ids = []
    else:
        ids = index.exact_ids(label)
    return {"query_category_hypotheses": hypotheses, "observed_category_ids":ids,
            "category_overlap":sorted(set(ids)&{r["category_id"] for r in hypotheses}),
            "identity_verified":False}
