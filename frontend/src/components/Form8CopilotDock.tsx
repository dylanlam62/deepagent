import { DynamicHitlForm } from "./DynamicHitlForm";
import { useFinanceChat } from "../context/FinanceChatContext";

/**
 * When CopilotKit is enabled, shows the same auto-generated checklist inside the sidebar so users
 * can submit structured values without switching to the main panel only.
 */
export function Form8CopilotDock() {
  const {
    response,
    form8Draft,
    setForm8Draft,
    submitStructuredContinuation,
    loading,
  } = useFinanceChat();

  if (!response?.pending_hitl || !response.hitl_fields?.length) {
    return null;
  }

  return (
    <div className="form8CopilotDock">
      <p className="form8CopilotDockHint">
        Structured checklist (synced with the main chat). Submit sends values to DeepAgent and continues the run.
      </p>
      <DynamicHitlForm
        title="Checklist"
        intro={response.hitl_prompt}
        fields={response.hitl_fields}
        values={form8Draft}
        onValuesChange={setForm8Draft}
        disabled={loading}
        variant="compact"
        suggestionsDisclaimer={response.hitl_suggestions_disclaimer}
        onContinue={() => void submitStructuredContinuation()}
      />
    </div>
  );
}
