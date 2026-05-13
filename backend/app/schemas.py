from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


StepStatus = Literal["pending", "running", "completed", "needs_review", "blocked"]

PipelineStageRole = Literal["route", "agent_loop", "human_gate", "draft"]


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
    placeholder: str | None = None
    required: bool = True
    suggested_value: str | None = Field(
        default=None,
        description=(
            "Draft text from policy / ERP / market tools—not submitted until the user edits or applies it."
        ),
    )
    suggestion_sources: list[SourceRef] = Field(default_factory=list)


class Form8InputPayload(BaseModel):
    """Structured inputs Finance provides before a Form 8 draft is generated."""

    model_config = ConfigDict(extra="allow")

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


class PipelineStage(BaseModel):
    """Single gate on the mission strip — ``role`` drives progress colouring."""

    id: str
    label: str
    role: PipelineStageRole = "route"


class HumanCheckpointSettings(BaseModel):
    """Guidance Finance attaches to HITL / reviewer gates."""

    summary: str = ""
    reviewer_focus: str = ""


def default_workspace_pipeline() -> list[PipelineStage]:
    return [
        PipelineStage(id="route", label="Route request", role="route"),
        PipelineStage(id="loop", label="Agent loop & tools", role="agent_loop"),
        PipelineStage(id="gate", label="Human checkpoint", role="human_gate"),
        PipelineStage(id="out", label="Draft & review", role="draft"),
    ]


WorkspaceProfileKey = Literal["form8", "excel", "erp", "reporting", "general"]

WORKSPACE_PROFILE_KEYS: tuple[WorkspaceProfileKey, ...] = ("form8", "excel", "erp", "reporting", "general")


class WorkspaceSettings(BaseModel):
    """Configurable workspace behaviour — persisted in Redis (Settings UI)."""

    pipeline_stages: list[PipelineStage] = Field(default_factory=default_workspace_pipeline)
    enabled_tool_ids: list[str] = Field(
        default_factory=list,
        description="Subset of finance tools allowed for DeepAgents; empty means all.",
    )
    skill_instructions: str = Field(
        default="",
        description="Extra system-level guidance (skills / operating procedures) appended for live agent runs.",
    )
    human_checkpoint: HumanCheckpointSettings = Field(default_factory=HumanCheckpointSettings)
    custom_hitl_fields: list[HitlInputField] = Field(
        default_factory=list,
        description="When non-empty, replaces default Form 8 checklist definitions.",
    )

    @field_validator("enabled_tool_ids", mode="before")
    @classmethod
    def normalize_tool_ids(cls, v: object) -> list[str]:
        if not isinstance(v, list):
            return []
        out: list[str] = []
        for item in v:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
        return out

    @model_validator(mode="after")
    def pipeline_fallback(self) -> "WorkspaceSettings":
        if not self.pipeline_stages:
            self.pipeline_stages = default_workspace_pipeline()
        return self


class WorkspaceProfilesBundle(BaseModel):
    """One workspace configuration per finance lane (Form 8, Excel, ERP, …)."""

    profiles: dict[str, WorkspaceSettings] = Field(default_factory=dict)

    @model_validator(mode="after")
    def ensure_all_lanes(self) -> "WorkspaceProfilesBundle":
        blank = WorkspaceSettings()
        for key in WORKSPACE_PROFILE_KEYS:
            if key not in self.profiles:
                self.profiles[key] = blank.model_copy(deep=True)
        return self


def default_workspace_profiles_bundle() -> WorkspaceProfilesBundle:
    """Lane defaults include differentiated skill hints so settings UI reflects each use case."""

    snippets: dict[WorkspaceProfileKey, str] = {
        "form8": (
            "Lane: Form 8 / business cases. Prioritize sponsor, funding source, quantified benefits, and cost signals "
            "before drafting; call draft_form8_business_case once checklist facts are substantive."
        ),
        "excel": (
            "Lane: Excel digitalisation. Prefer analyze_excel_workbook and create_visualization_spec; surface "
            "data-quality risks before recommending visuals."
        ),
        "erp": (
            "Lane: ERP / AP / procurement lookups. Use lookup_erp_record with identifiers supplied by the user; "
            "never fabricate balances or posting status."
        ),
        "reporting": (
            "Lane: FP&A commentary. Tie narratives to variance drivers and steer toward measurable impacts and "
            "period context."
        ),
        "general": (
            "General finance copilot: use policy search for factual routing and keep governed-tool discipline."
        ),
    }
    profiles: dict[str, WorkspaceSettings] = {}
    for key in WORKSPACE_PROFILE_KEYS:
        ws = WorkspaceSettings()
        ws.skill_instructions = snippets[key]
        profiles[key] = ws
    return WorkspaceProfilesBundle(profiles=profiles)


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    flow_id: str | None = None
    user_role: str = "finance_user"
    llm_config: LlmConfig | None = None
    form8_inputs: Form8InputPayload | None = None
    output_format: OutputFormat = "markdown"
    conversation_history: list[ChatTurn] = Field(default_factory=list)
    workflow_profile_key: WorkspaceProfileKey | None = Field(
        default=None,
        description="Optional starter-workflow hint from the UI; otherwise inferred server-side.",
    )
    workspace_settings: WorkspaceSettings | None = Field(
        default=None,
        exclude=True,
        description="Merged server-side from Redis — ignored if supplied by clients.",
    )

    @model_validator(mode="before")
    @classmethod
    def strip_client_workspace(cls, data: object) -> object:
        if isinstance(data, dict) and "workspace_settings" in data:
            data = {**data}
            data.pop("workspace_settings", None)
        return data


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
    hitl_suggestions_disclaimer: str | None = None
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
