import { ClipboardList } from "lucide-react";
import { useEffect, useState } from "react";

import type { ChatResponse } from "../types";

import { DynamicHitlForm } from "./DynamicHitlForm";

type Props = {
  response: ChatResponse;
  form8Draft: Record<string, string>;
  setForm8Draft: (next: Record<string, string>) => void;
  submitStructuredContinuation: () => void | Promise<void>;
  loading: boolean;
};

/**
 * Slide-in checklist over the chat card (from the right) when the agent opens a human checkpoint.
 */
export function HitlFormDrawer({
  response,
  form8Draft,
  setForm8Draft,
  submitStructuredContinuation,
  loading,
}: Props) {
  const fields = response.hitl_fields ?? [];
  const [motionOn, setMotionOn] = useState(false);
  const checklistKey = fields.map((f) => f.field_id).join("|");

  useEffect(() => {
    setMotionOn(false);
    const id = requestAnimationFrame(() => setMotionOn(true));
    return () => cancelAnimationFrame(id);
  }, [checklistKey]);

  return (
    <div
      className="hitlDrawerRoot"
      role="dialog"
      aria-modal="true"
      aria-labelledby="hitl-drawer-title"
      aria-describedby="hitl-drawer-desc"
    >
      <div
        className={`hitlDrawerBackdrop${motionOn ? " hitlDrawerBackdrop--shown" : ""}`}
        aria-hidden
      />
      <div className={`hitlDrawerSheet${motionOn ? " hitlDrawerSheet--shown" : ""}`}>
        <header className="hitlDrawerHeader">
          <div className="hitlDrawerHeaderGlow" aria-hidden />
          <div className="hitlDrawerHeaderRow">
            <span className="hitlDrawerIconWrap" aria-hidden>
              <ClipboardList size={22} strokeWidth={1.85} />
            </span>
            <div className="hitlDrawerHeaderText">
              <p className="hitlDrawerEyebrow">Agent checkpoint</p>
              <h2 id="hitl-drawer-title" className="hitlDrawerTitle">
                Information needed
              </h2>
            </div>
          </div>
          <p id="hitl-drawer-desc" className="hitlDrawerLead">
            {response.hitl_prompt?.trim()
              ? response.hitl_prompt
              : "Complete the fields below so the agent can continue with accurate context."}
          </p>
        </header>
        <div className="hitlDrawerBody">
          <DynamicHitlForm
            key={checklistKey}
            title="Structured inputs"
            intro={null}
            fields={fields}
            values={form8Draft}
            onValuesChange={setForm8Draft}
            disabled={loading}
            variant="drawer"
            animateReveal
            suggestionsDisclaimer={response.hitl_suggestions_disclaimer}
            onContinue={() => void submitStructuredContinuation()}
          />
          <p className="hitlDrawerFootnote form8Footnote hitlFootnoteShort">
            <strong>Submit answers &amp; continue</strong> sends these values back into the thread.
          </p>
        </div>
      </div>
    </div>
  );
}
