"""Offline category evidence benchmark. Never used to publish an offer.

Run against the existing packaged model. Evaluate the requested sold object
separately from brand/model names; record positive and negative examples.
"""
import asyncio
import json
from .semantic_identity import _scores

CASES = [
    ("лезвия", "Сменные кассеты для бритья с 5 лезвиями, 2 шт", True),
    ("лезвия", "Сменные кассеты для бритья, 4 шт", True),
    ("лезвия", "Станок для бритья с 5 лезвиями и сменной кассетой в комплекте", False),
    ("лезвия", "Пена для бритья с алоэ", False),
    ("картридж", "Сменная чернильная кассета для принтера, 2 шт", True),
    ("картридж", "Принтер с комплектом картриджей", False),
    ("наушники", "Беспроводная гарнитура с двумя наушниками", True),
    ("наушники", "Футляр для беспроводных наушников", False),
    ("аккумулятор", "Сменная батарея для электроинструмента", True),
    ("аккумулятор", "Шуруповерт с аккумулятором в комплекте", False),
    ("фильтр", "Сменный фильтрующий элемент для пылесоса", True),
    ("фильтр", "Пылесос с HEPA-фильтром", False),
]


async def main():
    report = []
    for query, title, expected in CASES:
        values = (await asyncio.to_thread(_scores, query, [{"title": title, "context": ""}]))[0]
        score = values[0] - max(values[1:3])
        report.append({"query": query, "title": title, "expected": expected,
                       "title_scores": values[:3], "context_scores": values[3:],
                       "margin": score})
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    positives = [x["margin"] for x in report if x["expected"]]
    negatives = [x["margin"] for x in report if not x["expected"]]
    print("SOLD_OBJECT_SEPARATION", json.dumps({
        "positive_min": min(positives), "negative_max": max(negatives),
        "strictly_separable": min(positives) > max(negatives)
    }), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
