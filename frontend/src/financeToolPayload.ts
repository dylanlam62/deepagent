import type { AgentStep, ChatResponse, HitlInputField } from "./types";

/** Structured result from Python CopilotKit action `finance_deep_agent_turn` (same fields as ChatResponse). */
export type FinanceDeepAgentToolPayload = {
  answer: string;
  session_id: string;
  pending_hitl: boolean;
  hitl_prompt?: string | null;
  hitl_fields?: HitlInputField[];
  hitl_suggestions_disclaimer?: string | null;
  steps?: AgentStep[];
  needs_human_review?: boolean;
  suggested_actions?: string[];
};

export function toolPayloadToChatResponse(p: FinanceDeepAgentToolPayload): ChatResponse {
  return {
    session_id: p.session_id,
    answer: p.answer,
    steps: p.steps ?? [],
    sources: [],
    suggested_actions: p.suggested_actions ?? [],
    needs_human_review: p.needs_human_review ?? true,
    pending_hitl: p.pending_hitl,
    hitl_prompt: p.hitl_prompt,
    hitl_fields: p.hitl_fields ?? [],
    hitl_suggestions_disclaimer: p.hitl_suggestions_disclaimer ?? null,
  };
}

function unwrapMessageContent(content: unknown): string {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    return content
      .map((part: { text?: string; type?: string }) => {
        if (typeof part === "string") return part;
        if (part && typeof part === "object" && "text" in part) return String((part as { text?: string }).text ?? "");
        return "";
      })
      .join("");
  }
  return "";
}

function tryParsePayload(text: string): FinanceDeepAgentToolPayload | null {
  const trimmed = text.trim();
  if (!trimmed) return null;
  try {
    let parsed: unknown = JSON.parse(trimmed);
    if (parsed && typeof parsed === "object" && "result" in (parsed as object)) {
      parsed = (parsed as { result: unknown }).result;
    }
    if (!parsed || typeof parsed !== "object") return null;
    const o = parsed as Record<string, unknown>;
    if (typeof o.answer !== "string" || typeof o.session_id !== "string" || typeof o.pending_hitl !== "boolean") {
      return null;
    }
    return parsed as FinanceDeepAgentToolPayload;
  } catch {
    return null;
  }
}

/** Scan Copilot messages (newest first) for a finance_deep_agent_turn JSON tool result. */
export function extractLatestFinancePayload(messages: unknown[]): FinanceDeepAgentToolPayload | null {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const m = messages[i] as Record<string, unknown>;
    const role = String(m.role ?? "");
    if (role === "user") continue;

    const name = m.name ?? m.toolName;
    const text = unwrapMessageContent(m.content);
    const hit = tryParsePayload(text);
    if (!hit) continue;
    if (role === "tool" && name && String(name) !== "finance_deep_agent_turn") continue;
    return hit;
  }
  return null;
}
