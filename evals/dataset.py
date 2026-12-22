"""Reads a file of tasks and refuses anything unclear. The first line describes the file."""
import hashlib
import json
import random
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

PATH = Path(__file__).parent / "datasets" / "routing-v1.jsonl"
SCHEMA = 1
CATEGORIES = ("coding", "maths", "extraction", "summarization", "support")
DIFFICULTIES = ("easy", "medium", "hard")
METHODS = ("exact", "number", "json", "choice", "mentions", "human")


class Invalid(ValueError):
    pass


@dataclass(frozen=True)
class Task:
    id: str
    family: str  # tasks made from one idea; a family is never in training and test at once
    category: str
    difficulty: str
    input: str
    reference: object
    grading: dict = field(hash=False)
    max_tokens: int = 100

    @property
    def method(self):
        return self.grading["method"]


@dataclass(frozen=True)
class Dataset:
    about: dict
    tasks: list
    digest: str


def _check(row, line):
    def wrong(what):
        raise Invalid(f"line {line}: {what}")
    missing = {"id", "family", "category", "difficulty", "input", "reference", "grading", "max_tokens"} ^ set(row)
    if missing:
        wrong(f"missing or unknown fields: {', '.join(sorted(missing))}")
    for name in ("id", "family", "input"):
        if not isinstance(row[name], str) or not row[name].strip():
            wrong(f"{name} is empty")
    if row["category"] not in CATEGORIES:
        wrong(f"unknown category {row['category']!r}")
    if row["difficulty"] not in DIFFICULTIES:
        wrong(f"unknown difficulty {row['difficulty']!r}")
    how = row["grading"]
    if not isinstance(how, dict) or how.get("method") not in METHODS:
        wrong("unknown grading method")
    if how["method"] == "choice" and row["reference"] not in how.get("options", ()):
        wrong("the reference is not one of the options")
    if how["method"] != "human" and row["reference"] in (None, "", [], {}):
        wrong("a checked task needs a reference")
    if not isinstance(row["max_tokens"], int) or not 1 <= row["max_tokens"] <= 4000:
        wrong("max_tokens must be between 1 and 4000")
    return Task(**row)


def load(path=PATH) -> Dataset:
    raw = Path(path).read_bytes()
    lines = [x for x in raw.decode().splitlines() if x.strip()]
    try:
        about, *rows = [json.loads(x) for x in lines]
    except ValueError as e:
        raise Invalid(f"not a file with one JSON object per line: {e}") from e
    if about.get("schema") != SCHEMA or not about.get("version"):
        raise Invalid(f"the first line must name schema {SCHEMA} and a version")
    tasks = [_check(row, i) for i, row in enumerate(rows, 2)]
    seen = set()
    for t in tasks:
        if t.id in seen:
            raise Invalid(f"duplicate id {t.id}")
        seen.add(t.id)
    return Dataset(about, tasks, hashlib.sha256(raw).hexdigest())


def split(tasks, seed):
    """Half of the families of each category for learning, the others for the test."""
    families = defaultdict(set)
    for t in tasks:
        families[t.category].add(t.family)
    rng, train = random.Random(seed), set()
    for category in sorted(families):
        names = sorted(families[category])
        rng.shuffle(names)
        train.update(names[:len(names) // 2])
    return [t for t in tasks if t.family in train], [t for t in tasks if t.family not in train]
