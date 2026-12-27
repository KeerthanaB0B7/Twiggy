"""REST chat endpoints for Genie (web app + scripts/genie_chat.py).

POST /api/chat        - one JSON response (reply + visible tool calls).
POST /api/chat/stream - Server-Sent Events: tool calls/results stream as they
                        happen, then the final reply and order state.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_user_id
from app.config import get_settings

router = APIRouter(prefix="/api", tags=["chat"])

_graph = None


def get_graph():
    global _graph
    if _graph is None:
        settings = get_settings()
        if not settings.GEMINI_API_KEY:
            raise HTTPException(status_code=503, detail="GEMINI_API_KEY is not configured")
        from app.agent.graph import build_graph
        from app.agent.llm import GeminiLLM

        _graph = build_graph(GeminiLLM(settings.GEMINI_MODEL, settings.GEMINI_API_KEY))
    return _graph


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str = Field(default="default", max_length=100)


class ToolCallView(BaseModel):
    name: str
    args: dict
    ok: bool
    summary: str


class ChatOut(BaseModel):
    reply: str
    tool_calls: list[ToolCallView]
    placed_order: dict | None
    pending_confirmation: dict | None


def _summarize(result: dict) -> str:
    if "error" in result:
        return str(result["error"])[:200]
    keys = list(result)[:6]
    return ", ".join(f"{k}={result[k]!r:.60}" for k in keys)[:300]


@router.post("/chat", response_model=ChatOut)
async def chat(body: ChatIn, user_id: int = Depends(get_user_id), db: Session = Depends(get_db)) -> ChatOut:
    from google.genai import types

    from app.agent.llm import content_text, function_calls
    from app.agent.tools import FORBIDDEN_TOOLS

    graph = get_graph()
    user_content = types.Content(role="user", parts=[types.Part(text=body.message)])
    config = {"configurable": {"thread_id": f"u{user_id}:{body.thread_id}", "user_id": user_id}}
    try:
        # Only the new user message: pending confirmation / high-value state persist
        # across turns via the checkpointer (passing them here would clobber them).
        result = await graph.ainvoke({"messages": [user_content]}, config)
    except Exception as e:
        # Model/API failures surface as a clean 502, never a stack trace to the user.
        raise HTTPException(status_code=502, detail=f"agent failed: {type(e).__name__}")

    messages = result["messages"]

    # Collect this turn's tool calls (everything after the last user text message).
    tool_calls: list[ToolCallView] = []
    turn_start = 0
    for i, content in enumerate(messages):
        if content.role == "user" and any(p.text for p in (content.parts or []) if p.function_response is None):
            turn_start = i
    responses_by_name: dict[str, dict] = {}
    for content in messages[turn_start:]:
        if content.role == "user":
            for part in content.parts or []:
                if part.function_response is not None:
                    responses_by_name.setdefault(part.function_response.name, part.function_response.response or {})
    for content in messages[turn_start:]:
        for call in function_calls(content):
            if call.name in FORBIDDEN_TOOLS:
                continue  # impossible by construction; belt and braces
            response = responses_by_name.get(call.name, {})
            tool_calls.append(
                ToolCallView(
                    name=call.name,
                    args=dict(call.args or {}),
                    ok="error" not in response,
                    summary=_summarize(response),
                )
            )

    reply = ""
    for content in reversed(messages):
        if content.role == "model":
            reply = content_text(content)
            if reply:
                break

    pending = result.get("pending")
    placed = result.get("placed_order")
    return ChatOut(reply=reply, tool_calls=tool_calls, placed_order=placed, pending_confirmation=pending)


@router.post("/chat/stream")
async def chat_stream(body: ChatIn, user_id: int = Depends(get_user_id), db: Session = Depends(get_db)):
    """SSE stream of this turn: tool_call / tool_result / reply / placed / done events."""
    from google.genai import types

    from app.agent.llm import content_text, function_calls
    from app.agent.tools import FORBIDDEN_TOOLS

    graph = get_graph()
    user_content = types.Content(role="user", parts=[types.Part(text=body.message)])
    config = {"configurable": {"thread_id": f"u{user_id}:{body.thread_id}", "user_id": user_id}}

    async def event_stream():
        def sse(payload: dict) -> str:
            return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

        try:
            async for update in graph.astream({"messages": [user_content]}, config, stream_mode="updates"):
                for node, patch in update.items():
                    if not isinstance(patch, dict):
                        continue
                    for content in patch.get("messages") or []:
                        for call in function_calls(content):
                            if call.name in FORBIDDEN_TOOLS:
                                continue
                            yield sse({"type": "tool_call", "name": call.name, "args": dict(call.args or {})})
                        for part in content.parts or []:
                            if part.function_response is not None:
                                resp = part.function_response.response or {}
                                yield sse(
                                    {
                                        "type": "tool_result",
                                        "name": part.function_response.name,
                                        "ok": "error" not in resp,
                                        "summary": _summarize(resp),
                                    }
                                )
                        text = content_text(content)
                        if text and content.role == "model" and node in ("gate", "place", "warn_high_value"):
                            # Deterministic replies (cancel notices, order receipts) stream immediately.
                            yield sse({"type": "reply", "text": text})
        except Exception as e:
            yield sse({"type": "error", "detail": f"agent failed: {type(e).__name__}"})
            return

        # Final state: last model reply + confirmation/order state.
        try:
            state = await graph.aget_state(config)
            values = state.values or {}
            reply = ""
            for content in reversed(values.get("messages") or []):
                if content.role == "model":
                    reply = content_text(content)
                    if reply:
                        break
            payload = {"type": "done", "reply": reply}
            if values.get("placed_order"):
                payload["placed_order"] = values["placed_order"]
            if values.get("pending"):
                payload["pending_confirmation"] = values["pending"]
            yield sse(payload)
        except Exception:
            yield sse({"type": "done", "reply": ""})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )