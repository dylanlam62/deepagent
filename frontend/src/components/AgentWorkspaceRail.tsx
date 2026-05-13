import { ClipboardList, Loader2, Sparkles } from "lucide-react";
import { useEffect, useRef } from "react";

import type { AgentStreamEvent } from "../streamEventTypes";
import type { ChatResponse } from "../types";
import type { WorkflowKind } from "../utils/workflowPresentation";
import { WORKFLOW_META } from "../utils/workflowPresentation";
import { friendlyStreamLine } from "../utils/streamEventLabels";

import { DynamicHitlForm } from "./DynamicHitlForm";

type Props = {
  workflow: WorkflowKind;
  streamTimeline: AgentStreamEvent[];
  response: ChatResponse | undefined;
  loading: boolean;
  form8Draft: Record<string, string>;
  setForm8Draft: (next: Record<string, string>) => void;
  submitStructuredContinuation: () => void | Promise<void>;
  /** Omit title header when nested under workspace tabs. */
  embedded?: boolean;
  /** When true, checklist is shown in the chat slide-in drawer instead (avoid duplicate UI). */
  suppressHitlForm?: boolean;
};

export function AgentWorkspaceRail({
  workflow,
  streamTimeline,
  response,
  loading,
  form8Draft,
  setForm8Draft,
  submitStructuredContinuation,
  embedded = false,
  suppressHitlForm = false,
}: Props) {
  const bottomRef = useRef<HTMLDivElement>(null);
  const pendingHitl = Boolean(response?.pending_hitl && response.hitl_fields?.length);
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [streamTimeline.length, loading, pendingHitl]);

  const showThinkingBlock = streamTimeline.length > 0 || loading;
  const wf = WORKFLOW_META[workflow];
  const Shell = embedded ? "div" : "aside";

  return (
    <Shell
      className={`agentWorkspaceRail${embedded ? " agentWorkspaceRail--embedded" : ""}`}
      {...(!embedded ? { "aria-label": "Execution trace and generated checklist" as const } : {})}
    >
      {!embedded ? (
        <div className="agentWorkspaceRailHeader">
          <div className="agentWorkspaceRailTitleRow">
            <Sparkles className="agentWorkspaceRailIcon" size={20} strokeWidth={1.75} aria-hidden />
            <div className="agentWorkspaceRailHeaderText">
              <div className="agentWorkspaceRailBadgeRow">
                <span className="agentWorkspaceRailKicker">AutoGPT-style trace · {wf.tag}</span>
              </div>
              <h3 className="agentWorkspaceRailTitle">Execution trace</h3>
              <p className="agentWorkspaceRailBlurb">
                Each row is a visible step the agent takes—same idea as AutoGPT / LangGraph “thought + tool” loops. When a
                checkpoint opens, the structured form appears below.
              </p>
            </div>
          </div>
        </div>
      ) : null}

      <div className="agentWorkspaceRailScroll">
        {!showThinkingBlock && !pendingHitl ? (
          <div className="agentWorkspaceIdle">
            <p className="agentWorkspaceIdleTitle">Waiting for a task</p>
            <p className="agentWorkspaceIdleText">
              Send a message from the left. Streaming turns append rows here; Form&nbsp;8 threads surface a human gate
              when facts are missing.
            </p>
          </div>
        ) : null}

        {showThinkingBlock ? (
          <section className="agentWorkspaceSection agentTraceSection" aria-live="polite">
            <h4 className="agentWorkspaceSectionLabel">Live trace</h4>
            <ol className="agentThinkingList agentThinkingListTrace">
              {loading && streamTimeline.length === 0 ? (
                <li className="agentThinkingItem agentThinkingItemTrace" data-kind="active">
                  <span className="agentThinkingTraceIx">…</span>
                  <div className="agentThinkingTraceBody">
                    <span className="agentThinkingPhase">Boot</span>
                    <span className="agentThinkingSummary">
                      Connecting to DeepAgent and loading finance context for your thread…
                    </span>
                  </div>
                </li>
              ) : null}
              {streamTimeline.map((ev) => {
                const line = friendlyStreamLine(ev);
                return (
                  <li
                    key={`${ev.envelope.run_id}-${ev.envelope.seq}`}
                    className="agentThinkingItem agentThinkingItemTrace"
                    data-kind={line.kind}
                  >
                    <span className="agentThinkingTraceIx" aria-hidden>
                      {ev.envelope.seq + 1}
                    </span>
                    <div className="agentThinkingTraceBody">
                      <span className="agentThinkingPhase">{line.phase}</span>
                      <span className="agentThinkingSummary">{line.summary}</span>
                    </div>
                  </li>
                );
              })}
            </ol>
            {loading && streamTimeline.length > 0 ? (
              <p className="agentThinkingPulse">
                <Loader2 size={14} className="chatStatusSpin" aria-hidden />
                Agent loop still running…
              </p>
            ) : null}
          </section>
        ) : null}

        {pendingHitl && response && !suppressHitlForm ? (
          <section className="agentWorkspaceSection agentGeneratedFormSection">
            <h4 className="agentWorkspaceSectionLabel">
              <ClipboardList size={16} strokeWidth={2} aria-hidden />
              Human checkpoint · checklist
            </h4>
            <p className="agentGeneratedFormHint">
              This gate blocks low-quality drafts—fill facts once; they attach to your session for the next agent loop.
            </p>
            <div className="agentGeneratedFormCard">
              <DynamicHitlForm
                key={(response.hitl_fields ?? []).map((f) => f.field_id).join("|")}
                title="Structured inputs"
                intro={response.hitl_prompt}
                fields={response.hitl_fields ?? []}
                values={form8Draft}
                onValuesChange={setForm8Draft}
                disabled={loading}
                variant="panel"
                animateReveal
                suggestionsDisclaimer={response.hitl_suggestions_disclaimer}
                onContinue={() => void submitStructuredContinuation()}
              />
              <p className="form8Footnote hitlFootnoteShort agentGeneratedFormNote">
                <strong>Submit answers &amp; continue</strong> merges these fields into the conversation context.
              </p>
            </div>
          </section>
        ) : null}

        {pendingHitl && suppressHitlForm ? (
          <section className="agentWorkspaceSection hitlRailRedirect" aria-live="polite">
            <h4 className="agentWorkspaceSectionLabel">
              <ClipboardList size={16} strokeWidth={2} aria-hidden />
              Human checkpoint
            </h4>
            <p className="hitlRailRedirectText">
              The structured form is open in the{" "}
              <strong>slide-in panel</strong> on the right side of this chat. Fill it there to continue the agent loop.
            </p>
          </section>
        ) : null}

        <div ref={bottomRef} className="chatScrollAnchor" aria-hidden />
      </div>
    </Shell>
  );
}
