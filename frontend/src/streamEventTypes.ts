/**
 * Mirrors backend/app/stream_events.py — UTF-8 JSON per SSE `data:` line (or WS frame).
 */

import type { ChatResponse } from "./types";

export type StreamEventType =
  | "run_start"
  | "run_end"
  | "intent"
  | "planner"
  | "tool_call"
  | "tool_result"
  | "assistant_delta"
  | "assistant_final"
  | "chat_complete"
  | "hitl_request"
  | "hitl_resolve"
  | "error";

export interface AgentStreamEnvelope {
  v: 1;
  type: StreamEventType;
  run_id: string;
  ts_ms: number;
  seq: number;
}

export interface AgentStreamPayload {
  title?: string | null;
  detail?: string | null;
  tool_name?: string | null;
  tool_args_summary?: Record<string, unknown> | null;
  tool_result_summary?: string | null;
  citations?: Array<{ title: string; system: string; reference: string }> | null;
  hitl_prompt?: string | null;
  hitl_fields?: Array<{
    field_id: string;
    label: string;
    hint?: string | null;
    placeholder?: string | null;
    required?: boolean;
    suggested_value?: string | null;
    suggestion_sources?: Array<{ title: string; system: string; reference: string }>;
  }> | null;
  error_code?: string | null;
  error_message?: string | null;
  /** Present when envelope.type === "chat_complete" */
  chat_response?: ChatResponse | null;
}

export interface AgentStreamEvent {
  envelope: AgentStreamEnvelope;
  payload?: AgentStreamPayload | null;
}
