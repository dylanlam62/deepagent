import type { AgentStreamEvent } from "./streamEventTypes";
import type {
  ChatResponse,
  ExcelProfile,
  FlowDefinition,
  LlmConfig,
  OutputFormat,
  WorkspaceProfilesBundle,
  WorkflowKind,
} from "./types";

/** Prefer same-origin `/api` so Docker/nginx can proxy; override with VITE_API_BASE_URL when needed. */
function resolveApiBaseUrl(): string {
  const raw = import.meta.env.VITE_API_BASE_URL as string | undefined;
  if (typeof raw === "string" && raw.trim()) {
    return raw.trim().replace(/\/+$/, "");
  }
  return "/api";
}

const API_BASE = resolveApiBaseUrl();

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...options?.headers,
    },
    ...options,
  });

  if (!response.ok) {
    throw new Error(`Request failed: ${response.status}`);
  }

  return response.json() as Promise<T>;
}

function toApiLlmConfig(llmConfig: LlmConfig) {
  return {
    model: llmConfig.model.trim() || undefined,
    api_key: llmConfig.apiKey.trim() || undefined,
    base_url: llmConfig.baseUrl.trim() || undefined,
    enable_live_agent: llmConfig.enableLiveAgent,
  };
}

function form8InputsToPayload(rec: Record<string, string>): Record<string, string> | undefined {
  const cleaned: Record<string, string> = {};
  for (const [k, v] of Object.entries(rec)) {
    if (typeof v === "string" && v.trim()) cleaned[k] = v.trim();
  }
  return Object.keys(cleaned).length ? cleaned : undefined;
}

function buildChatJson(
  message: string,
  sessionId: string | undefined,
  llmConfig: LlmConfig,
  outputFormat: OutputFormat,
  form8Inputs?: Record<string, string>,
  workflowProfileKey?: WorkflowKind,
) {
  const body: Record<string, unknown> = {
    message,
    session_id: sessionId ?? null,
    user_role: "finance_user",
    llm_config: toApiLlmConfig(llmConfig),
    output_format: outputFormat,
  };
  const f8 = form8Inputs ? form8InputsToPayload(form8Inputs) : undefined;
  if (f8) body.form8_inputs = f8;
  if (workflowProfileKey) body.workflow_profile_key = workflowProfileKey;
  return body;
}

export type StreamChatParams = {
  message: string;
  sessionId?: string;
  llmConfig: LlmConfig;
  outputFormat?: OutputFormat;
  form8Inputs?: Record<string, string>;
  workflowProfileKey?: WorkflowKind;
  signal?: AbortSignal;
};

export type StreamFlowParams = {
  flowId: string;
  llmConfig: LlmConfig;
  outputFormat?: OutputFormat;
  form8Inputs?: Record<string, string>;
  signal?: AbortSignal;
};

async function* iterateAgentSse(response: Response): AsyncGenerator<AgentStreamEvent> {
  const reader = response.body?.getReader();
  if (!reader) {
    throw new Error("Streaming response had no body");
  }

  const decoder = new TextDecoder();
  let buffer = "";

  const parseBlocks = (): AgentStreamEvent[] => {
    const out: AgentStreamEvent[] = [];
    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() ?? "";
    for (const raw of chunks) {
      const line = raw
        .split("\n")
        .find((item) => item.startsWith("data:"))
        ?.trim();
      if (!line?.startsWith("data:")) continue;
      const jsonText = line.slice(5).trimStart();
      if (!jsonText) continue;
      try {
        out.push(JSON.parse(jsonText) as AgentStreamEvent);
      } catch {
        /* malformed chunk */
      }
    }
    return out;
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    for (const ev of parseBlocks()) {
      yield ev;
    }
  }
  buffer += decoder.decode();
  for (const ev of parseBlocks()) {
    yield ev;
  }
}

export function sendMessage(
  message: string,
  sessionId: string | undefined,
  llmConfig: LlmConfig,
  outputFormat: OutputFormat = "markdown",
  form8Inputs?: Record<string, string>,
  workflowProfileKey?: WorkflowKind,
): Promise<ChatResponse> {
  return request<ChatResponse>("/chat", {
    method: "POST",
    body: JSON.stringify(
      buildChatJson(message, sessionId, llmConfig, outputFormat, form8Inputs, workflowProfileKey),
    ),
  });
}

/**
 * Consume POST …/chat/stream (SSE). Yields parsed JSON objects; ignores non-JSON or heartbeat lines.
 */
export async function* streamChatEvents(params: StreamChatParams): AsyncGenerator<AgentStreamEvent> {
  const {
    message,
    sessionId,
    llmConfig,
    outputFormat = "markdown",
    form8Inputs,
    workflowProfileKey,
    signal,
  } = params;

  const response = await fetch(`${API_BASE}/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify(buildChatJson(message, sessionId, llmConfig, outputFormat, form8Inputs, workflowProfileKey)),
    signal,
  });

  if (!response.ok) {
    throw new Error(`Stream failed: ${response.status}`);
  }

  yield* iterateAgentSse(response);
}

/** POST /flows/:id/stream with same SSE contract as chat. */
export async function* streamFlowEvents(params: StreamFlowParams): AsyncGenerator<AgentStreamEvent> {
  const {
    flowId,
    llmConfig,
    outputFormat = "markdown",
    form8Inputs,
    signal,
  } = params;

  const body: Record<string, unknown> = {
    llm_config: toApiLlmConfig(llmConfig),
    output_format: outputFormat,
  };
  const f8 = form8Inputs ? form8InputsToPayload(form8Inputs) : undefined;
  if (f8) body.form8_inputs = f8;

  const response = await fetch(`${API_BASE}/flows/${flowId}/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.ok) {
    throw new Error(`Flow stream failed: ${response.status}`);
  }

  yield* iterateAgentSse(response);
}

export function getWorkspaceProfiles(): Promise<WorkspaceProfilesBundle> {
  return request<WorkspaceProfilesBundle>("/settings/workspace/profiles");
}

export function putWorkspaceProfiles(body: WorkspaceProfilesBundle): Promise<WorkspaceProfilesBundle> {
  return request<WorkspaceProfilesBundle>("/settings/workspace/profiles", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export function listFlows(): Promise<FlowDefinition[]> {
  return request<FlowDefinition[]>("/flows");
}

export function saveFlow(name: string, promptTemplate: string, stepIds: string[]): Promise<FlowDefinition> {
  return request<FlowDefinition>("/flows", {
    method: "POST",
    body: JSON.stringify({
      name,
      description: "Reusable finance workflow saved from the DeepAgent frontend.",
      prompt_template: promptTemplate,
      tags: ["finance", "monthly", ...stepIds.slice(0, 2)],
    }),
  });
}

export function runFlow(
  flowId: string,
  llmConfig: LlmConfig,
  outputFormat: OutputFormat = "markdown",
  form8Inputs?: Record<string, string>,
): Promise<ChatResponse> {
  const body: Record<string, unknown> = {
    llm_config: toApiLlmConfig(llmConfig),
    output_format: outputFormat,
  };
  const f8 = form8Inputs ? form8InputsToPayload(form8Inputs) : undefined;
  if (f8) body.form8_inputs = f8;

  return request<ChatResponse>(`/flows/${flowId}/run`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function profileExcel(file: File): Promise<ExcelProfile> {
  const formData = new FormData();
  formData.append("file", file);

  const response = await fetch(`${API_BASE}/excel/profile`, {
    method: "POST",
    body: formData,
  });

  if (!response.ok) {
    throw new Error(`Excel profiling failed: ${response.status}`);
  }

  return response.json() as Promise<ExcelProfile>;
}
