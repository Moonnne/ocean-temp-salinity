"""对话入口：校验请求参数，调用助手服务并映射上游故障。"""

from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from server.api.dependencies import AppSettings
from server.api.responses import ApiResponse, errors, success
from server.api.schemas import AssistantReply
from server.assistant import service as assistant

router = APIRouter(prefix="/assistant", tags=["Assistant"])

Content = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
SessionId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: Content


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
    except assistant.NotConfigured:
        raise HTTPException(503, "Assistant is not configured.") from None
    except assistant.UpstreamError as exc:
        raise HTTPException(503, str(exc)) from None
    return success(AssistantReply(**reply, session_id=session_id))
