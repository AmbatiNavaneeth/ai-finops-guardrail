"""
Pydantic models describing the OpenAI-compatible `/v1/chat/completions`
request and response shape.

Why we define these instead of accepting a raw dict:
- Validation: malformed client requests get a clean 422 instead of an
  obscure crash deep in provider-forwarding code.
- Documentation: FastAPI uses these to generate OpenAPI docs automatically.
- Future milestones (cache identity, router) need structured access to
  `messages`, `model`, and generation parameters — a raw dict makes that
  error-prone.

We deliberately only model the fields this project currently uses.
Unknown/extra fields from the client (e.g. provider-specific extensions)
are preserved via `model_config = ConfigDict(extra="allow")` so we don't
silently drop something the client sent and expects echoed back or
forwarded to the provider.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    name: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None

    model_config = ConfigDict(extra="allow")


class ChatCompletionRequest(BaseModel):
    model: str
    messages: list[ChatMessage]
    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    n: int | None = None
    stop: list[str] | str | None = None
    presence_penalty: float | None = None
    frequency_penalty: float | None = None
    user: str | None = None

    # Present so we can detect and reject it explicitly in milestone 1
    # (streaming is out of scope until a later milestone).
    stream: bool = False

    # Tools/function-calling. Milestone 1 forwards these through as-is;
    # milestone 3 will use the presence of `tools` to make a request
    # ineligible for semantic caching.
    tools: list[dict[str, Any]] | None = None
    tool_choice: str | dict[str, Any] | None = None

    model_config = ConfigDict(extra="allow")


class ErrorDetail(BaseModel):
    message: str
    type: str
    code: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


def build_error_response(message: str, error_type: str, code: str | None = None) -> dict[str, Any]:
    """
    Builds an OpenAI-style error body: {"error": {"message", "type", "code"}}.
    Centralized here so every part of the app raises errors in a shape
    OpenAI SDK clients already know how to parse.
    """
    return ErrorResponse(
        error=ErrorDetail(message=message, type=error_type, code=code)
    ).model_dump(exclude_none=True)
