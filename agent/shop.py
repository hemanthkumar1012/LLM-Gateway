"""The facts the agent may use: a few example orders, the shop's policies and the refund rule."""
import math
import re
from collections import Counter
from pathlib import Path

ORDERS = {
    "1042": {"item": "Blue kurta", "price": 1499, "status": "in transit", "days_late": 5},
    "1077": {"item": "Steel water bottle", "price": 799, "status": "delivered damaged", "days_late": 0},
    "1090": {"item": "Running shoes", "price": 2999, "status": "delivered", "days_late": 0},
}

POLICIES = {p.stem: p.read_text().split("\n", 1)[1].strip()
            for p in sorted((Path(__file__).parent / "policies").glob("*.md"))}


def refund_for(order):
    """The amount comes from this rule and never from the model."""
    if order["status"] == "delivered damaged":
        return order["price"], "the item arrived damaged"
    if order["days_late"] > 3:
        return round(order["price"] * 0.10), f"the order is {order['days_late']} days late"
    return 0, ""


def words(text):
    # "delivered", "delivery" and "deliver" should count as the same word.
    return [re.sub(r"(ies|ed|ing|es|s|y)$", "", w) for w in re.findall(r"[a-z]{3,}", text.lower())]


def search_policies(question, limit=2):
    """BM25 ranking. For a handful of short pages this needs no embeddings and no extra service."""
    pages = {name: words(name + " " + text) for name, text in POLICIES.items()}
    average = sum(map(len, pages.values())) / len(pages)
    scores = Counter()
    for word in set(words(question)):
        found_in = sum(word in page for page in pages.values())
        rarity = math.log(1 + (len(pages) - found_in + 0.5) / (found_in + 0.5))
        for name, page in pages.items():
            n = page.count(word)
            scores[name] += rarity * n * 2.5 / (n + 1.5 * (0.25 + 0.75 * len(page) / average))
    return [name for name, score in scores.most_common(limit) if score > 0]
