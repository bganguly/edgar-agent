import json
import uuid
from typing import AsyncGenerator

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from agent import run_agent
from sessions import append_message, get_history

router = APIRouter()

MAX_AGENT_MESSAGES = 100


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str
    messages: list | None = None  # full agent messages from frontend (stateless mode)


@router.post("/chat")
async def chat(req: ChatRequest):
    session_id = req.session_id or str(uuid.uuid4())

    starting_fresh = False
    if req.messages is not None:
        # Stateless mode: frontend owns the history
        prior_messages = list(req.messages)
    else:
        prior_messages = get_history(session_id)
        if req.session_id and not prior_messages:
            starting_fresh = True

    all_messages = prior_messages + [{"role": "user", "content": req.message}]

    async def event_stream() -> AsyncGenerator[dict, None]:
        if starting_fresh:
            yield {"data": json.dumps({"type": "starting_fresh"})}

        final_messages = None
        async for chunk in run_agent(all_messages):
            data = json.loads(chunk)
            if data["type"] == "done":
                final_messages = data.get("messages", [])
            else:
                yield {"data": chunk}

        if final_messages:
            # Legacy session store (best-effort; lost on restart)
            for msg in final_messages[len(all_messages):]:
                append_message(session_id, msg)
            # Send capped history to frontend so it owns state going forward
            capped = final_messages[-MAX_AGENT_MESSAGES:]
            yield {"data": json.dumps({"type": "messages", "messages": capped})}

        yield {"data": json.dumps({"type": "session_id", "session_id": session_id})}

    return EventSourceResponse(event_stream())


@router.get("/sessions/{session_id}/history")
async def history(session_id: str):
    msgs = get_history(session_id)
    if not msgs:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"session_id": session_id, "messages": msgs}
