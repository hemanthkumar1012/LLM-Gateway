"""The large dataset, worked out a second time. These checks read only the finished text of a task, and
use another way than evals/generate.py: programs are run, queries go to SQLite, sums are found by trying."""
import contextlib
import io
import itertools
import json
import re
import sqlite3
from collections import Counter
from datetime import date, datetime, timedelta

import pytest

from evals import dataset, generate
from evals.grading import grade, sample_answer

DATA = dataset.load(generate.PATH)
BY_FAMILY = {f: [t for t in DATA.tasks if t.family == f] for f in dict.fromkeys(t.family for t in DATA.tasks)}


def numbers(text):
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text)]


def ran(t):  # these programs come from our own generator
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(re.search(r"```python\n(.*)\n```", t.input, re.S)[1], {})
    return out.getvalue().strip()


def raised(t):
    try:
        ran(t)
    except Exception as e:
        return type(e).__name__


def queried(t):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE orders (name, city, amount INTEGER)")
    db.executemany("INSERT INTO orders VALUES (?, ?, ?)", re.findall(r"^(\w+) \| (\w+) \| (\d+)$", t.input, re.M))
    return db.execute(re.search(r"```sql\n(.*)\n```", t.input, re.S)[1]).fetchone()[0]


def discount(t):
    price, *off = numbers(t.input)
    if t.input.startswith("After"):
        cut, end = price, off[0]
        return next(p for p in range(100, 7000, 100) if abs(p - p * cut / 100 - end) < 1e-6)
    for percent in off:
        price -= price * percent / 100
    return price


def journey(t):
    a, b = (datetime.strptime(x, "%H:%M") for x in re.findall(r"\d\d:\d\d", t.input))
    return ((b + timedelta(days="next day" in t.input)) - a).total_seconds() / 60


def equation(t):
    left, right = re.search(r"x: (.*?) = (.*?)\. ", t.input).groups()
    side = lambda s, x: eval(re.sub(r"(\d+)x", rf"\1*({x})", s))
    [x] = [x for x in range(-60, 60) if side(left, x) == side(right, x)]
    return x


def probability(t):
    red, blue = map(int, re.findall(r"\d+", t.input)[:2])
    draws = 1 + ("Two" in t.input) + 2 * ("Three" in t.input)
    every = list(itertools.combinations("r" * red + "b" * blue, draws))
    return round(sum(set(x) == {"r"} for x in every) / len(every), 3)


def area(t):
    n = [int(x) for x in numbers(t.input)]
    if "path" in t.input:  # count the squares of the path one by one
        a, b, w = n
        return sum(not (w <= x < w + a and w <= y < w + b) for x in range(a + 2 * w) for y in range(b + 2 * w))
    return n[0] * n[1] - (n[2] * n[3] if len(n) > 2 else 0)


def average(t):
    n = numbers(t.input)
    if t.input.startswith("The marks"):
        return sum(n) / len(n)
    count, mean, _, *marks = n
    return next(x for x in range(101) if abs((sum(marks) + x) / count - mean) < 1e-9)


def interest(t):
    money, rate, years = numbers(t.input)
    total = money
    for _ in range(int(years)):
        total += (total if "added" in t.input else money) * rate / 100
    return total if "added" in t.input else total - money


def work(t):
    n = numbers(t.input)
    if "machine" in t.input:
        return n[0] * n[1] * n[2]
    if "workers need" in t.input:
        return next(d for d in range(1, 100) if d * n[2] == n[0] * n[1])
    return next(h for h in range(1, 40) if abs(h / n[0] + h / n[1] - 1) < 1e-9)


def order(t):
    text = t.input.split("\n", 1)[1]
    name = re.search(r"(?:for|this is|My name is) (\w+)", text)[1]
    amount = re.search(r"make it (\d+)|need (\d+)|, (\d+) \w+s\.", text)
    return {"order": int(re.search(r"\b\d{4}\b", text)[0]), "name": name, "quantity": int(next(filter(None, amount.groups())))}


def meeting_day(t):
    day, month = re.search(r"(\d{1,2}) (\w+) 20|(?<=for )(\w+) (\d{1,2}),", t.input).group(1, 2)
    if not day:
        month, day = re.search(r"for (\w+) (\d{1,2}),", t.input).groups()
    d = datetime.strptime(f"{day} {month} {re.search(r'20\d\d', t.input)[0]}", "%d %B %Y").date()
    later = re.search(r"now (\d+) days later", t.input)
    return (date.fromordinal(d.toordinal() + int(later[1])) if later else d).isoformat()


def shopping(t):
    return {"items": sorted(re.split(r", | and ", re.search(r"Bring (.*?)\.", t.input)[1]))}


def open_amount(t):
    first, *rest = (int(x) for x in re.findall(r"Rs (\d+)", t.input))
    return first - sum(rest)


def address(t):
    lines = {j: m for _, j, m in re.findall(r"(\w+) looks after (\w+): (\S+)", t.input)}
    of = {n: m for n, _, m in re.findall(r"(\w+) looks after (\w+): (\S+)", t.input)}
    mail = lines[re.search(r"is for (\w+)\?|about (\w+) go", t.input).group(1) or re.search(r"about (\w+) go", t.input)[1]]
    if swap := re.search(r"This week (\w+) also does the work of (\w+)", t.input):
        assert of[swap[2]] == mail
        return of[swap[1]]
    return mail


def table(t):
    rows = {c: (int(a), int(b)) for c, a, b in re.findall(r"^(\w+),(\d+),(\d+)$", t.input, re.M)}
    if m := re.search(r"orders does (\w+) have", t.input):
        return rows[m[1]][1]
    if "most orders" in t.input:
        return sorted(rows.values(), key=lambda v: -v[1])[0][0]
    least = int(re.search(r"more than (\d+)", t.input)[1])
    return sum(b for _, b in rows.values() if b > least)


def home(t):
    text = t.input.split("\n", 1)[1]
    city, pin = re.search(r"city is (\w+) and the PIN code is (\d+)|Road, (\w+) (\d+)", text).group(1, 2)
    if not city:
        city, pin = re.search(r"Road, (\w+) (\d+)", text).groups()
    return {"city": city, "pin": int(pin)}


def latest(t):
    return max(re.findall(r"^(\d\d:\d\d) (\w+)$", t.input, re.M))[1]


def complaint(t):
    signs = {"delivery": r"came \d days late", "billing": "charged twice", "quality": r"broke after"}
    [topic] = [k for k, sign in signs.items() if re.search(sign, t.input)]
    return topic


def same_sentence(t):
    who, city = re.search(r"Text: (\w+) .* in (\w+)\. By", t.input).groups()
    n, thing = re.search(r"evening (\d+) (\w+) were", t.input).groups()
    [place] = [p.lower() for p, s in re.findall(r"^(First|Second|Third): (.*)$", t.input, re.M) if s == f"{who} sold {n} {thing} in {city}."]
    return place


def mood(t):
    text = t.input.split("\n", 1)[1]
    good, bad = (bool(re.search(x, text, re.I)) for x in ("lovely|perfectly|kind", "torn|stopped|nobody"))
    return "mixed" if good and bad else "positive" if good else "negative"


def team(t):
    return next(k for k, sign in {"refund": "money", "delivery": "Where is", "account": "log in", "other": "also sell"}.items() if sign in t.input)


def allowed(t):
    short, long, days = (int(x) for x in re.findall(r"(\d+) days", t.input))
    state = t.input.split("days ago, ")[1]
    broken = "it is broken" in state
    return "yes" if (broken and days <= long) or (state.startswith("unused") and days <= short) else "no"


def urgent(t):
    return "high" if re.search("shock|smoke|time that I complain", t.input) else "low"


def shipping(t):
    base, per = (int(x) for x in re.findall(r"Rs (\d+) for", t.input)[:2])
    kilos, value = (int(x) for x in re.search(r"of (\d+) kg with goods for Rs (\d+)", t.input).groups())
    free = re.search(r"Rs (\d+) or more are", t.input)
    cost = 0 if free and value >= int(free[1]) else base + sum(per for _ in range(kilos - 1))
    return cost + 100 * ("express shipping" in t.input)


def refund(t):
    price, back = int(re.search(r"Rs (\d+) each", t.input)[1]), int(re.search(r"returns (\d+)", t.input)[1])
    off, fee = re.search(r"(\d+)% coupon", t.input), re.search(r"goods costs Rs (\d+)", t.input)
    return max(0, back * price * (1 - (int(off[1]) if off else 0) / 100) - (int(fee[1]) if fee else 0))


def record(t):
    rows = dict(re.findall(r"^(\d+) \| \w+ \| (\w+)$", t.input, re.M))
    return rows.get(re.search(r"status of order (\d+)", t.input)[1], "unknown")


def next_step(t):
    age, price = int(re.search(r"after (\d+) month", t.input)[1]), int(re.search(r"cost Rs (\d+)\?", t.input)[1])
    if age > 24:
        return "decline"
    return "replace" if age <= 6 else "refund" if "refund" in t.input and price < 1000 else "repair"


AGAIN = {"code-slices": ran, "code-counting": ran, "code-recursion": ran, "code-errors": raised, "code-loops": ran, "code-dictionaries": ran, "code-strings": ran,
         "sql-counting": queried, "maths-discount": discount, "maths-time": journey, "maths-equation": equation, "maths-probability": probability,
         "maths-area": area, "maths-average": average, "maths-interest": interest, "maths-work": work, "extract-order": order, "extract-date": meeting_day,
         "extract-list": shopping, "extract-amount": open_amount, "extract-email": address, "extract-table": table, "extract-address": home, "extract-status": latest,
         "summary-topic": complaint, "summary-best": same_sentence, "summary-mood": mood, "support-routing": team, "support-policy": allowed,
         "support-urgency": urgent, "support-shipping": shipping, "support-refund": refund, "support-record": record, "support-next-step": next_step}


@pytest.mark.parametrize("name", AGAIN)
def test_the_second_way_agrees(name):
    for t in BY_FAMILY[name]:
        again = AGAIN[name](t)
        if t.method == "number":
            assert float(t.reference) == pytest.approx(float(again), abs=1e-6), t.input
        else:
            assert t.reference == again, t.input


def test_every_family_is_checked_or_named_here():
    assert set(BY_FAMILY) - set(AGAIN) == {"summary-closing", "summary-train", "summary-meeting", "summary-weather",  # words, checked below
                                           "summary-headline", "support-reply"}  # for a person


@pytest.mark.parametrize("name", ["summary-closing", "summary-train", "summary-meeting", "summary-weather"])
def test_words_that_must_be_mentioned_are_in_the_text(name):
    for t in BY_FAMILY[name]:
        for group in t.reference:
            assert any(w.casefold() in t.input.casefold() for w in group), t.id
        assert not any(w in t.input.casefold() for w in t.grading.get("forbidden", ()))


def test_shape():
    assert len(DATA.tasks) == 1000 and len(BY_FAMILY) == 40
    assert set(Counter(t.category for t in DATA.tasks).values()) == {200}
    assert len({t.input for t in DATA.tasks}) == 1000
    assert DATA.about["reviewed_by"] == []  # filled in only by people who have read the tasks


def test_a_right_answer_passes_and_the_task_text_does_not():
    for t in DATA.tasks:
        if t.method != "human":
            assert grade(t, sample_answer(t)) is True, t.id
            assert grade(t, "I am not sure.") is False, t.id


def test_the_file_is_what_the_generator_writes():
    assert generate.PATH.read_text() == generate.text(generate.build())
    ids = [json.loads(x).get("id") for x in generate.PATH.read_text().splitlines()[1:]]
    assert len(set(ids)) == 1000
