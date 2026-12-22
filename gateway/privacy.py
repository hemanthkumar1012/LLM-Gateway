"""Hides personal data before a prompt leaves, and puts it back in the answer.

"mail ravi@x.in" is sent as "mail [EMAIL_1]". The mapping stays in this process's memory for
the length of one request. It is never logged and never written to Redis.
"""
import json
import re

_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
      [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
      [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
      [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
      [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
      [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def _digits(s):
    return [int(c) for c in s if c.isdigit()]


def verhoeff(s) -> bool:
    """The checksum inside every Aadhaar number. It stops ordinary 12-digit numbers being hidden."""
    c = 0
    for i, d in enumerate(reversed(_digits(s))):
        c = _D[c][_P[i % 8][d]]
    return c == 0


def luhn(s) -> bool:
    total = 0
    for i, d in enumerate(reversed(_digits(s))):
        d = d * 2 if i % 2 else d
        total += d - 9 if d > 9 else d
    return total % 10 == 0


RULES = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), None),
    ("CARD", re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)"), luhn),
    ("AADHAAR", re.compile(r"(?<!\d)[2-9]\d{3}([ -]?)\d{4}\1\d{4}(?!\d)"), verhoeff),
    ("PAN", re.compile(r"\b[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]\b"), None),
    ("PHONE", re.compile(r"(?<!\d)(?:\+91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?!\d)"), None),
]
TOKEN = re.compile(r"\[(?:EMAIL|CARD|AADHAAR|PAN|PHONE)_\d+\]")
NOTE = "Text like [EMAIL_1] stands for hidden personal data. Repeat such markers exactly as written."


class Masker:
    def __init__(self):
        self.value_of, self._token_of, self.counts = {}, {}, {}

    def hide(self, messages):
        taken = set(TOKEN.findall(json.dumps(messages, ensure_ascii=False)))

        def swap(kind, check):
            def f(m):
                raw = m.group(0)
                if check and not check(raw):
                    return raw
                if raw not in self._token_of:
                    n = self.counts.get(kind, 0) + 1
                    while f"[{kind}_{n}]" in taken:  # the user typed this marker themselves
                        n += 1
                    self.counts[kind] = n
                    self._token_of[raw] = f"[{kind}_{n}]"
                    self.value_of[f"[{kind}_{n}]"] = raw
                return self._token_of[raw]
            return f

        def clean(text):
            for kind, rx, check in RULES:
                text = rx.sub(swap(kind, check), text)
            return text

        def clean_value(v):
            """Inside JSON a phone number can be a number, not text."""
            if type(v) is int:
                found = clean(str(v))
                return v if found == str(v) else found
            return clean(v)

        out = []
        for m in messages:
            m = {**m, "content": self._in_json(m["content"], clean_value) if m["role"] == "tool" else clean(m["content"])}
            if m.get("tool_calls"):
                m["tool_calls"] = [{**c, "function": {**c["function"], "arguments": self._in_json(c["function"]["arguments"], clean_value)}}
                                   for c in m["tool_calls"]]
            out.append(m)
        return [{"role": "system", "content": NOTE}, *out] if self.value_of else out

    @staticmethod
    def _in_json(text, change):
        """Changes the values and leaves the structure alone, so the JSON stays valid."""
        def walk(v):
            if isinstance(v, dict):
                return {k: walk(x) for k, x in v.items()}
            if isinstance(v, list):
                return [walk(x) for x in v]
            return change(v) if type(v) in (str, int) else v
        try:
            return json.dumps(walk(json.loads(text)), ensure_ascii=False)
        except (ValueError, RecursionError):
            return change(text)

    def restore_json(self, text):
        return self._in_json(text, lambda v: self.restore(v) if isinstance(v, str) else v) if self.value_of else text

    @property
    def summary(self):
        found = {}
        for token in self.value_of:
            kind = token[1:].rsplit("_", 1)[0]
            found[kind] = found.get(kind, 0) + 1
        return found

    def restore(self, text):
        return TOKEN.sub(lambda m: self.value_of.get(m.group(0), m.group(0)), text)


class StreamRestorer:
    """A marker can arrive in pieces ("[EMA", "IL_1]"), so an unfinished one is held back."""
    LONGEST = 16

    def __init__(self, masker):
        self.m, self.buf = masker, ""

    def feed(self, text):
        if not self.m.value_of:
            return text
        self.buf += text
        cut = self.buf.rfind("[")
        if cut < 0 or "]" in self.buf[cut:] or len(self.buf) - cut > self.LONGEST:
            cut = len(self.buf)
        ready, self.buf = self.buf[:cut], self.buf[cut:]
        return self.m.restore(ready)

    def flush(self):
        rest, self.buf = self.buf, ""
        return self.m.restore(rest)
