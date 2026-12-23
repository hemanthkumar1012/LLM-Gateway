"""Writes the large dataset: 40 families with 25 tasks each. python -m evals.generate

The same seed always gives the same file. Every reference is worked out here from the numbers that
went into the text; tests/test_dataset.py then works it out again from the finished text, in another
way. That finds wrong references. It does not replace a person who reads the tasks.
"""
import json
import random
from datetime import date, timedelta
from fractions import Fraction
from math import comb
from pathlib import Path

PATH = Path(__file__).parent / "datasets" / "routing-v2.jsonl"
SEED, EACH = 2026, 25
LEVELS = ("easy", "medium", "hard")

NAMES = ["Asha", "Ravi", "Meera", "Kiran", "Divya", "Suresh", "Latha", "Imran", "Priya", "Joseph", "Farah", "Arjun", "Nisha", "Vikram"]
THINGS = ["mug", "lamp", "chair", "notebook", "kettle", "backpack", "clock", "umbrella", "bottle", "blanket", "keyboard", "carpet"]
CITIES = ["Tirupati", "Chennai", "Nellore", "Hyderabad", "Vellore", "Mysuru", "Pune", "Kochi", "Madurai", "Nagpur"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
WORDS = ["banana", "tirupati", "gateway", "mississippi", "railway", "coffee", "letters", "address", "committee", "pepper", "balloon", "success",
         "engineer", "assessment", "bookkeeper", "programme", "parallel", "tomorrow", "possess", "difference", "millennium", "occurrence", "attention"]
ONLY = "Give only the number."
PRINTS = "What does this program print? Give only the printed text.\n```python\n{}\n```"

EXACT, NUMBER, JSON = {"method": "exact"}, {"method": "number"}, {"method": "json"}
FAMILIES = {}


def family(category, max_tokens):
    def add(make):
        FAMILIES[make.__name__.replace("_", "-")] = (category, max_tokens, make)
        return make
    return add


def choice(*options):
    return {"method": "choice", "options": list(options)}


def mentions(words, *forbidden):
    return {"method": "mentions", "max_words": words, **({"forbidden": list(forbidden)} if forbidden else {})}


# ---- coding. The programs are written here and are safe to run, which the test does.
@family("coding", 60)
def code_slices(r, level):
    items = [r.randint(1, 30) for _ in range(4 + 2 * level)]
    a, b, k = r.randint(0, 1), r.randint(2, 3 + level), r.randint(0, level)
    ordered = sorted(items)
    return PRINTS.format(f"items = sorted({items})\nprint(items[{a}:{b}], items[::-1][{k}])"), f"{ordered[a:b]} {ordered[::-1][k]}", EXACT


@family("coding", 60)
def code_counting(r, level):
    word = r.choice(WORDS)
    n = r.randint(1, 1 + level)
    often = sorted({c for c in word if word.count(c) > n})
    return PRINTS.format(f"seen = {{}}\nfor c in '{word}':\n    seen[c] = seen.get(c, 0) + 1\nprint(sorted(c for c in seen if seen[c] > {n}), len(seen))"), f"{often} {len(set(word))}", EXACT


@family("coding", 80)
def code_recursion(r, level):
    p, q, n = r.randint(1, 3), r.randint(1, 4 + level), 4 + level
    row = [0, 1]
    while len(row) < n:
        row.append(p * row[-1] + q * row[-2])
    return PRINTS.format(f"def f(n):\n    return n if n < 2 else {p} * f(n - 1) + {q} * f(n - 2)\nprint([f(i) for i in range({n})])"), str(row), EXACT


@family("coding", 40)
def code_errors(r, level):
    a, b, name = r.randint(3, 9), r.randint(10, 99), r.choice(THINGS)
    easy = [(f"print([{a}, {b}][{a}])", "IndexError"), (f"print({{'{name}': {a}}}['price'])", "KeyError"), (f"print({b} / ({a} - {a}))", "ZeroDivisionError")]
    medium = [(f"print('{name}' + {a})", "TypeError"), (f"print(int('{name}'))", "ValueError"), (f"print('{name}'.push({a}))", "AttributeError")]
    hard = [(f"a, b = [{a}, {b}, {a}]\nprint(a)", "ValueError"), (f"t = ({a}, {b})\nt[0] = {b}\nprint(t)", "TypeError"),
            (f"d = {{'{name}': None}}\nprint(d['{name}'].upper(), {a})", "AttributeError"), (f"print([x for x in range({a})].index({b}))", "ValueError"),
            (f"it = iter([{a}])\nnext(it)\nprint(next(it))", "StopIteration")]
    program, error = r.choice((easy, medium, hard)[level])
    return f"Which error does this program raise? Give only the name of the exception.\n```python\n{program}\n```", error, EXACT


@family("coding", 40)
def code_loops(r, level):
    a, b, step, m = r.randint(1, 5), r.randint(12, 20 + 10 * level), r.randint(1, 2 + level), r.randint(2, 5)
    numbers = [i for i in range(a, b, step) if i % m]
    return PRINTS.format(f"total = 0\nfor i in range({a}, {b}, {step}):\n    if i % {m} == 0:\n        continue\n    total += i\nprint(total)"), str(sum(numbers)), NUMBER


@family("coding", 80)
def code_dictionaries(r, level):
    stock = {name: r.randint(1, 20) for name in r.sample(THINGS, 3 + level)}
    limit, factor = r.randint(4, 12), r.randint(2, 4)
    kept = {k: v * factor for k, v in stock.items() if v > limit}
    return PRINTS.format(f"stock = {stock}\nprint({{k: v * {factor} for k, v in stock.items() if v > {limit}}})"), str(kept), EXACT


@family("coding", 40)
def code_strings(r, level):
    word, a = r.choice(WORDS), r.choice("aeiost")
    text = word.replace(a, "*")
    if level == 0:
        return PRINTS.format(f"print('{word}'.replace('{a}', '*'))"), text, EXACT
    step = r.choice((2, -1)) if level == 1 else r.choice((-2, 3))
    return PRINTS.format(f"print('{word}'.replace('{a}', '*')[::{step}])"), text[::step], EXACT


@family("coding", 40)
def sql_counting(r, level):
    rows = [(r.choice(NAMES), r.choice(CITIES[:3]), r.randint(1, 9) * 100) for _ in range(4 + 2 * level)]
    city, least = r.choice(rows)[1], r.randint(2, 6) * 100
    table = "\n".join(f"{n} | {c} | {x}" for n, c, x in rows)
    if level == 0:
        query, answer = f"SELECT COUNT(*) FROM orders WHERE city = '{city}'", sum(c == city for _, c, _ in rows)
    elif level == 1:
        query, answer = f"SELECT COUNT(*) FROM orders WHERE city = '{city}' OR amount > {least}", sum(c == city or x > least for _, c, x in rows)
    else:
        query, answer = f"SELECT COUNT(DISTINCT city) FROM orders WHERE amount >= {least} OR name = '{rows[0][0]}'", len({c for n, c, x in rows if x >= least or n == rows[0][0]})
    return f"Table orders (name, city, amount):\n{table}\n\nWhich number does this query return? {ONLY}\n```sql\n{query}\n```", answer, NUMBER


# ---- maths
@family("maths", 40)
def maths_discount(r, level):
    price, a, b = r.randint(4, 60) * 100, r.choice((10, 20, 25, 30, 40)), r.choice((5, 10, 20))
    end = Fraction(price * (100 - a), 100)
    if level == 0:
        text = f"A {r.choice(THINGS)} costs Rs {price}. The shop takes {a}% off. What is the new price in rupees?"
    elif level == 1:
        end = end * (100 - b) / 100
        text = f"A {r.choice(THINGS)} costs Rs {price}. The shop takes {a}% off, and then another {b}% off the reduced price. What is the final price in rupees?"
    else:
        text, end = f"After a discount of {a}%, a {r.choice(THINGS)} costs Rs {end}. What did it cost in rupees before the discount?", Fraction(price)
    return f"{text} {ONLY}", float(end), {**NUMBER, "tolerance": .01}


@family("maths", 40)
def maths_time(r, level):
    start, length = r.randint(5 * 60, 20 * 60), r.randint(20, 90) + 180 * level
    if level == 2:
        start, length = r.randint(20 * 60, 23 * 60), r.randint(300, 600)
    end = (start + length) % 1440
    clock = lambda m: f"{m // 60:02}:{m % 60:02}"
    after = " on the next day" if start + length >= 1440 else ""
    return f"A train leaves at {clock(start)} and arrives at {clock(end)}{after}. How many minutes is the journey? {ONLY}", length, NUMBER


@family("maths", 40)
def maths_equation(r, level):
    x, a, b = r.randint(-9 * level, 12), r.randint(2, 9), r.randint(1, 20)
    if level < 2:
        return f"Solve for x: {a}x + {b} = {a * x + b}. {ONLY}", x, NUMBER
    c = r.choice([n for n in range(2, 10) if n != a])
    d = a * x + b - c * x
    return f"Solve for x: {a}x + {b} = {c}x {'+' if d >= 0 else '-'} {abs(d)}. {ONLY}", x, NUMBER


@family("maths", 40)
def maths_probability(r, level):
    red, blue, draws = r.randint(2, 6), r.randint(2, 6), 1 + level
    red = max(red, draws)
    p = Fraction(comb(red, draws), comb(red + blue, draws))
    drawn = ("One is drawn. What is the probability that it is red?", "Two are drawn without putting any back. What is the probability that both are red?",
             "Three are drawn without putting any back. What is the probability that all three are red?")[level]
    return f"A box has {red} red and {blue} blue balls. {drawn} Give only a decimal number, rounded to 3 places.", round(float(p), 3), {**NUMBER, "tolerance": .0011}


@family("maths", 40)
def maths_area(r, level):
    a, b, c, d = r.randint(8, 30), r.randint(8, 30), r.randint(2, 6), r.randint(2, 6)
    if level == 0:
        return f"A floor is {a} m long and {b} m wide. What is its area in square metres? {ONLY}", a * b, NUMBER
    if level == 1:
        return f"A floor is {a} m long and {b} m wide. A carpet of {c} m by {d} m lies on it. How many square metres are not covered? {ONLY}", a * b - c * d, NUMBER
    w = r.randint(1, 3)
    return f"A garden is {a} m long and {b} m wide. A path that is {w} m wide runs around it on the outside. What is the area of the path in square metres? {ONLY}", (a + 2 * w) * (b + 2 * w) - a * b, NUMBER


@family("maths", 40)
def maths_average(r, level):
    n = 3 + level
    marks = [r.randint(40, 98) for _ in range(n)]
    marks[-1] += -sum(marks) % n  # a whole average
    mean = sum(marks) // n
    if level == 0:
        return f"The marks are {', '.join(map(str, marks))}. What is the average? {ONLY}", mean, NUMBER
    return f"The average of {n} marks is {mean}. The first {n - 1} marks are {', '.join(map(str, marks[:-1]))}. What is the last mark? {ONLY}", marks[-1], NUMBER


@family("maths", 40)
def maths_interest(r, level):
    money, rate, years = r.randint(2, 40) * 1000, r.choice((4, 5, 6, 8, 10)), 1 + level
    if level < 2:
        return f"Rs {money} earns {rate}% simple interest a year. How much interest is that in rupees after {years} year{'s' * (years > 1)}? {ONLY}", money * rate * years / 100, {**NUMBER, "tolerance": .01}
    total = Fraction(money) * Fraction(100 + rate, 100) ** 2
    return f"Rs {money} earns {rate}% interest a year, added to the money at the end of each year. How many rupees are there after 2 years? {ONLY}", float(total), {**NUMBER, "tolerance": .01}


@family("maths", 40)
def maths_work(r, level):
    a, n, days = r.randint(3, 12), r.randint(2, 8), r.randint(2, 9)
    if level == 0:
        return f"One machine makes {a} parts in an hour. How many parts do {n} machines make in {days} hours? {ONLY}", a * n * days, NUMBER
    if level == 1:
        m = r.choice([k for k in range(1, n * days + 1) if n * days % k == 0 and k != n])
        return f"{n} workers need {days} days for a job. How many days do {m} worker{'s' * (m > 1)} need at the same speed? {ONLY}", n * days // m, NUMBER
    x, y = r.choice([(3, 6), (4, 12), (6, 12), (10, 15), (12, 24), (20, 30), (6, 30), (8, 24), (15, 30), (5, 20), (12, 36), (21, 28)])
    return f"One tap fills a tank in {x} hours and another in {y} hours. How many hours do both need together, starting from {'an empty' if a % 2 else 'a completely empty'} tank? {ONLY}", x * y // (x + y), NUMBER


# ---- extraction
@family("extraction", 100)
def extract_order(r, level):
    number, name, amount, thing = r.randint(1000, 9999), r.choice(NAMES), r.randint(2, 40), r.choice(THINGS)
    text = (f"Order {number} for {name}, {amount} {thing}s.",
            f"Hi, this is {name}. I wanted {amount + 1} {thing}s, but please make it {amount}. The order is {number}.",
            f"{r.choice(NAMES)} asked me to write. My name is {name}, order {number}, not {number + 7} as I said on the phone. We need {amount} {thing}s, and we already have {amount + 3}.")[level]
    return f'Read the message and return {{"order": number, "name": text, "quantity": number}} for the person who wants the goods. Answer with JSON only.\n{text}', {"order": number, "name": name, "quantity": amount}, JSON


@family("extraction", 40)
def extract_date(r, level):
    day = date(2027, 1, 1) + timedelta(days=r.randint(0, 700))
    if level == 0:
        text = f"The meeting is on {day.day} {MONTHS[day.month - 1]} {day.year}."
    elif level == 1:
        text = f"The meeting was planned for {MONTHS[day.month - 1]} {day.day}, {day.year}, and that has not changed."
    else:
        n = r.randint(2, 20)
        text, day = f"The meeting was planned for {day.day} {MONTHS[day.month - 1]} {day.year}. It is now {n} days later.", day + timedelta(days=n)
    return f"On which date is the meeting? Give only the date as YYYY-MM-DD.\n{text}", day.isoformat(), EXACT


@family("extraction", 100)
def extract_list(r, level):
    food = r.sample(["rice", "salt", "milk", "onions", "tea", "sugar", "eggs", "ginger", "lemons", "flour", "honey", "garlic"], 4 + level)
    buy, rest = sorted(food[:2 + level]), food[2 + level:]
    r.shuffle(food)
    wanted = [f for f in food if f in buy]
    text = f"Bring {', '.join(wanted[:-1])} and {wanted[-1]}."
    if level:
        text += f" We still have {' and '.join(rest)}."
    if level == 2:
        text = f"I was going to ask for {rest[0]} as well, but forget that. " + text
    return f'List the things that must be bought, as lower-case words in alphabetical order, in the form {{"items": [...]}}. Answer with JSON only.\n{text}', {"items": buy}, JSON


@family("extraction", 40)
def extract_amount(r, level):
    total, paid, back = r.randint(20, 90) * 100, r.randint(2, 12) * 100, r.randint(1, 5) * 50
    text = (f"Total: Rs {total}", f"Total: Rs {total}\nPaid in advance: Rs {paid}", f"Total: Rs {total}\nPaid in advance: Rs {paid}\nCredit for a returned item: Rs {back}")[level]
    return f"How many rupees does the customer still have to pay? {ONLY}\nInvoice {r.randint(100, 999)}\n{text}", total - (0, paid, paid + back)[level], NUMBER


@family("extraction", 60)
def extract_email(r, level):
    people = r.sample(NAMES, 3 + level)
    jobs = r.sample(["accounts", "repairs", "sales", "parking", "training", "travel"], 3 + level)
    mail = {n: f"{n.lower()}.{r.randint(10, 99)}@example.com" for n in people}
    lines = [f"{n} looks after {j}: {mail[n]}" for n, j in zip(people, jobs)]
    pick, reader = r.randrange(len(people)), people[0]
    question, answer = f"Which address is for {jobs[pick]}?", mail[people[pick]]
    if level == 2:
        other = (pick + 1) % len(people)
        lines.append(f"This week {people[other]} also does the work of {people[pick]}, who is away.")
        question, answer = f"To which address should a question about {jobs[pick]} go this week?", mail[people[other]]
    return f"{question} Give only the address.\n" + "\n".join(lines), answer, EXACT


@family("extraction", 40)
def extract_table(r, level):
    cities = r.sample(CITIES, 3 + level)
    rows = {c: (r.randint(10, 99), r.randint(100, 999)) for c in cities}
    while len({v[1] for v in rows.values()}) < len(rows):
        rows = {c: (r.randint(10, 99), r.randint(100, 999)) for c in cities}
    table = "city,shops,orders\n" + "\n".join(f"{c},{a},{b}" for c, (a, b) in rows.items())
    city = r.choice(cities)
    if level == 0:
        return f"How many orders does {city} have? {ONLY}\n{table}", rows[city][1], NUMBER
    if level == 1:
        return f"How many shops does the city with the most orders have? {ONLY}\n{table}", max(rows.values(), key=lambda v: v[1])[0], NUMBER
    least = sorted(v[1] for v in rows.values())[1]
    return f"How many orders do the cities with more than {least} orders have together? {ONLY}\n{table}", sum(v[1] for v in rows.values() if v[1] > least), NUMBER


@family("extraction", 80)
def extract_address(r, level):
    name, city, pin, flat = r.choice(NAMES), r.choice(CITIES), r.randint(110001, 859999), r.randint(1, 99)
    text = (f"{name}, Flat {flat}, Lake Road, {city} {pin}", f"Please send it to {name} at Flat {flat} on Lake Road. The city is {city} and the PIN code is {pin}.",
            f"I moved from {r.choice([c for c in CITIES if c != city])} ({pin - 11}) last month. {name}, Flat {flat}, Lake Road, {city} {pin} is where I live now.")[level]
    return f'Return the current address as {{"city": text, "pin": number}}. Answer with JSON only.\n{text}', {"city": city, "pin": pin}, JSON


@family("extraction", 20)
def extract_status(r, level):
    steps = r.sample(["packed", "shipped", "delayed", "delivered", "returned", "cancelled"], 3 + level)
    hours = sorted(r.sample(range(7, 21), len(steps)))
    log = [f"{h:02}:{r.randint(10, 59)} {s}" for h, s in zip(hours, steps)]
    last = steps[-1]
    if level:
        r.shuffle(log)
    return f"The lines are from one day{' and are not in order' if level else ''}. What is the latest status? Give only that word.\n" + "\n".join(log), last, EXACT


# ---- summarization
@family("summarization", 90)
def summary_closing(r, level):
    place, city, (a, b) = r.choice(["library", "museum", "swimming pool", "post office", "market hall"]), r.choice(CITIES), sorted(r.sample(range(7), 2))
    reason, words = r.choice([("the roof is being repaired", ["roof", "repair"]), ("the floor is being painted", ["floor", "paint"]), ("the lights are being replaced", ["light", "replac"]), ("the water pipes are being cleaned", ["pipe", "clean"])])
    extra = ("", " Books and tickets stay valid.", " Staff will answer the phone every morning, and the car park next to it can still be used.")[level]
    return f"Summarise this in at most 25 words. Say when it closes, when it opens again and why.\nThe {place} in {city} will close on {DAYS[a]} because {reason}. It opens again on {DAYS[b]}.{extra}", [[DAYS[a]], [DAYS[b]], words], mentions(25)


@family("summarization", 90)
def summary_train(r, level):
    h, city = r.randint(6, 20), r.choice(CITIES)
    old, new = f"{h}:{r.randint(10, 29)}", f"{h + 1}:{r.randint(10, 59)}"
    extra = ("", " There is no extra charge.", " There is no extra charge. Seats cannot be reserved, and the kiosk on platform 3 is closed.")[level]
    return f"Summarise this for passengers in at most 20 words, with the times.\nThe {old} train to {city} is cancelled. Passengers may use the {new} train with the same ticket.{extra}", [["cancel", "not run"], [new]], mentions(20, "refund")


@family("summarization", 20)
def summary_topic(r, level):
    thing = r.choice(THINGS)
    good = {"delivery": f"the {thing} came {r.randint(2, 9)} days late", "billing": f"I was charged twice for the {thing}", "quality": f"the {thing} broke after {r.randint(2, 9)} days"}
    fine = {"delivery": "it arrived on time", "billing": "the price was as promised", "quality": f"the {thing} itself is well made"}
    topic = r.choice(sorted(good))
    others = [t for t in good if t != topic]
    r.shuffle(others)
    text = good[topic] if level == 0 else f"{fine[others[0]]}, but {good[topic]}" if level == 1 else f"{fine[others[0]]} and {fine[others[1]]}. Still, {good[topic]}"
    return f"What does this customer complain about: delivery, billing or quality? Give only that word.\n{text[0].upper() + text[1:]}.", topic, choice("delivery", "billing", "quality")


@family("summarization", 90)
def summary_meeting(r, level):
    who, thing, day, money = r.choice(NAMES), r.choice(THINGS), r.choice(DAYS), r.randint(3, 40) * 500
    extra = ("", f" {r.choice([n for n in NAMES if n != who])} asked about new chairs, but nothing was decided.", f" {r.choice([n for n in NAMES if n != who])} asked about new windows, but nothing was decided. The coffee machine was mentioned twice.")[level]
    return f"Write the decision of this meeting in at most 25 words: who does what, by when and for how much.\n{who} will order the new {thing}s by {day}. The group agreed to spend at most Rs {money}.{extra}", [[who], [thing], [day], [str(money), f"{money:,}"]], mentions(25)


@family("summarization", 90)
def summary_weather(r, level):
    city, day, t = r.choice(CITIES), r.choice(DAYS), r.randint(28, 43)
    what = r.choice(["heavy rain", "strong wind", "thick fog"])
    extra = ("", " The nights stay warm.", " The nights stay warm. Last year was drier, and the lake is almost full.")[level]
    return f"Summarise this forecast in at most 20 words, with the day, the danger and the highest temperature.\nIn {city} it will be up to {t} degrees this week. On {day}, {what} is expected.{extra}", [[day], [what.split()[1]], [str(t)]], mentions(20)


@family("summarization", 20)
def summary_best(r, level):
    who, city, thing, n = r.choice(NAMES), r.choice(CITIES), r.choice(THINGS), r.randint(12, 90)
    right = f"{who} sold {n} {thing}s in {city}."
    wrong = [f"{who} bought {n} {thing}s in {city}.", f"{who} sold {n + 10} {thing}s in {city}."]
    if level == 2:
        wrong = [f"{who} sold {n} {thing}s to a shop outside {city}.", f"{who} plans to sell {n} {thing}s in {city}."]
    order = [right, *wrong]
    r.shuffle(order)
    place = ("first", "second", "third")
    text = f"{who} had a stall at the market in {city}. By the evening {n} {thing}s were sold" + (" and none were left." if level else ".")
    lines = "\n".join(f"{p.capitalize()}: {s}" for p, s in zip(place, order))
    return f"Which sentence says the same as the text: first, second or third? Give only that word.\nText: {text}\n{lines}", place[order.index(right)], choice(*place)


@family("summarization", 20)
def summary_mood(r, level):
    thing = r.choice(THINGS)
    good = [f"The {thing} is lovely", f"The {thing} works perfectly", "Service was quick and kind"]
    bad = ["the box was torn open", f"the {thing} stopped working", "nobody answers my mails"]
    mood = r.choice(["positive", "negative", "mixed"])
    a, b = r.sample(good, 2), r.sample(bad, 2)
    if mood == "mixed":
        text = f"{a[0]}, but {b[0]}."
    elif mood == "positive":
        text = f"{a[0]}." + (f" {a[1]}." if level else "")
    else:
        text = f"{b[0][0].upper() + b[0][1:]}" + (f" and {b[1]}." if level else ".")
    if level == 2:
        text += f" I bought it in {r.choice(CITIES)}."
    return f"Is this review positive, negative or mixed? Mixed means that it praises one thing and complains about another. Give only that word.\n{text}", mood, choice("positive", "negative", "mixed")


@family("summarization", 40)
def summary_headline(r, level):
    city, n = r.choice(CITIES), r.randint(2, 90) * 10
    what = r.choice([f"plant {n} trees along the lake", f"build a cycle path of {n} metres", f"give {n} schools solar roofs", f"open {n} new reading rooms"])
    extra = ("", " The work starts in winter.", " The work starts in winter. Some shop owners are against it because of the noise.")[level]
    return f"Write a headline of at most ten words for this news.\n{city} will {what} next year.{extra}", None, {"method": "human"}


# ---- support
@family("support", 20)
def support_routing(r, level):
    thing, n = r.choice(THINGS), r.randint(1000, 9999)
    texts = {"refund": f"I sent the {thing} back and want my money", "delivery": f"Where is the {thing} from order {n}", "account": f"I cannot log in to see order {n}", "other": f"Do you also sell the {thing} in green"}
    team = r.choice(sorted(texts))
    lead = ("", "Hello, I hope you are well. ", f"I have been a customer for {r.randint(2, 9)} years and like your shop. ")[level]
    return f"Choose the right team for this message: refund, delivery, account or other. Give only that word.\n{lead}{texts[team]}{'.' if team in ('refund', 'account') else '?'}", team, choice("refund", "delivery", "account", "other")


@family("support", 20)
def support_policy(r, level):
    short, long, days = r.choice((14, 30)), r.choice((60, 90)), r.choice([5, 10, 13, 20, 28, 40, 55, 75, 100])
    used, broken = r.random() < .5, level > 0 and r.random() < .5
    allowed = days <= long if broken else days <= short and not used
    state = f"{'used' if used else 'unused'}{', and it is broken' if broken else ', not broken' if level else ''}"
    lead = f"The customer is called {r.choice(NAMES)} and is very sorry to ask. " if level == 2 else ""
    return f"Rule: goods may be returned within {short} days if unused. Broken goods may be returned within {long} days, used or not.\nMay this customer return the {r.choice(THINGS)}? Answer only yes or no.\n{lead}Bought {days} days ago, {state}.", "yes" if allowed else "no", EXACT


@family("support", 20)
def support_urgency(r, level):
    thing = r.choice(THINGS)
    high = [f"The {thing} gives me an electric shock when I touch it", f"This is the {r.choice(['third', 'fourth', 'fifth'])} time that I complain about the {thing}", f"There is smoke coming out of the {thing}"]
    low = [f"Which colours does the {thing} come in", f"Please send me the size of the {thing}", f"Thank you, the {thing} is fine"]
    level_name = r.choice(["high", "low"])
    text = r.choice(high if level_name == "high" else low)
    lead = ("", "Good morning. ", f"No hurry, I know that you are busy in {r.choice(CITIES)}. " if level_name == "high" else "URGENT!!! ")[level]
    return f"How urgent is this message: low or high? Safety problems and repeated complaints are high, everything else is low, whatever tone the customer uses. Give only that word.\n{lead}{text}.", level_name, choice("low", "high")


@family("support", 40)
def support_shipping(r, level):
    base, per, free = r.choice((40, 50, 60)), r.choice((10, 15, 20)), r.choice((1000, 1500, 2000))
    kilos, value = r.randint(2, 9), r.randint(3, 25) * 100
    rule = f"Shipping costs Rs {base} for the first kilogram and Rs {per} for each further kilogram."
    cost = base + per * (kilos - 1)
    if level:
        rule += f" Orders of Rs {free} or more are shipped free."
        cost = 0 if value >= free else cost
    if level == 2:
        rule += " Express costs Rs 100 more, also for orders that are otherwise free."
        cost += 100
    return f"{rule}\nWhat does {'express ' if level == 2 else ''}shipping cost in rupees for a parcel of {kilos} kg with goods for Rs {value}? {ONLY}", cost, NUMBER


@family("support", 40)
def support_refund(r, level):
    price, n, back, fee = r.randint(2, 30) * 50, r.randint(3, 8), r.randint(1, 2), r.choice((50, 80, 100))
    if level == 0:
        return f"A customer bought {n} {r.choice(THINGS)}s for Rs {price} each and returns {back}. How many rupees are paid back? {ONLY}", price * back, NUMBER
    off = r.choice((10, 20, 50))
    paid = Fraction(price * back * (100 - off), 100)
    text = f"A customer bought {n} {r.choice(THINGS)}s for Rs {price} each with a {off}% coupon on everything and returns {back}."
    if level == 2:
        text, paid = text + f" Collecting the goods costs Rs {fee}, which is taken off the refund, but a refund is never below 0.", max(Fraction(0), paid - fee)
    return f"{text} How many rupees are paid back? {ONLY}", float(paid), {**NUMBER, "tolerance": .01}


@family("support", 40)
def support_record(r, level):
    rows = [(n, r.choice(NAMES), r.choice(["packed", "shipped", "delivered", "cancelled"])) for n in r.sample(range(1000, 9999), 3 + level)]
    n, name, status = r.choice(rows)
    table = "\n".join(f"{a} | {b} | {c}" for a, b, c in rows)
    if level < 2:
        return f"Records (order | customer | status):\n{table}\n\nWhat is the status of order {n}? Give only the status.", status, EXACT
    missing = r.random() < .5
    ask = next(x for x in range(n, 9999) if x not in [a for a, _, _ in rows]) if missing else n
    return f"Records (order | customer | status):\n{table}\n\nWhat is the status of order {ask}? Give only the status, or the word unknown if there is no such order.", "unknown" if missing else status, EXACT


@family("support", 20)
def support_next_step(r, level):
    thing, age, price = r.choice(THINGS), r.randint(1, 30), r.randint(3, 40) * 100
    rule = "Broken in the first 6 months: replace. Broken later but within 24 months: repair. Older than 24 months: decline."
    step = "replace" if age <= 6 else "repair" if age <= 24 else "decline"
    if level:
        rule += " If a repair would be offered but the price was below Rs 1000: refund."
        step = "refund" if step == "repair" and price < 1000 else step
    options = ["replace", "repair", "decline"] + (["refund"] if level else [])
    extra = f" {r.choice(NAMES)} would prefer something else, but the rule decides." if level == 2 else ""
    return f"{rule}\nWhat is offered for a {thing} that broke after {age} month{'s' * (age > 1)} and had cost Rs {price}?{extra} Give only one word: {', '.join(options[:-1])} or {options[-1]}.", step, choice(*options)


@family("support", 150)
def support_reply(r, level):
    n, thing = r.randint(1000, 9999), r.choice(THINGS)
    text = (f"My order {n} is a day late.", f"The {thing} from order {n} arrived broken, and it was a present.", f"Order {n} is {r.randint(2, 5)} weeks late, nobody answers, and now I want to know who is responsible for the missing {thing}.")[level]
    return f"Write a short, polite reply to this customer. Do not promise anything that you cannot know.\n{text}", None, {"method": "human"}


def build(seed=SEED, each=EACH):
    rows, seen = [], set()
    for name, (category, max_tokens, make) in FAMILIES.items():
        rng = random.Random(f"{seed}/{name}")
        for i in range(each):
            level = i % 3
            for _ in range(500):
                text, reference, grading = make(rng, level)
                if text not in seen:
                    break
            else:
                raise RuntimeError(f"{name} has too few different tasks")
            seen.add(text)
            if grading["method"] in ("exact", "number") and not isinstance(reference, str):
                reference = f"{reference:g}" if reference == int(reference) and abs(reference) < 1e6 else str(reference)
            rows.append({"id": f"{name}-{i + 1:02}", "family": name, "category": category, "difficulty": LEVELS[level], "input": text,
                         "reference": reference, "grading": grading, "max_tokens": max_tokens})
    return rows


def text(rows):
    about = {"schema": 1, "name": "routing", "version": "2.0.0", "license": "CC0-1.0", "written": "2026-12-23", "reviewed_by": [],
             "about": f"Made-up tasks, written by evals/generate.py with seed {SEED}. References are worked out by code. No customer data."}
    return "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in [about, *rows])


if __name__ == "__main__":
    PATH.write_text(text(build()))
    print(f"{len(build())} tasks in {PATH}")
