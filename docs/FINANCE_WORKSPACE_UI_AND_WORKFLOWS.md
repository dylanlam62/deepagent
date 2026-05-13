# Finance DeepAgent — Workspace UI & workflows

This document describes the **end‑user workspace**: AutoGPT-style mission phases, workflow tags, execution trace, Form 8 human checkpoint, and where everything lives in the codebase. You can copy this file wholesale into internal docs, Confluence, or a handbook section.

---

## 1. Product goals

| Goal | How the UI supports it |
|------|-------------------------|
| Users see **what phase** the agent is in | Mission strip: Route → Agent loop → Human checkpoint → Draft |
| **Use cases** stay visually distinct | Coloured **workflow pills** (Form 8, Excel, ERP / AP, FP&A, General) |
| **Transparency** like AutoGPT / LangGraph | Right-hand **execution trace** with numbered SSE steps |
| **Governed Form 8** doesn’t draft on guesses | **Human checkpoint** checklist blocks until required fields are substantive |
| Starters are **scannable** | Grouped **starter workflow cards** by workflow family |

---

## 2. Workflow taxonomy (`WorkflowKind`)

Workflows are a **UX routing label**, inferred on the client so headers, rails, and draft accents stay consistent.

| Kind | Pill tag | Typical triggers (examples) |
|------|-----------|-----------------------------|
| `form8` | Form 8 | `pending_hitl` + checklist, “form 8”, “business case”, `hitl_form8` in steps |
| `excel` | Excel | “excel”, “spreadsheet”, “workbook”, digitalisation |
| `erp` | ERP / AP | “erp”, invoice, payment, vendor |
| `reporting` | FP&A | variance, commentary, budget line |
| `general` | General | fallback |

**Implementation**

- Types + copy + inference: `frontend/src/utils/workflowPresentation.ts`
- Function: `inferWorkflowKind(latestText, response?)` — prefers backend signals (HITL, step tool names, answer blob), then user text.

---

## 3. AutoGPT-style mission strip

**Component:** `frontend/src/components/MissionPipelineBar.tsx`

**What it shows**

1. **Workflow pill** + one-line **active workflow** blurb (`WORKFLOW_META`).
2. **Four gates** (horizontal):  
   **Route request** → **Agent loop & tools** → **Human checkpoint** → **Draft & review**  
   States: `todo` | `active` | `done` (dots animate on active when motion is allowed).
3. **Objective** — truncated last user message (or composer text); empty state explains picking a starter.

**Where it renders**

- `frontend/src/App.tsx` — section labelled “Mission”, above **Starter workflows**.

**Styles**

- `frontend/src/styles.css` — block comment `Workflow tags & AutoGPT-style mission strip` (`.missionPipelineWrap`, `.workflowPill`, `.missionPipelineStep--*`, etc.).

---

## 4. Starter workflows (grouped by use case)

**Data:** `frontend/src/hooks/useFinanceChatState.ts`

- `StarterPromptItem`: `{ workflow, title, prompt }`
- `starterPromptCatalog` — curated starters per workflow.
- `starterPrompts` — `prompt` strings only (e.g. default composer seed).

**UI:** `App.tsx` — **Starter workflows** section:

- Groups rendered in `WORKFLOW_SECTION_ORDER` from `workflowPresentation.ts`.
- Each group: pill + section title + grid of **cards** (short title + full prompt on card).

---

## 5. Execution trace rail (right column)

**Component:** `frontend/src/components/AgentWorkspaceRail.tsx`

**Behaviour**

- Header: workflow pill + **“AutoGPT-style trace”** kicker + short explanation.
- **Live trace:** ordered list of stream events (`streamTimeline`), each row numbered (`envelope.seq + 1`), spine line behind bullets for a timeline feel.
- **Human checkpoint:** when `response.pending_hitl` and `hitl_fields` exist — embedded `DynamicHitlForm`, title **Structured inputs**, submit continues the session with merged `form8_inputs`.

**Labels for SSE rows**

- `frontend/src/utils/streamEventLabels.ts` — maps envelope types to human-readable phase + summary.

---

## 6. Form 8 human checkpoint (backend alignment)

**Required fields** (must be present **and** substantive — placeholders like “TBD” fail):

- `project_name`, `sponsor_dept`, `cost_center`, `expected_benefits`, `cost_estimate`

**Backend highlights**

- Gate applies in **mock and live** paths: incomplete Form 8 → `pending_hitl` + `hitl_fields`, **no LLM** until ready.
- Rich **hints + placeholders** per field: `FinanceDeepAgent._form8_hitl_spec()` in `backend/app/agent.py`.
- Schema: `HitlInputField` includes optional `placeholder`; detailed guidance in `hint`.

**Frontend form**

- `frontend/src/components/DynamicHitlForm.tsx` — uses `hint` above control, `placeholder` in input; textareas for long fields (`benefits`, `risks`, `timeline`, `cost_estimate`, etc.).

---

## 7. Main layout regions (`App.tsx`)

| Region | Role |
|--------|------|
| **Header** | Brand, workflow pill (when thread/reply exists), phase badge (Ready / Working / Needs input / Draft ready), idle/busy, New chat |
| **Primary column** | Mission strip, starter deck, conversation bubbles, checkpoint hint, draft output, composer |
| **Split right (inside chat)** | Execution trace + checklist |
| **Sidebar “Plan”** | Plan steps (`agentPlanSnapshot`), sources — tab `aria-label` describes purpose |

**Phase hints** — `phaseFromState()` in `App.tsx` references execution trace and Plan tab.

---

## 8. Styling conventions

- **Workflow pills:** `.workflowPill--{form8|excel|erp|reporting|general}` — gradient backgrounds per lane.
- **Draft accent:** `.chatDraftCard--{workflow}` — top border colour matches workflow.
- **Checkpoint banner:** `.chatHitlPointerAutoGpt` — distinct from generic hint box.
- **Reduced motion:** `@media (prefers-reduced-motion: reduce)` disables mission pulse and reveal animations.

---

## 9. File reference (quick map)

| Concern | Path |
|---------|------|
| Shell layout, mission, starters, Plan tab | `frontend/src/App.tsx` |
| Mission phases UI | `frontend/src/components/MissionPipelineBar.tsx` |
| Trace + HITL rail | `frontend/src/components/AgentWorkspaceRail.tsx` |
| Dynamic checklist | `frontend/src/components/DynamicHitlForm.tsx` |
| Workflow inference & copy | `frontend/src/utils/workflowPresentation.ts` |
| SSE friendly labels | `frontend/src/utils/streamEventLabels.ts` |
| Chat state, starters, streaming | `frontend/src/hooks/useFinanceChatState.ts` |
| Shared styles | `frontend/src/styles.css` |
| Form 8 gate, parsing, HITL spec | `backend/app/agent.py` |
| `HitlInputField`, payloads | `backend/app/schemas.py` |

---

## 10. Reusing this in another “section”

1. **Copy** this file’s markdown into your wiki or internal handbook.
2. **Trim** §9 if your repo paths differ; keep §1–§8 as the behavioural contract.
3. **Align engineering** by linking to the same filenames if you port the UI to another shell.

---

## 11. Related doc in repo

- `frontend/docs/UI_SECTION_PATTERN.md` — notes on hooks / panels pattern (if you extend with new rails).

---

*Generated for the DeepAgent finance workspace; adjust dates and ownership in your destination doc as needed.*
