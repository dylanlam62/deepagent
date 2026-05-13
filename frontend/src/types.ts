export type StepStatus = "pending" | "running" | "completed" | "needs_review" | "blocked";

export type OutputFormat = "markdown" | "html" | "docx";

export type WorkflowKind = "form8" | "excel" | "erp" | "reporting" | "general";

export interface ChatBubble {
  role: "user" | "assistant";
  content: string;
}

export interface HitlInputField {
  field_id: string;
  label: string;
  hint?: string | null;
  /** Short empty-state watermark; longer guidance stays in `hint`. */
  placeholder?: string | null;
  required?: boolean;
  /** Server-provided draft; not submitted until the user applies or types their own answer. */
  suggested_value?: string | null;
  suggestion_sources?: SourceRef[];
}

export interface OutputArtifact {
  filename: string;
  mime_type: string;
  content_base64: string;
}

export interface AgentStep {
  id: string;
  title: string;
  detail: string;
  status: StepStatus;
  tool?: string | null;
}

export interface SourceRef {
  title: string;
  system: string;
  reference: string;
}

export interface ChatResponse {
  session_id: string;
  answer: string;
  steps: AgentStep[];
  sources: SourceRef[];
  suggested_actions: string[];
  needs_human_review: boolean;
  pending_hitl?: boolean;
  hitl_prompt?: string | null;
  hitl_fields?: HitlInputField[];
  /** Explains that checklist suggestions are research aids only. */
  hitl_suggestions_disclaimer?: string | null;
  output_artifact?: OutputArtifact | null;
}

export interface LlmConfig {
  model: string;
  apiKey: string;
  baseUrl: string;
  enableLiveAgent: boolean;
}

export type PipelineStageRole = "route" | "agent_loop" | "human_gate" | "draft";

export interface WorkspacePipelineStage {
  id: string;
  label: string;
  role: PipelineStageRole;
}

export interface WorkspaceSettings {
  pipeline_stages: WorkspacePipelineStage[];
  /** Empty means all finance tools are allowed. */
  enabled_tool_ids: string[];
  skill_instructions: string;
  human_checkpoint: {
    summary: string;
    reviewer_focus: string;
  };
  /** When non-empty, replaces default Form 8 checklist (field_id must match payload keys). */
  custom_hitl_fields: HitlInputField[];
}

/** Mirrors backend ``WorkspaceProfilesBundle`` — one settings record per finance lane. */
export interface WorkspaceProfilesBundle {
  profiles: Record<WorkflowKind, WorkspaceSettings>;
}

export interface FlowDefinition {
  id: string;
  name: string;
  description: string;
  owner: string;
  trigger: string;
  steps: AgentStep[];
  prompt_template: string;
  tags: string[];
  created_at: string;
  updated_at: string;
}

export interface ExcelProfile {
  file_name: string;
  sheets: Array<Record<string, string | number | boolean>>;
  recommendations: string[];
  visualization_ideas: string[];
}
