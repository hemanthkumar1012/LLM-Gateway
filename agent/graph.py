"""A LangGraph agent for customer support.

    read > look up > write > check > approve > send
                       ^        |         |
                       +--------+---------+    (rewrite when the check or the manager says no)

The model reads and writes. Facts, amounts and permissions stay in ordinary code: the order must
exist, the refund comes from a rule, and a person approves it before anything is sent.
Every model call goes through the gateway, so there is no code here for provider failures.
"""
import json
import re
from typing import TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .shop import ORDERS, POLICIES, refund_for, search_policies

MAX_DRAFTS = 3

PROMPTS = {
    "read": "You help a support team. Step: read. Find the order number and the problem in the customer's "
            'message. Answer only with JSON: {"order_id": "1234" or null, "problem": "a few words"}',
    "write": "You help a support team. Step: write. Write a short, polite reply to the customer. "
             "Use only the facts given. Name the policy you used in square brackets, such as [returns]. "
             "Write money as Rs 100. If the order is not known, only ask for the order number. "
             "Say when the customer will hear from us again. Fix every problem the reviewer found.",
    "check": "You help a support team. Step: check. Is the reply polite, does it answer the customer, and does it "
             "say when they will hear back or ask for the order number? Answer PASS, or FIX: and one sentence.",
}


class State(TypedDict, total=False):
    message: str
    history: list[str]
    order_id: str | None
    policies: list[str]
    refund: int
    reason: str
    draft: str
    review: str
    drafts: int


def read_order_id(answer, message, known):
    """Accept an order number only if the customer wrote it. A model can make one up."""
    try:
        found = str(json.loads(re.search(r"\{.*\}", answer, re.S).group())["order_id"])
    except (AttributeError, ValueError, KeyError, TypeError):
        found = ""
    if found in re.findall(r"\d+", message) and found in ORDERS:
        return found
    return known


def without_tags(draft):
    """[damaged-item] tells the manager which policy was used. The customer does not need it."""
    return re.sub(r"\s*\[[a-z-]+\]", "", draft)


def facts(state):
    order = ORDERS.get(state["order_id"])
    lines = [f"Customer: {state['message']}"]
    if order:
        late = f", {order['days_late']} days late" if order["days_late"] else ""
        lines.append(f"Order: {state['order_id']}, {order['item']}, Rs {order['price']}, {order['status']}{late}")
    else:
        lines.append("Order: not known")
    lines.append(f"Refund: Rs {state['refund']} because {state['reason']}" if state["refund"] else "Refund: none")
    lines += [f"Policy [{name}]: {POLICIES[name]}" for name in state["policies"]]
    if state["history"]:
        lines.append("Earlier in this conversation:\n" + "\n".join(state["history"][-6:]))
    return "\n".join(lines)


def find_mistakes(state):
    """Checks that do not need a model, so a model cannot talk its way past them."""
    draft, order = state["draft"], ORDERS.get(state["order_id"])
    allowed = {order["price"], state["refund"]} if order else set()
    for amount in re.findall(r"(?:Rs\.?|₹|INR)\s*([\d,]+)", draft):
        if int(amount.replace(",", "") or 0) not in allowed:
            return f"FIX: Rs {amount} is not in the facts."
    for name in re.findall(r"\[([a-z-]+)\]", draft):
        if name not in state["policies"]:
            return f"FIX: The policy [{name}] was not given."
    if state["refund"] and str(state["refund"]) not in draft.replace(",", ""):
        return f"FIX: The reply does not mention the refund of Rs {state['refund']}."
    return None


def build_graph(llm, checkpointer):
    async def ask(step, content):
        tell = get_stream_writer()
        tell({"step": step, "status": "started"})
        reply = await llm.ainvoke([("system", PROMPTS[step]), ("user", content)])
        path = reply.response_metadata.get("headers", {}).get("x-gateway-path", "")
        tell({"step": step, "status": "finished", "text": reply.text, "path": path})
        return reply.text

    async def read(state: State):
        answer = await ask("read", state["message"])
        return {"order_id": read_order_id(answer, state["message"], state.get("order_id")),
                "history": state.get("history", []), "review": "", "drafts": 0}

    async def look_up(state: State):
        order = ORDERS.get(state["order_id"])
        refund, reason = refund_for(order) if order else (0, "")
        policies = search_policies(f"{state['message']} {order['status'] if order else ''} {reason}")
        get_stream_writer()({"step": "look_up", "status": "finished", "refund": refund, "policies": policies,
                             "order": {"id": state["order_id"], **order} if order else None})
        return {"refund": refund, "reason": reason, "policies": policies}

    async def write(state: State):
        content = facts(state)
        if state["review"]:
            content += f"\nLast draft:\n{state['draft']}\nReviewer: {state['review']}"
        return {"draft": await ask("write", content), "drafts": state["drafts"] + 1}

    async def check(state: State):
        if mistake := find_mistakes(state):
            get_stream_writer()({"step": "check", "status": "finished", "text": mistake, "path": ""})
            return {"review": mistake}
        return {"review": await ask("check", f"{facts(state)}\n\nReply:\n{state['draft']}")}

    def after_check(state: State):
        if state["review"].strip().upper().startswith("PASS"):
            return "approve" if state["refund"] else "send"
        return "write" if state["drafts"] < MAX_DRAFTS else "hand_over"

    async def approve(state: State):
        # The graph stops here and is saved. It continues when a person has decided.
        decision = interrupt({"refund": state["refund"], "reason": state["reason"], "draft": state["draft"]})
        if decision["approved"]:
            return {"review": "APPROVED"}
        note = decision.get("note", "").strip()
        return {"refund": 0, "reason": "", "drafts": 0,
                "review": f"FIX: The manager refused the refund. Do not offer one. {note}".strip()}

    def after_approval(state: State):
        return "send" if state["review"] == "APPROVED" else "write"

    async def send(state: State):
        reply = without_tags(state["draft"])
        get_stream_writer()({"step": "send", "status": "finished", "reply": reply, "refund": state["refund"]})
        return {"history": state["history"] + [f"Customer: {state['message']}", f"Support: {reply}"]}

    async def hand_over(state: State):
        # Three failed drafts: a person should take over rather than send a poor reply.
        get_stream_writer()({"step": "hand_over", "status": "finished", "text": state["review"]})
        return {"history": state["history"] + [f"Customer: {state['message']}"]}

    graph = StateGraph(State)
    for node in (read, look_up, write, check, approve, send, hand_over):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "read")
    graph.add_edge("read", "look_up")
    graph.add_edge("look_up", "write")
    graph.add_edge("write", "check")
    graph.add_conditional_edges("check", after_check, ["write", "approve", "send", "hand_over"])
    graph.add_conditional_edges("approve", after_approval, ["send", "write"])
    graph.add_edge("send", END)
    graph.add_edge("hand_over", END)
    return graph.compile(checkpointer=checkpointer)
