from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


StepStatus = Literal["pending", "running", "completed", "needs_review", "blocked"]


class AgentStep(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    title: str
    detail: str
    status: StepStatus = "pending"
    tool: str | None = None


class SourceRef(BaseModel):
    title: str
    system: str
    reference: str


class LlmConfig(BaseModel):
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    enable_live_agent: bool = True


OutputFormat = Literal["markdown", "html", "docx"]


class HitlInputField(BaseModel):
    """Single checklist item for human-in-the-loop forms (mirrors frontend fields)."""

    field_id: str
    label: str
    hint: str | None = None
    required: bool = True


class Form8InputPayload(BaseModel):
    """Structured inputs Finance provides before a Form 8 draft is generated."""

    project_name: str | None = None
    sponsor_dept: str | None = None
    cost_center: str | None = None
    capex_or_opex: str | None = None
    expected_benefits: str | None = None
    cost_estimate: str | None = None
    timeline: str | None = None
    risks_and_controls: str | None = None
    additional_context: str | None = None


class OutputArtifact(BaseModel):
    filename: str
    mime_type: str
    content_base64: str


class ChatTurn(BaseModel):
    """One role/content pair — server loads prior turns from Redis when session_id is set."""

    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    flow_id: str | None = None
    user_role: str = "finance_user"
    llm_config: LlmConfig | None = None
    form8_inputs: Form8InputPayload | None = None
    output_format: OutputFormat = "markdown"
    conversation_history: list[ChatTurn] = Field(default_factory=list)


class ChatResponse(BaseModel):
    session_id: str
    answer: str
    steps: list[AgentStep]
    sources: list[SourceRef] = Field(default_factory=list)
    suggested_actions: list[str] = Field(default_factory=list)
    needs_human_review: bool = True
    pending_hitl: bool = False
    hitl_prompt: str | None = None
    hitl_fields: list[HitlInputField] = Field(default_factory=list)
    output_artifact: OutputArtifact | None = None


class FlowDefinition(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    description: str = ""
    owner: str = "finance_user"
    trigger: str = "manual"
    steps: list[AgentStep] = Field(default_factory=list)
    prompt_template: str
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class SaveFlowRequest(BaseModel):
    name: str
    description: str = ""
    prompt_template: str
    steps: list[AgentStep] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class RunFlowRequest(BaseModel):
    llm_config: LlmConfig | None = None
    form8_inputs: Form8InputPayload | None = None
    output_format: OutputFormat = "markdown"


class ExcelProfile(BaseModel):
    file_name: str
    sheets: list[dict[str, Any]]
    recommendations: list[str]
    visualization_ideas: list[str]
