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
