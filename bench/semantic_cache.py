"""Would a cache that also accepts SIMILAR questions be safe here? A study, not a feature.

Takes all pairs of checked tasks of the large dataset. A pair is a dangerous hit if the texts are
similar enough for the cache but the right answers differ. Similarity: cosine of character trigrams,
which needs no model and no network. Sentence embeddings would give other numbers; they too place
"Rs 400" next to "Rs 900".

    python bench/semantic_cache.py
"""
import json
import sys
from collections import Counter

import numpy as np

from stack import ROOT

sys.path.insert(0, ROOT)
from evals import dataset, generate  # noqa: E402

LIMITS = (.80, .90, .95, .98)


def vectors(texts):
    grams = [Counter(t[i:i + 3] for i in range(len(t) - 2)) for t in (x.casefold() for x in texts)]
    place = {g: i for i, g in enumerate(sorted(set().union(*grams)))}
    m = np.zeros((len(texts), len(place)), dtype=np.float32)
    for row, counts in enumerate(grams):
        for g, n in counts.items():
            m[row, place[g]] = n
    return m / np.linalg.norm(m, axis=1, keepdims=True)


tasks = [t for t in dataset.load(generate.PATH).tasks if t.method != "human"]
v = vectors([t.input for t in tasks])
close = v @ v.T
answers = [json.dumps(t.reference, sort_keys=True) for t in tasks]
different = np.array([[a != b for b in answers] for a in answers])
above = np.triu(np.ones_like(different), 1).astype(bool)
out = {"tasks": len(tasks), "similarity": "cosine of character trigrams", "limits": {}}
for limit in LIMITS:
    hits = above & (close >= limit)
    wrong = int((hits & different).sum())
    # one request at a time: does its nearest earlier question lead to a wrong answer?
    served = bad = 0
    for i in range(1, len(tasks)):
        j = int(np.argmax(close[i, :i]))
        if close[i, j] >= limit:
            served += 1
            bad += answers[i] != answers[j]
    out["limits"][str(limit)] = {"similar_pairs": int(hits.sum()), "pairs_with_other_answers": wrong, "answered_from_cache": served,
                                 "of_these_wrong": bad, "wrong_pct": round(100 * bad / served, 1) if served else None}
print(json.dumps(out, indent=1))
with open(f"{ROOT}/bench/semantic_cache.json", "w") as f:
    json.dump(out, f, indent=1)
