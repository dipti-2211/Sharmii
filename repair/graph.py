"""LangGraph batch: collect all calls before allocating shared technician capacity."""
import json
import re
from typing import TypedDict

from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, START, StateGraph

from .language import DATA, answer, extract, flags, hindi
from .schedule import allocate

MENU = "Press 1 to confirm tomorrow’s visit, 2 to cancel, 3 to reschedule."
ASK = ("Please describe the appliance problem, address landmark and preferred start "
       "(9 am, 11 am, 2 pm or 4 pm). उपकरण की समस्या, नज़दीकी पहचान और समय बताएं।")
ACK = {"1": "Thank you for confirming.", "2": "Your visit is cancelled.",
       "3": "Let's check another time.", None: "No answer."}
FAQ = RunnableLambda(lambda x: answer(**x), name="retrieve_and_answer")


class State(TypedDict, total=False):
    day: dict
    model: str | None
    index: int
    calls: dict
    current: dict
    decisions: dict
    queue: list


def load_day():
    return json.loads((DATA / "day.json").read_text())


def visit(state):
    return state["day"]["visits"][state.get("index", 0)]


def turn(c, speaker, text):
    c["transcript"].append({"role": speaker, "text": text})


def calling_agent(state):
    v = visit(state)
    key = v["key"]
    c = dict(transcript=[], issue=None, details=None, faq=None, do_not_call=False)
    turn(c, "agent", MENU)
    turn(c, "customer" if key is not None else "system", key if key is not None else "No answer")
    f = flags(key or "")
    c["do_not_call"] = f["opt_out"]
    if f["urgent"] or f["opt_out"]:
        c["issue"] = "urgent" if f["urgent"] else "opt_out"
    elif key in ACK:
        if key is None:
            c["issue"] = "no_answer"
        else:
            turn(c, "agent", ACK[key])
    elif is_question(key):
        c["question"] = key
    else:
        c["issue"] = "wrong_key"
        turn(c, "agent", "That key is invalid. Please use 1, 2 or 3.")
    return {"current": c}


def is_question(text):
    return bool(re.search(r"\?|^(how|what|can|is |do you|when|why|where|क्या|कितना|कब|कैसे)", text.strip(), re.I))


def after_call(state):
    c = state["current"]
    if c["issue"] or visit(state)["key"] == "2":
        return "collect"
    return "faq" if "question" in c else "detail_agent"


def detail_agent(state):
    v = visit(state)
    c = state["current"].copy()
    c["transcript"] = list(c["transcript"])
    turn(c, "agent", ASK)
    reply = v.get("reply", "").strip()
    question = v.get("question", "").strip()
    if question:
        turn(c, "customer", question)
    if reply and (not question or flags(reply)["urgent"] or flags(reply)["opt_out"]):
        turn(c, "customer", reply)
    f = flags(question + " " + reply)
    c["do_not_call"] = f["opt_out"]
    if f["urgent"] or f["opt_out"]:
        c["issue"] = "urgent" if f["urgent"] else "opt_out"
    elif f["unavailable"] and not (question or is_question(reply)):
        c["issue"] = "unavailable"
    elif question or is_question(reply):
        c["question"] = question or reply
    else:
        c = parse_reply(c, reply, state.get("model"))
    return {"current": c}


def parse_reply(c, reply, model):
    f = flags(reply)
    try:
        c["details"] = extract(reply, model)
    except Exception as exc:
        c.update(issue="extraction_error", error=type(exc).__name__)
        return c
    if f["unavailable"]:
        c["issue"] = "unavailable"
    elif f["unclear"] or not all(c["details"].values()):
        c["issue"] = "unclear"
    return c


def faq(state):
    v = visit(state)
    c = state["current"].copy()
    c["transcript"] = list(c["transcript"])
    c["faq"] = FAQ.invoke({"question": c["question"], "model": state.get("model")})
    turn(c, "agent", c["faq"]["text"])
    if not c["faq"]["source"]:
        c["issue"] = "unknown_faq"
    elif v.get("question") and v.get("reply"):
        turn(c, "customer", v["reply"])
        c = parse_reply(c, v["reply"], state.get("model"))
    else:
        c["issue"] = "unclear"
    return {"current": c}


def collect(state):
    return {"calls": {**state.get("calls", {}), visit(state)["id"]: state["current"]},
            "index": state.get("index", 0) + 1}


def decision_agent(state):
    decisions = allocate(state["day"], state["calls"])
    calls = {}
    for v in state["day"]["visits"]:
        ident = v["id"]
        c = state["calls"][ident].copy()
        c["transcript"] = list(c["transcript"])
        d = decisions[ident]
        if c["do_not_call"]:
            turn(c, "agent", "We will not call you again.")
        if d["status"] == "scheduled":
            time = d["slot"] + ":00"
            text = f"कल {time} बजे आपकी विज़िट तय है।" if hindi(v["reply"]) else f"Your visit is booked for tomorrow at {time}."
            turn(c, "agent", text)
        elif d["code"] == "urgent":
            turn(c, "agent", "I am escalating this immediately to a human specialist.")
        elif d["code"] == "full":
            turn(c, "agent", "That time is full. Our team will help find another time.")
        elif d["code"] in ("unclear", "extraction_error", "conflict", "unavailable", "unchanged"):
            turn(c, "agent", "Your visit is on hold. Our team will clarify the details.")
        calls[ident] = c
    return {"decisions": decisions, "calls": calls, "queue": []}


def human_handoff(state):
    queue = [{"id": i, "priority": "urgent" if d["code"] == "urgent" else "normal",
              "reason": d["reason"], "contact": "no calls" if state["calls"][i]["do_not_call"] else "review"}
             for i, d in state["decisions"].items() if d["human"]]
    return {"queue": sorted(queue, key=lambda item: item["priority"] != "urgent")}


def build():
    graph = StateGraph(State)
    for node in (calling_agent, detail_agent, faq, collect, decision_agent, human_handoff):
        graph.add_node(node)
    graph.add_edge(START, "calling_agent")
    graph.add_conditional_edges("calling_agent", after_call, ["collect", "detail_agent", "faq"])
    graph.add_conditional_edges("detail_agent", lambda s: "faq" if "question" in s["current"]
                                else "collect", ["faq", "collect"])
    graph.add_edge("faq", "collect")
    graph.add_conditional_edges("collect", lambda s: "calling_agent" if s["index"] < len(s["day"]["visits"])
                                else "decision_agent", ["calling_agent", "decision_agent"])
    graph.add_conditional_edges("decision_agent", lambda s: "human_handoff" if
                                any(d["human"] for d in s["decisions"].values()) else END, ["human_handoff", END])
    graph.add_edge("human_handoff", END)
    return graph.compile(name="Repair visits")


APP = build()


def run(day, model=None, config=None):
    if not day["visits"]:
        raise ValueError("At least one booking is required")
    return APP.invoke({"day": day, "model": model}, config={"recursion_limit": 10 + 5 * len(day["visits"]), **(config or {})})
