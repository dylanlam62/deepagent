import type { AgentStreamEvent } from "../streamEventTypes";

export type StreamLineKind = "neutral" | "active" | "success" | "warn";

export interface FriendlyStreamLine {
  phase: string;
  summary: string;
  kind: StreamLineKind;
}

/**
 * Turn raw SSE envelopes into short, human-readable timeline rows (no internal type codes).
 */
export function friendlyStreamLine(ev: AgentStreamEvent): FriendlyStreamLine {
  const t = ev.envelope.type;
  const p = ev.payload;

  switch (t) {
    case "run_start":
      return {
        phase: "Start",
        summary: p?.title ?? p?.detail ?? "Starting a new reasoning pass for your request…",
        kind: "active",
      };
    case "run_end":
      return {
        phase: "Wrap-up",
        summary: p?.title ?? p?.detail ?? "Finishing this turn.",
        kind: "success",
      };
    case "intent":
      return {
        phase: "Understanding",
        summary: p?.title ?? p?.detail ?? "Figuring out what you need in finance terms…",
        kind: "neutral",
      };
    case "planner":
      return {
        phase: "Planning",
        summary: p?.title ?? p?.detail ?? "Breaking the problem into smaller steps…",
        kind: "neutral",
      };
    case "tool_call":
      return {
        phase: "Action",
        summary: p?.title ?? (p?.tool_name ? `Running “${p.tool_name}”` : "Calling a specialist tool…"),
        kind: "active",
      };
    case "tool_result":
      return {
        phase: "Result",
        summary: p?.tool_result_summary ?? p?.title ?? p?.detail ?? "Gathered tool output.",
        kind: "neutral",
      };
    case "assistant_delta":
      return {
        phase: "Drafting",
        summary: p?.detail ?? "Shaping the answer…",
        kind: "neutral",
      };
    case "assistant_final":
      return {
        phase: "Answer ready",
        summary: p?.title ?? p?.detail ?? "Consolidating the reply.",
        kind: "success",
      };
    case "hitl_request":
      return {
        phase: "Input needed",
        summary: p?.hitl_prompt ?? p?.title ?? "Building a short form for the missing details…",
        kind: "active",
      };
    case "hitl_resolve":
      return {
        phase: "Continuing",
        summary: p?.title ?? p?.detail ?? "Proceeding after your input.",
        kind: "success",
      };
    case "chat_complete":
      return {
        phase: "Done",
        summary: p?.title ?? "This turn is complete—see the latest draft on the left.",
        kind: "success",
      };
    case "error":
      return {
        phase: "Issue",
        summary: p?.error_message ?? p?.detail ?? "Something went wrong in this step.",
        kind: "warn",
      };
    default:
      return {
        phase: "Progress",
        summary: p?.title ?? p?.detail ?? "Working…",
        kind: "neutral",
      };
  }
}
