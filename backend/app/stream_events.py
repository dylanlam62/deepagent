"""AutoGPT-style agent visibility (future SSE / WebSocket payload contract).

The current demo returns a single POST /api/chat JSON bundle. For streaming loops,
emit a sequence of envelopes with the same run_id; UI appends to a timeline.

Event types (discriminated via "type"):
- run_start / run_end — session bounds
- intent — high-level classification (optional)
- tool_call / tool_result — each allowlisted tool invocation
- planner — DeepAgents todo / plan updates (optional)
- assistant_delta — token or segment of final answer (optional)
- hitl_request / hitl_resolve — human approval gate (optional)
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

StreamEventType = Literal[
    "run_start",
    "run_end",
    "intent",
    "planner",
    "tool_call",
    "tool_result",
    "assistant_delta",
    "assistant_final",
    "chat_complete",
    "hitl_request",
    "hitl_resolve",
    "error",
]


class AgentStreamEnvelope(BaseModel):
    """One server→client SSE line (UTF-8 JSON + newline). Same schema WebSocket-compatible."""

    v: Literal[1] = 1
    type: StreamEventType
    run_id: str
    ts_ms: int
    seq: int = Field(ge=0, description="Monotonic within run_id for reordering")


class AgentStreamPayload(BaseModel):
    """Unified payload carrier; omit fields not relevant to event type."""

    title: str | None = Field(default=None, description="Human heading for timeline row")
    detail: str | None = Field(default=None, description="Safe short description (no secrets)")
    tool_name: str | None = Field(default=None, description="Canonical tool registry id")
    tool_args_summary: dict[str, Any] | None = Field(
        default=None,
        description="Redacted / truncated arguments for display only",
    )
    tool_result_summary: str | None = Field(
        default=None,
        description="Truncated string or reference id; avoid raw payloads",
    )
    citations: list[dict[str, str]] | None = Field(
        default=None,
        description='e.g. [{"title","system","reference"}]',
    )
    hitl_prompt: str | None = Field(default=None, description="What needs approval")
    hitl_fields: list[dict[str, Any]] | None = Field(
        default=None,
        description="Structured prompts incl. optional suggested_value + suggestion_sources",
    )
    error_code: str | None = None
    error_message: str | None = None
    chat_response: dict[str, Any] | None = Field(
        default=None,
        description="Full ChatResponse.model_dump() when envelope.type == chat_complete",
    )


class AgentStreamEvent(BaseModel):
    """Full event = envelope + optional payload."""

    envelope: AgentStreamEnvelope
    payload: AgentStreamPayload | None = None
