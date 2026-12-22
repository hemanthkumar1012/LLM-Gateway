"""A small LangGraph agent that answers customer complaints.

plan, then write, then check. If the check finds a problem, it goes back to write.
Every model call goes through the gateway, so the agent has no code for provider failures.
"""
from typing import TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

MAX_DRAFTS = 3

PROMPTS = {
    "plan": "You help a support team reply to customers. Step: plan. "
            "List the three points the reply must cover, one per line.",
    "write": "You help a support team reply to customers. Step: write. "
             "Write a short, polite reply that covers the plan. Fix every problem the reviewer found.",
    "check": "You help a support team reply to customers. Step: check. "
             "Does the reply cover the plan and tell the customer when they will hear back? "
             "Answer PASS, or FIX: followed by one sentence.",
}


class State(TypedDict, total=False):
    complaint: str
    plan: str
    draft: str
    review: str
    drafts: int


def build_graph(llm):
    async def ask(step, content):
        write = get_stream_writer()
        write({"step": step, "status": "started"})
        reply = await llm.ainvoke([("system", PROMPTS[step]), ("user", content)])
        headers = reply.response_metadata.get("headers", {})
        write({"step": step, "status": "finished", "text": reply.text,
               "path": headers.get("x-gateway-path", "")})
        return reply.text

    async def plan(state: State):
        return {"plan": await ask("plan", state["complaint"]), "drafts": 0}

    async def write(state: State):
        parts = [f"Complaint: {state['complaint']}", f"Plan:\n{state['plan']}"]
        if state.get("review"):
            parts += [f"Last draft:\n{state['draft']}", f"Reviewer: {state['review']}"]
        return {"draft": await ask("write", "\n\n".join(parts)), "drafts": state["drafts"] + 1}

    async def check(state: State):
        return {"review": await ask("check", f"Plan:\n{state['plan']}\n\nReply:\n{state['draft']}")}

    def after_check(state: State):
        good = state["review"].strip().upper().startswith("PASS")
        return END if good or state["drafts"] >= MAX_DRAFTS else "write"

    graph = StateGraph(State)
    graph.add_node("plan", plan)
    graph.add_node("write", write)
    graph.add_node("check", check)
    graph.add_edge(START, "plan")
    graph.add_edge("plan", "write")
    graph.add_edge("write", "check")
    graph.add_conditional_edges("check", after_check, ["write", END])
    return graph.compile()
