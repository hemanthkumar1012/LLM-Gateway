"""Prepared replies for the support agent, so the demo runs without an API key.
They use the facts in the prompt the way a real model should."""
import json
import re

PROMISE = " You will hear from us again by 6 pm tomorrow."


def line(text, start):
    found = re.search(rf"^{re.escape(start)}(.*)$", text, re.M)
    return found.group(1).strip() if found else ""


def read(text):
    number = re.search(r"\b\d{4}\b", text)
    return json.dumps({"order_id": number.group() if number else None, "problem": "problem with an order"})


def write(text):
    order, refund = line(text, "Order: "), line(text, "Refund: ")
    if order == "not known":
        return "Hello,\n\nI am sorry about the trouble. Please send me your order number so that I can check it."
    item, policy = order.split(", ")[1], re.search(r"^Policy (\[[a-z-]+\])", text, re.M)
    reply = f"Hello,\n\nI am sorry about the trouble with your {item}."
    if "refused the refund" in text:
        reply += " I have checked your order, but we cannot offer a refund this time."
    elif refund != "none":
        amount, reason = refund.split(" because ")
        reply += f" Because {reason}, you will get a refund of {amount}."
    else:
        reply += f" Our records show that it is {order.split(', ')[3]}. I have asked the team to look into it."
    if policy:
        reply += f" {policy.group(1)}"
    # The first draft forgets the promise, so that the check has something to find.
    return reply + (PROMISE if "Reviewer: FIX" in text else "") + "\n\nRegards,\nSupport team"


def check(text):
    reply = text.split("Reply:\n")[-1]
    if PROMISE.strip() in reply or "order number" in reply:
        return "PASS"
    return "FIX: The reply does not say when the customer will hear from us again."


def scripted_reply(messages):
    system = " ".join(m["content"] for m in messages if m["role"] == "system")
    for step in (read, write, check):
        if f"Step: {step.__name__}." in system:
            return step(messages[-1]["content"])
    return None


def fill(schema, text, name=""):
    """The simplest value that fits a schema, using the numbers and names in the question."""
    if "enum" in schema:
        return next((v for v in schema["enum"] if str(v).lower() in text.lower()), schema["enum"][0])
    kind = schema.get("type")
    kind = kind[0] if isinstance(kind, list) else kind
    if kind == "object" or "properties" in schema:
        return {k: fill(v, text, k) for k, v in schema.get("properties", {}).items()}
    if kind == "array":
        return [fill(schema.get("items", {}), text, name)]
    if kind in ("integer", "number"):
        found = re.search(r"\d+", text)
        return max(schema.get("minimum", 0), min(int(found.group()) if found else 1, schema.get("maximum", 10**12)))
    if kind == "boolean":
        return True
    pattern = {"email": r"\S+@\S+\w|\[EMAIL_\d+\]", "id": r"\b\d{3,}\b"}
    for word, rx in pattern.items():
        if word in name.lower() and (found := re.search(rx, text)):
            return found.group()
    return text[:80] or "example"


def judge(pair):
    """Not intelligent: the answer that gives up loses, and everything else is equal."""
    gave_up = [pair[k].startswith("Sorry") for k in ("first", "second")]
    better = "equal" if gave_up[0] == gave_up[1] else "second" if gave_up[0] else "first"
    return json.dumps({"reason": "One of the answers gives up." if better != "equal" else "Both answers respond to the request.", "better": better})


def structured_reply(body, broken=False):
    """Returns (text, tool calls) when the request asks for JSON or offers tools."""
    messages = body["messages"]
    last, question = messages[-1], next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    if last["role"] == "tool":
        return f"I checked with the tool. It says: {last['content'][:300]}", None
    if "You compare two answers" in messages[0]["content"]:
        return judge(json.loads(last["content"])), None
    choice = body.get("tool_choice", "auto")
    for tool in body.get("tools") or ():
        f = tool["function"]
        words = [w for w in re.findall(r"[a-z]+", f["name"].lower()) if len(w) > 3]
        if (choice == "required" or (isinstance(choice, dict) and choice["function"]["name"] == f["name"])
                or (choice == "auto" and any(w in question.lower() for w in words))):
            arguments = json.dumps(fill(f.get("parameters") or {"type": "object"}, question))
            return None, [{"id": f"call_{abs(hash((question, len(messages)))):x}", "type": "function",
                           "function": {"name": f["name"], "arguments": arguments[:-3] if broken else arguments}}]
    form = body.get("response_format") or {}
    if form.get("type") in ("json_schema", "json_object"):
        schema = (form.get("json_schema") or {}).get("schema") or {"type": "object", "properties": {"answer": {"type": "string"}}}
        text = json.dumps(fill(schema, question))
        return (text[:-1] if broken else f"```json\n{text}\n```"), None  # many models add the code block
    return None, None
