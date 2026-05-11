export type StepStatus = "pending" | "running" | "completed" | "needs_review" | "blocked";

export type OutputFormat = "markdown" | "html" | "docx";

export interface ChatBubble {
  role: "user" | "assistant";
  content: string;
}

export interface HitlInputField {
  field_id: string;
  label: string;
  hint?: string | null;
  required?: boolean;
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
  output_artifact?: OutputArtifact | null;
}

export interface LlmConfig {
  model: string;
  apiKey: string;
  baseUrl: string;
  enableLiveAgent: boolean;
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
