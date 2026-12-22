"""Fixed replies for the agent demo, so it can run without an API key.
A real model writes its own text; these only have to follow the same steps."""

REPLY = "Hello,\n\nI am sorry about this. It is not the service we want to give you. " \
        "Our team is checking what went wrong right now."
PROMISE = " You will hear from us by 6 pm tomorrow."


def scripted_reply(messages):
    system = " ".join(m["content"] for m in messages if m["role"] == "system")
    user = messages[-1]["content"]
    if "Step: plan" in system:
        return "Say sorry for the trouble\nSay what the team is doing now\nSay when the customer will hear back"
    if "Step: write" in system:
        return REPLY + (PROMISE if "Reviewer: FIX" in user else "") + "\n\nRegards,\nSupport team"
    if "Step: check" in system:
        return "PASS" if PROMISE in user else "FIX: The reply does not say when the customer will hear back."
    return None
