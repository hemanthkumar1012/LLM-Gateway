"""Checks an answer without running any of it. Tasks that need taste wait for a person."""
import json
import re

NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?|-?\.\d+")


def _plain(text):
    text = text.strip()
    fenced = re.fullmatch(r"```[a-z]*\n(.*?)\n?```", text, re.S)
    text = (fenced[1] if fenced else text).strip().strip("`\"'")
    return re.sub(r"\s+", " ", text.removesuffix(".")).casefold()


def _numbers(text):
    last = next((line for line in reversed(text.strip().splitlines()) if NUMBER.search(line)), "")
    return {float(x.replace(",", "")) for x in NUMBER.findall(last)}


def _json(text):
    fenced = re.search(r"```(?:json)?\n(.*?)```", text, re.S)
    try:
        return json.loads(fenced[1] if fenced else text)
    except ValueError:
        return None


def grade(task, answer) -> bool | None:
    """None means that a person has to decide."""
    want, how = task.reference, task.grading
    match task.method:
        case "human":
            return None
        case "exact":
            return _plain(answer) == _plain(want)
        case "number":  # the task asks for one number, so two different ones are no answer
            found = _numbers(answer)
            return len(found) == 1 and abs(found.pop() - float(want)) <= how.get("tolerance", 1e-6)
        case "json":
            return _json(answer) == want
        case "choice":
            named = [o for o in how["options"] if re.search(rf"\b{re.escape(o)}\b", answer, re.I)]
            return named == [want]
        case "mentions":
            text = answer.casefold()
            return (len(answer.split()) <= how["max_words"]
                    and all(any(x.casefold() in text for x in group) for group in want)
                    and not any(x.casefold() in text for x in how.get("forbidden", ())))


def sample_answer(task) -> str:
    """An answer that passes, for the simulated models and the tests."""
    match task.method:
        case "human":
            return "A draft that a person has to judge."
        case "json":
            return json.dumps(task.reference)
        case "mentions":
            return ", ".join(group[0] for group in task.reference)
    return str(task.reference)
