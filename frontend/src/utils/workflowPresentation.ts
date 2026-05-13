import type { ChatResponse, WorkflowKind } from "../types";

export type { WorkflowKind };

export interface WorkflowMeta {
  /** Short pill text */
  tag: string;
  /** Section heading in the starter deck */
  sectionTitle: string;
  /** One-line explainer for humans */
  blurb: string;
}

export const WORKFLOW_META: Record<WorkflowKind, WorkflowMeta> = {
  form8: {
    tag: "Form 8",
    sectionTitle: "Approvals & business cases",
    blurb: "Structured sponsor, funding, benefits, and cost before drafting.",
  },
  excel: {
    tag: "Excel",
    sectionTitle: "Spreadsheets & digitalisation",
    blurb: "Workbook profiling, controls, and chart ideas.",
  },
  erp: {
    tag: "ERP / AP",
    sectionTitle: "Systems & operations",
    blurb: "Lookups, invoices, vendor-facing drafts.",
  },
  reporting: {
    tag: "FP&A",
    sectionTitle: "Reporting & commentary",
    blurb: "Variance narrative and management-pack language.",
  },
  general: {
    tag: "General",
    sectionTitle: "Other finance questions",
    blurb: "Policy routing and open-ended copilot use.",
  },
};

/** Prefer backend signals, then message text. */
export function inferWorkflowKind(text: string, response?: ChatResponse | undefined): WorkflowKind {
  if (response?.pending_hitl && response.hitl_fields && response.hitl_fields.length > 0) {
    return "form8";
  }
  const blob = [
    ...(response?.steps ?? []).map((s) => `${s.title} ${s.detail} ${s.tool ?? ""}`),
    response?.answer ?? "",
    text,
  ]
    .join(" ")
    .toLowerCase();

  if (/\bform\s*8\b|business\s*case|hitl_form8/.test(blob)) return "form8";
  if (/excel|spreadsheet|workbook|\.xlsx|digitalis/.test(blob)) return "excel";
  if (/\berp\b|invoice|payment|procurement|vendor|\bap\b/.test(blob)) return "erp";
  if (/variance|commentary|budget line|management commentary/.test(blob)) return "reporting";

  const t = text.toLowerCase();
  if (/\bform\s*8\b|business\s*case/.test(t)) return "form8";
  if (/excel|spreadsheet|workbook|xlsx/.test(t)) return "excel";
  if (/\berp\b|invoice|payment|vendor/.test(t)) return "erp";
  if (/variance|commentary/.test(t)) return "reporting";
  return "general";
}

export const WORKFLOW_SECTION_ORDER: WorkflowKind[] = ["form8", "excel", "erp", "reporting", "general"];
