import type { WorkflowKind, WorkspacePipelineStage, WorkspaceSettings } from "./types";
import { WORKFLOW_SECTION_ORDER } from "./utils/workflowPresentation";

/** Tool ids accepted by ``FinanceDeepAgent`` (match ``backend/app/agent.py`` registry). */
export const FINANCE_TOOL_CATALOG: { id: string; label: string; description: string }[] = [
  { id: "search_finance_policy", label: "Policy search", description: "Finance policies, approval matrix, SOPs" },
  { id: "search_market_signals", label: "Market signals", description: "Illustrative external benchmarks" },
  { id: "lookup_erp_record", label: "ERP lookup", description: "Read-only finance / AP / ERP records" },
  { id: "draft_form8_business_case", label: "Form 8 draft tool", description: "Structured business-case scaffold" },
  { id: "analyze_excel_workbook", label: "Excel analysis", description: "Workbook profiling & digitalisation" },
  { id: "create_visualization_spec", label: "Visualization spec", description: "Chart / dashboard specification" },
];

export const DEFAULT_PIPELINE_STAGES: WorkspacePipelineStage[] = [
  { id: "route", label: "Route request", role: "route" },
  { id: "loop", label: "Agent loop & tools", role: "agent_loop" },
  { id: "gate", label: "Human checkpoint", role: "human_gate" },
  { id: "out", label: "Draft & review", role: "draft" },
];

export function defaultWorkspaceSettings(): WorkspaceSettings {
  return {
    pipeline_stages: DEFAULT_PIPELINE_STAGES.map((s) => ({ ...s })),
    enabled_tool_ids: [],
    skill_instructions: "",
    human_checkpoint: { summary: "", reviewer_focus: "" },
    custom_hitl_fields: [],
  };
}

/** Mirrors ``default_workspace_profiles_bundle`` in backend ``app/schemas.py`` — tabs differ before Redis responds. */
const DEFAULT_LANE_SKILL_INSTRUCTIONS: Record<WorkflowKind, string> = {
  form8:
    "Lane: Form 8 / business cases. Prioritize sponsor, funding source, quantified benefits, and cost signals " +
    "before drafting; call draft_form8_business_case once checklist facts are substantive.",
  excel:
    "Lane: Excel digitalisation. Prefer analyze_excel_workbook and create_visualization_spec; surface " +
    "data-quality risks before recommending visuals.",
  erp:
    "Lane: ERP / AP / procurement lookups. Use lookup_erp_record with identifiers supplied by the user; " +
    "never fabricate balances or posting status.",
  reporting:
    "Lane: FP&A commentary. Tie narratives to variance drivers and steer toward measurable impacts and " +
    "period context.",
  general:
    "General finance copilot: use policy search for factual routing and keep governed-tool discipline.",
};

export function emptyWorkspaceProfiles(): Record<WorkflowKind, WorkspaceSettings> {
  const rec = {} as Record<WorkflowKind, WorkspaceSettings>;
  for (const k of WORKFLOW_SECTION_ORDER) {
    rec[k] = {
      ...defaultWorkspaceSettings(),
      skill_instructions: DEFAULT_LANE_SKILL_INSTRUCTIONS[k],
    };
  }
  return rec;
}
