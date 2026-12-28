"""对话入口：校验请求参数，调用助手服务并映射上游故障。"""

from asyncio import sleep
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.sse import EventSourceResponse
from starlette.concurrency import iterate_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from server.api.dependencies import AppSettings
from server.api.responses import ApiResponse, errors, success
from server.api.schemas import AssistantReply
from server.assistant import service as assistant
from server.assistant.attachments import MapContext

router = APIRouter(prefix="/assistant", tags=["Assistant"])

Content = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
SessionId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: Content


class SessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: SessionId


@router.post("/sessions/clear", responses=errors(422))
def clear_session(body: SessionRequest) -> ApiResponse[None]:
    assistant.clear_session(body.session_id)
    return success(None)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: Content
    session_id: SessionId | None = None
    history: Annotated[list[Message], Field(max_length=20)] = Field(default_factory=list)


@router.post("/chat", responses=errors(422, 503))
def chat(body: ChatRequest, settings: AppSettings) -> ApiResponse[AssistantReply]:
    history = [dict(role=item.role, content=item.content) for item in body.history]
    session_id = body.session_id or uuid4().hex
    try:
        reply = assistant.chat(settings.assistant, body.message, history, session_id)
    except (assistant.NotConfigured, assistant.UpstreamError) as exc:
        raise HTTPException(503, str(exc)) from None
    return success(AssistantReply(**reply, session_id=session_id))


class StreamRequest(ChatRequest):
    map_context: MapContext | None = None
    resume: bool = Field(default=False, strict=True)


def _prepare_stream(body: StreamRequest, settings: AppSettings):
    """Validate before FastAPI sends the SSE status and headers."""
    session_id = body.session_id or uuid4().hex
    history = [item.model_dump() for item in body.history]
    try:
        return session_id, assistant.stream(settings.assistant, body.message, history, session_id,
                                            resume=body.resume, defer_wait=True, map_context=body.map_context)
    except assistant.NotConfigured as exc:
        raise HTTPException(503, str(exc)) from None


@router.post("/chat/stream", response_class=EventSourceResponse, responses={
    200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}},
    # FastAPI otherwise inherits the stream media type for every error model.
    **{status: {"content": {"application/json": {"schema": ApiResponse[None].model_json_schema()}}}
       for status in (422, 503)},
})
async def chat_stream(prepared=Depends(_prepare_stream)):
    session_id, events = prepared
    async for event in iterate_in_threadpool(events):
        if event["type"] == "done":
            event = {**event, "session_id": session_id}
        yield event
        if event["type"] == "retry":
            # Disconnects cancel the wait without tying up an HTTP worker.
            await sleep(event["delay_seconds"])
