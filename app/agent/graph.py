r"""Genie's LangGraph: agent (Gemini) <-> tools, with confirmation logic in CODE.

The model gets 7 tools (search, menu, add_to_cart, view_cart, preview_order,
track_order, cancel_order) - never place_order. After preview_order the graph stores
the confirmation id in state; only a deterministic "yes" from the user makes CODE
call place_order (with a second explicit yes required above Rs 2,000).

Graph:
    START -> budget -> gate --(new instruction)--------> agent <----+
                |          (Command goto)                   |
                |--(yes, total<=2000)----> place -----------+-> END
                |--(yes, total>2000)----> warn_high_value -> END (awaits second yes)
                |--(no / clear)---------> END (deterministic reply)
    agent --(function calls, steps<MAX)--> tools --+
          \-(text or step limit)-----------------> END

The budget node extracts any budget the user states in chat ("under 150") into
state.stated_budget; the tools node then hard-caps preview_order at it - so the
budget guard no longer depends on the model cooperating.
"""
from __future__ import annotations

import operator
import re
from typing import Annotated, Any, TypedDict

from google.genai import types
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, RunnableConfig
from sqlalchemy.orm import Session

from app.agent.llm import content_text, function_calls
from app.agent.prompts import build_system_prompt
from app.agent import tools as agent_tools
from app.services import auth
from app.services.errors import ServiceError

MAX_TOOL_STEPS = 10  # cap on agent<->tools rounds per user turn
HIGH_VALUE_RS = 2000

# "under 150", "spicy under ₹300", "budget 400", "up to 2,000" -> the number.
BUDGET_RE = re.compile(
    r"\b(?:under|below|less\s+than|within|up\s+to|upto|max(?:imum)?|budget)\D{0,4}(?:₹|rs\.?|inr)?\s*(\d[\d,]*)",
    re.IGNORECASE,
)

YES_WORDS = {
    "yes", "y", "yeah", "yep", "ya", "yup", "sure", "ok", "okay", "k", "confirm",
    "confirmed", "place", "place it", "place order", "order", "order it", "go ahead",
    "proceed", "do it", "correct", "right", "done", "sounds good", "perfect",
    "haan", "ha", "ji", "ha ji", "please do", "ship it",
}
NO_WORDS = {
    "no", "nope", "nah", "stop", "cancel", "wait", "hold on", "dont", "don t",
    "never mind", "nevermind", "no thanks", "no thank you",
}


class AgentState(TypedDict):
    messages: Annotated[list[types.Content], operator.add]
    pending: dict | None  # {"confirmation_id": str, "total": int, "high_value": bool}
    hv_awaiting: bool  # waiting for the SECOND yes on a high-value order
    steps: int  # agent<->tools rounds this turn
    note: str | None  # one-shot note injected into the next system prompt
    placed_order: dict | None  # set by the place node
    stated_budget: int | None  # budget the user stated in chat (hard cap on preview)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9\s₹]", "", text.lower().strip()).strip()


def _is_yes(text: str) -> bool:
    return _norm(text) in YES_WORDS


def _is_no(text: str) -> bool:
    return _norm(text) in NO_WORDS


def _last_user_text(messages: list[types.Content]) -> str:
    for content in reversed(messages):
        if content.role == "user":
            texts = [p.text for p in (content.parts or []) if p.text and p.function_response is None]
            if texts:
                return "".join(texts)
    return ""


def _model_msg(text: str) -> types.Content:
    return types.Content(role="model", parts=[types.Part(text=text)])


def _rs(amount: int) -> str:
    return f"Rs {amount:,}"


def build_graph(llm, *, session_factory=None, checkpointer=None):
    """Compile the graph. session_factory defaults to the app's SessionLocal (tests inject their own)."""

    def get_session() -> Session:
        if session_factory is not None:
            return session_factory()
        from app.db.session import SessionLocal

        return SessionLocal()

    def load_user(config: RunnableConfig):
        db = get_session()
        user = auth.get_user(db, config["configurable"]["user_id"])
        if user is None:
            db.close()
            raise ServiceError("user no longer exists", "auth")
        return db, user

    # ---------------- nodes ----------------

    async def budget(state: AgentState, config: RunnableConfig) -> dict:
        """Extract a budget stated in chat into state (code-side, deterministic).

        Returning {} keeps the previous value, so "make it two" after "under 150"
        does not lose the cap.
        """
        m = BUDGET_RE.search(_last_user_text(state["messages"]))
        if m:
            return {"stated_budget": int(m.group(1).replace(",", ""))}
        return {}

    async def gate(state: AgentState, config: RunnableConfig) -> Command:
        """Route a fresh user message: confirmation replies are handled deterministically.

        Returns Command(goto=...) so routing is explicit and cannot drift from state.
        """
        text = _last_user_text(state["messages"])
        pending = state.get("pending")

        if state.get("hv_awaiting"):
            if _is_yes(text):
                return Command(update={"steps": 0}, goto="place")
            if _is_no(text):
                return Command(
                    update={
                        "steps": 0,
                        "messages": [_model_msg("No problem - I've cancelled the pending order. Nothing was ordered. What would you like instead?")],
                        "pending": None,
                        "hv_awaiting": False,
                    },
                    goto=END,
                )
            return Command(
                update={
                    "steps": 0,
                    "pending": None,
                    "hv_awaiting": False,
                    "note": "The user changed the subject; the pending high-value order preview was cancelled. Nothing was ordered.",
                },
                goto="agent",
            )

        if pending:
            if _is_yes(text):
                if pending.get("high_value"):
                    return Command(update={"steps": 0}, goto="warn_high_value")
                return Command(update={"steps": 0}, goto="place")
            if _is_no(text):
                return Command(
                    update={
                        "steps": 0,
                        "messages": [_model_msg("No problem - I've discarded that preview. Nothing was ordered. What would you like instead?")],
                        "pending": None,
                    },
                    goto=END,
                )
            return Command(
                update={
                    "steps": 0,
                    "pending": None,
                    "note": "The user sent a new message instead of confirming, so the previous preview was discarded. Nothing was ordered. If they want to order, run preview_order again.",
                },
                goto="agent",
            )

        return Command(update={"steps": 0}, goto="agent")

    async def agent(state: AgentState, config: RunnableConfig) -> dict:
        db, user = load_user(config)
        try:
            profile = user.profile
            system = build_system_prompt(
                city=profile.city if profile else None,
                diet=profile.diet if profile else "nonveg",
                allergens=list(profile.allergens) if profile and profile.allergens else [],
                budget=profile.default_budget if profile else 500,
            )
            if state.get("note"):
                system += f"\n\nNOTE FROM THE SYSTEM: {state['note']}"
            content = await llm.complete(system, list(state["messages"]), agent_tools.declarations())
        finally:
            db.close()

        updates: dict = {"messages": [content], "note": None}
        if function_calls(content) and state.get("steps", 0) >= MAX_TOOL_STEPS:
            updates["messages"] = [
                content,
                _model_msg("I've hit my step limit for this request - please tell me what you'd like and I'll start fresh."),
            ]
            return updates  # route: end
        return updates

    async def tools(state: AgentState, config: RunnableConfig) -> dict:
        import anyio

        last = state["messages"][-1]
        db, user = load_user(config)
        responses: list[types.Part] = []
        pending = state.get("pending")
        try:
            for call in function_calls(last):
                try:
                    args = dict(call.args or {})
                    if call.name == "preview_order":
                        # Hard budget cap from chat, regardless of what the model passed.
                        stated = state.get("stated_budget")
                        if stated is not None:
                            mt = args.get("max_total")
                            args["max_total"] = min(int(mt), stated) if mt else stated
                    result = await anyio.to_thread.run_sync(
                        lambda c=call, a=args: agent_tools.call_tool(c.name, db, user, a)
                    )
                    if call.name == "preview_order":
                        pending = {
                            "confirmation_id": result["confirmation_id"],
                            "total": result["total"],
                            "high_value": result["total"] > HIGH_VALUE_RS,
                        }
                    responses.append(
                        types.Part.from_function_response(name=call.name, response={"result": result})
                    )
                except ServiceError as e:
                    responses.append(
                        types.Part.from_function_response(name=call.name, response={"error": str(e)})
                    )
                except Exception as e:  # pragma: no cover - crash guard
                    responses.append(
                        types.Part.from_function_response(name=call.name, response={"error": f"tool crashed: {type(e).__name__}"})
                    )
        finally:
            db.close()
        return {
            "messages": [types.Content(role="user", parts=responses)],
            "steps": state.get("steps", 0) + 1,
            "pending": pending,
        }

    async def place(state: AgentState, config: RunnableConfig) -> dict:
        """CODE - not the model - places the order, only reachable via an explicit yes."""
        import anyio

        db, user = load_user(config)
        pending = state["pending"]
        acknowledge = bool(state.get("hv_awaiting"))
        try:
            order = await anyio.to_thread.run_sync(
                lambda: _place(db, user, pending["confirmation_id"], acknowledge)
            )
        except ServiceError as e:
            return {
                "messages": [_model_msg(f"I couldn't place that order: {e}. The cart may have changed - want me to preview it again?")],
                "pending": None,
                "hv_awaiting": False,
                "placed_order": None,
            }
        finally:
            db.close()
        return {
            "messages": [
                _model_msg(
                    f"Order placed! 🎉 Order id {order['order_id']}, status {order['status']}, total {_rs(order['total'])}. "
                    "Ask me to track it anytime."
                )
            ],
            "pending": None,
            "hv_awaiting": False,
            "placed_order": order,
            "stated_budget": None,  # budget applies to one order flow only
        }

    def _place(db, user, confirmation_id, acknowledge):
        from app.services import orders as order_service

        return order_service.place_order(db, user, confirmation_id, acknowledge)

    async def warn_high_value(state: AgentState, config: RunnableConfig) -> dict:
        total = state["pending"]["total"]
        return {
            "messages": [
                _model_msg(
                    f"Heads up: this order totals {_rs(total)}, which is above Rs {HIGH_VALUE_RS:,}. "
                    "Please reply 'yes' once more to confirm you're happy with the higher amount."
                )
            ],
            "hv_awaiting": True,
        }

    # ---------------- wiring ----------------

    def route_agent(state: AgentState) -> str:
        last = state["messages"][-1]
        return "tools" if function_calls(last) else END

    builder = StateGraph(AgentState)
    builder.add_node("budget", budget)
    builder.add_node("gate", gate)
    builder.add_node("agent", agent)
    builder.add_node("tools", tools)
    builder.add_node("place", place)
    builder.add_node("warn_high_value", warn_high_value)
    builder.add_edge(START, "budget")
    builder.add_edge("budget", "gate")
    # gate routes itself with Command(goto=...); agent -> tools loop is a conditional edge.
    builder.add_conditional_edges("agent", route_agent, {"tools": "tools", END: END})
    builder.add_edge("tools", "agent")
    builder.add_edge("place", END)
    builder.add_edge("warn_high_value", END)

    return builder.compile(checkpointer=checkpointer or MemorySaver())