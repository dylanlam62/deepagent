import json
import os
import re
import time
from collections.abc import Callable, Iterator
from uuid import uuid4

from app.config import Settings
from app.schemas import (
    AgentStep,
    ChatRequest,
    ChatResponse,
    Form8InputPayload,
    HitlInputField,
    LlmConfig,
    OutputArtifact,
    SourceRef,
)
from app.artifacts import base64_payload, build_form8_docx_bytes, build_form8_html_document
from app.form8_llm import (
    compose_form8_hitl_coaching,
    compose_form8_narrative_markdown,
    extract_research_digest_from_draft_tool_json,
)
from app.form8_research import FORM8_HITL_SUGGESTIONS_DISCLAIMER, enrich_form8_hitl_fields
from app.stream_events import AgentStreamEnvelope, AgentStreamEvent, AgentStreamPayload
from app.tools import (
    analyze_excel_workbook,
    create_visualization_spec,
    draft_form8_business_case,
    lookup_erp_record,
    search_finance_policy,
    search_market_signals,
)


_FORM8_REQUIRED_INPUT_IDS: tuple[str, ...] = (
    "project_name",
    "sponsor_dept",
    "cost_center",
    "expected_benefits",
    "cost_estimate",
)

_FORM8_REQUIRED_MIN_LEN: dict[str, int] = {
    "project_name": 3,
    "sponsor_dept": 4,
    "cost_center": 2,
    "expected_benefits": 12,
    "cost_estimate": 3,
}

_FORM8_PLACEHOLDER_PHRASES: frozenset[str] = frozenset(
    {
        "tbd",
        "to be determined",
        "to be decided",
        "to be confirmed",
        "tbc",
        "n/a",
        "na",
        "none",
        "nil",
        "unknown",
        "pending",
        "?",
        "??",
        "???",
        "--",
        "-",
        ".",
        "todo",
        "fixme",
        "placeholder",
        "unsure",
        "unclear",
        "not sure",
        "dont know",
        "don't know",
        "ditto",
        "same",
        "see above",
        "as above",
        "n/a.",
        "tbd.",
    }
)

_FORM8_PLACEHOLDER_SKELETONS: frozenset[str] = frozenset(
    {
        "na",
        "tbd",
        "tbc",
        "nil",
        "none",
        "pending",
        "unknown",
        "todo",
        "fixme",
        "unsure",
        "unclear",
        "placeholder",
        "ditto",
    }
)

_COST_SIGNAL_RE = re.compile(
    r"\d|[\$€£¥]|HKD|USD|EUR|GBP|\bCNY\b|million|billion|thousand|\bmm\b|\bk\b|\bm\b",
    re.IGNORECASE,
)

_FINANCE_TOOL_REGISTRY: dict[str, Callable[..., str]] = {
    "search_finance_policy": search_finance_policy,
    "search_market_signals": search_market_signals,
    "lookup_erp_record": lookup_erp_record,
    "draft_form8_business_case": draft_form8_business_case,
    "analyze_excel_workbook": analyze_excel_workbook,
    "create_visualization_spec": create_visualization_spec,
}
_FINANCE_TOOL_IDS: tuple[str, ...] = tuple(_FINANCE_TOOL_REGISTRY.keys())


SYSTEM_PROMPT = """
You are HKT Finance DeepAgent, a copilot for non-technical finance users.

Operate as a controlled copilot:
- Explain work in visible steps.
- Use approved finance tools before answering factual questions.
- Cite policy, ERP, Excel, or document sources when available.
- Use search_market_signals only for illustrative external benchmarks; finance owners must validate numbers.
- Draft outputs for human review; never claim to submit, approve, post, or pay.
- Ask for missing business inputs instead of inventing them; for Form 8 / business cases, insist on sponsor, funding, benefits, cost, timeline before drafting.
- Maintain multi-turn context: respond in the conversation thread, acknowledge prior user answers, and ask follow-up questions when information is incomplete.
- Treat Form 8, business cases, ERP lookups, Excel digitalisation, and visualization as governed finance workflows.

Form 8 / business-case specifics:
- When structured checklist inputs appear in the user message, treat them as authoritative facts—quote sponsor, cost centre, figures, and timelines faithfully.
- Prefer calling draft_form8_business_case with those inputs (JSON keys matching the checklist), search_finance_policy, and search_market_signals before writing prose.
- Produce a cohesive markdown memo (executive summary, financial justification, risks/controls, milestones, approvals path) weaving tool outputs with checklist facts.
- Surface residual gaps politely when optional fields are thin (e.g. capex vs opex unset), without overriding Finance gates already enforced server-side.
"""


class FinanceDeepAgent:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._agent = None

        if settings.enable_live_agent:
            try:
                self._agent = self._create_agent(
                    model=settings.deepagent_model,
                    api_key=settings.openai_api_key,
                    base_url=settings.openai_base_url,
                )
            except Exception:
                self._agent = None

    def _append_form8_structure_for_llm(self, request: ChatRequest, user_text: str) -> str:
        fi = request.form8_inputs
        if (
            fi is None
            or not self._is_form8_case(request)
            or not self._form8_inputs_ready(fi, request)
        ):
            return user_text
        lines = [
            "Structured Form 8 checklist inputs (use these facts; do not invent sponsor, "
            "cost centre, benefits, figures, or approvals):",
        ]
        for key, val in fi.model_dump(exclude_none=True).items():
            if isinstance(val, str) and val.strip():
                label = key.replace("_", " ").title()
                lines.append(f"- **{label}:** {val.strip()}")
        lines.extend(["", "User message:", user_text])
        return "\n".join(lines)

    def _langchain_messages(self, request: ChatRequest) -> list[dict[str, str]]:
        msgs: list[dict[str, str]] = []
        for turn in request.conversation_history:
            text = turn.content.strip()
            if text:
                msgs.append({"role": turn.role, "content": turn.content})
        cur = request.message.strip()
        if cur:
            msgs.append({"role": "user", "content": self._append_form8_structure_for_llm(request, cur)})
        return msgs

    def _is_form8_case(self, request: ChatRequest) -> bool:
        if self._is_form8_intent(request.message):
            return True
        return any(
            self._is_form8_intent(t.content)
            for t in request.conversation_history
            if t.role == "user"
        )

    def _gather_user_text_for_parsing(self, request: ChatRequest) -> str:
        chunks: list[str] = []
        for turn in request.conversation_history:
            if turn.role == "user" and turn.content.strip():
                chunks.append(turn.content.strip())
        if request.message.strip():
            chunks.append(request.message.strip())
        return "\n".join(chunks)

    def _parse_form8_answer_lines(self, text: str) -> dict[str, str]:
        """Best-effort extraction from free-form chat answers (bullet lists / numbered prompts)."""

        allowed = frozenset(Form8InputPayload.model_fields)
        collected: dict[str, str] = {}

        numbered = re.compile(r"^\s*\d+[\).\]]\s*")
        bullets = re.compile(r"^[\s*\-•]+\s*")

        def scrape_line(raw: str) -> str | None:
            s = bullets.sub("", raw)
            s = numbered.sub("", s).strip()
            s = re.sub(r"^\*\*([^*]+)\*\*", r"\1", s).strip()
            return s if s else None

        kv_patterns: list[tuple[str, re.Pattern[str]]] = [
            ("project_name", re.compile(r"(?i)^(project|initiative)\s*(?:name)?\s*[:\.#\)]\s*(.+)")),
            ("sponsor_dept", re.compile(r"(?i)^(requestor|sponsor).*?[:\.#\)]\s*(.+)")),
            ("cost_center", re.compile(r"(?i)^(cost\s*cent(?:er|re)|bu|business\s*unit|funding)\s*[:\.#\)]\s*(.+)")),
            ("expected_benefits", re.compile(r"(?i)^(benefits?|expected\s*bene\w+|outcomes?)\s*[:\.#\)]\s*(.+)")),
            ("cost_estimate", re.compile(r"(?i)^(cost\s*estimate|estimate|budget|investment)(\s*range)?\s*[:\.#\)]\s*(.+)")),
            ("timeline", re.compile(r"(?i)^(timeline|milestones?|target\s*(?:date)?|approval)\s*[:\.#\)]\s*(.+)")),
            ("risks_and_controls", re.compile(r"(?i)^(risk|controls?|dependencies?)\s*[:\.#\)]\s*(.+)")),
            ("capex_or_opex", re.compile(r"(?i)^(capex|opex|capex\s*vs\s*opex)\s*[:\.#\)]\s*(.+)")),
        ]

        blob_lines = []
        for line in text.replace("\r", "").split("\n"):
            sc = scrape_line(line)
            if sc:
                blob_lines.append(sc)
        blob_text = "\n".join(blob_lines)

        for line in blob_text.split("\n"):
            for field_id, pat in kv_patterns:
                if field_id in collected:
                    continue
                m = pat.match(line.strip())
                if not m:
                    continue
                value = (m.groups()[-1]).strip().strip("\"'")
                value = value.rstrip(".").strip()
                if len(value) > 1 and field_id in allowed:
                    collected[field_id] = value

        for field_id, parsed_val in self._parse_form8_label_blocks(text).items():
            if field_id in allowed and parsed_val.strip():
                prev = collected.get(field_id, "").strip()
                if field_id not in collected or not prev:
                    collected[field_id] = parsed_val.strip()

        fuzzy = [
            ("project_name", r"(?i)(?:project|initiative).*?(?:name)?\s*[:\.]+\s*(.+)"),
            ("sponsor_dept", r"(?i)(?:sponsor|requestor).*?[:\.]+\s*(.+)"),
            ("cost_center", r"(?i)(?:cost\s*(?:center|centre)|\bbu\b|funding).*[:\.]+\s*(.+)"),
            ("expected_benefits", r"(?i)benefits?.*?[:\.]+\s*(.+)"),
            ("cost_estimate", r"(?i)(?:estimated?\s*cost|cost\s*estimate|budget).*[:\.]+\s*(.+)"),
        ]
        for fid, rx in fuzzy:
            if fid in collected:
                continue
            m = re.search(rx, blob_text)
            if m and fid in allowed:
                captured = (m.group(1) or "").strip()
                if len(captured) > 1:
                    collected[fid] = captured

        return collected

    def _parse_form8_label_blocks(self, text: str) -> dict[str, str]:
        """Extract fields from templates that put headings on one line and values on following lines."""

        patterns: list[tuple[re.Pattern[str], str]] = [
            (re.compile(r"(?i)^\s*project\s*/\s*initiative\s*name\s*:\s*(.*)$"), "project_name"),
            (re.compile(r"(?i)^\s*project\s*(?:initiative\s+)?name\s*:\s*(.*)$"), "project_name"),
            (re.compile(r"(?i)^\s*initiative\s*name\s*:\s*(.*)$"), "project_name"),
            (re.compile(r"(?i)^\s*sponsor\s+department\s*/\s*budget\s+owner\s*:\s*(.*)$"), "sponsor_dept"),
            (re.compile(r"(?i)^\s*(?:requestor|sponsor)\s*[:\.#\)]\s*(.*)$"), "sponsor_dept"),
            (re.compile(r"(?i)^\s*cost\s*cent(?:er|re)\s+or\s+funding\s+source\s*:\s*(.*)$"), "cost_center"),
            (re.compile(r"(?i)^\s*cost\s*cent(?:er|re)\s*[:\.#\)]\s*(.*)$"), "cost_center"),
            (re.compile(r"(?i)^\s*(?:bu|business\s+unit|funding\s+source)\s*[:\.#\)]\s*(.*)$"), "cost_center"),
            (re.compile(r"(?i)^\s*capex\s+vs\s+opex(?:\s*\([^)]*\))?\s*:\s*(.*)$"), "capex_or_opex"),
            (re.compile(r"(?i)^\s*expected\s+benefits\s+or\s+outcomes\s*:\s*(.*)$"), "expected_benefits"),
            (
                re.compile(r"(?i)^\s*(?:benefits?|expected\s+benefits|outcomes?)\s*[:\.#\)]\s*(.*)$"),
                "expected_benefits",
            ),
            (
                re.compile(r"(?i)^\s*estimated\s+cost\s+or\s+range(?:\s*\([^)]*\))?\s*:\s*(.*)$"),
                "cost_estimate",
            ),
            (
                re.compile(
                    r"(?i)^\s*(?:cost\s*estimate|estimated\s*cost|budget|investment(?:\s+range)?)\s*"
                    r"[:\.#\)]\s*(.*)$"
                ),
                "cost_estimate",
            ),
            (re.compile(r"(?i)^\s*target\s+milestones\s*/\s*approval\s+timing\s*:\s*(.*)$"), "timeline"),
            (re.compile(r"(?i)^\s*(?:timeline|milestones?)\s*[:\.#\)]\s*(.*)$"), "timeline"),
            (
                re.compile(r"(?i)^\s*risks?,\s*controls?,\s*or\s+key\s+dependencies\s*:\s*(.*)$"),
                "risks_and_controls",
            ),
            (
                re.compile(r"(?i)^\s*(?:risk|controls?|dependencies?)\s*[:\.#\)]\s*(.*)$"),
                "risks_and_controls",
            ),
            (re.compile(r"(?i)^\s*other\s+context\s+for\s+finance\s+review\s*:\s*(.*)$"), "additional_context"),
        ]

        def line_opens_field(stripped: str) -> bool:
            return any(pat.match(stripped) for pat, _fid in patterns)

        lines = text.replace("\r", "").split("\n")
        out: dict[str, str] = {}
        i = 0
        n = len(lines)
        while i < n:
            stripped = lines[i].strip()
            if not stripped:
                i += 1
                continue
            matched_fid: str | None = None
            same_line_value = ""
            for pat, fid in patterns:
                if fid in out:
                    continue
                m = pat.match(stripped)
                if not m:
                    continue
                matched_fid = fid
                same_line_value = (m.group(1) or "").strip()
                break
            if not matched_fid:
                i += 1
                continue
            if same_line_value:
                out[matched_fid] = same_line_value
                i += 1
                continue
            i += 1
            buf: list[str] = []
            while i < n:
                st = lines[i].strip()
                if not st:
                    buf.append("")
                    i += 1
                    continue
                if line_opens_field(st):
                    break
                buf.append(st)
                i += 1
            merged = "\n".join(buf).strip()
            if merged:
                out[matched_fid] = merged
        return out

    def _effective_form8_inputs(self, request: ChatRequest) -> Form8InputPayload | None:
        blob = self._gather_user_text_for_parsing(request)
        parsed = self._parse_form8_answer_lines(blob) if blob.strip() else {}
        base: dict[str, str | None] = {}
        if request.form8_inputs:
            for k, v in request.form8_inputs.model_dump().items():
                if isinstance(v, str) and v.strip():
                    base[k] = v.strip()
                else:
                    base[k] = None
        for k, val in parsed.items():
            prev = base.get(k)
            if prev is None or (isinstance(prev, str) and not prev.strip()):
                base[k] = val

        prune = {
            kk: vv
            for kk, vv in base.items()
            if vv is not None and isinstance(vv, str) and vv.strip()
        }
        if not prune:
            return None
        try:
            return Form8InputPayload.model_validate(prune)
        except Exception:
            fallback = {}
            for k in Form8InputPayload.model_fields:
                raw = prune.get(k)
                if isinstance(raw, str) and raw.strip():
                    fallback[k] = raw.strip()
            return Form8InputPayload.model_validate(fallback) if fallback else None

    def invoke(self, request: ChatRequest) -> ChatResponse:
        session_id = request.session_id or str(uuid4())
        agent = self._resolve_live_agent(request)

        effective = self._effective_form8_inputs(request)
        enriched = (
            request.model_copy(update={"form8_inputs": effective})
            if effective is not None
            else request
        )

        if self._is_form8_case(request) and not self._form8_inputs_ready(effective, request):
            hitl = self._form8_hitl_response(session_id, request)
            return self._apply_output_format(hitl, request.output_format)

        if agent is None:
            response = self._mock_response(session_id, enriched)
            return self._apply_output_format(response, request.output_format)

        try:
            result = agent.invoke({"messages": self._langchain_messages(enriched)})
            answer = self._extract_answer(result)
        except Exception as exc:
            fallback = self._live_agent_error_response(session_id, request, exc)
            return self._apply_output_format(fallback, request.output_format)

        steps = self._default_steps(request.message)
        response = ChatResponse(
            session_id=session_id,
            answer=answer,
            steps=steps,
            sources=self._default_sources(request.message),
            suggested_actions=self._suggested_actions(request.message),
            needs_human_review=True,
        )

        return self._apply_output_format(response, request.output_format)

    @staticmethod
    def _is_form8_intent(raw: str) -> bool:
        m = raw.lower()
        return "form 8" in m or "business case" in m

    def _form8_hitl_prompt_text_for_request(self, request: ChatRequest) -> str:
        lines = [
            "Before generating a Form 8 / business-case package, I need structured inputs from Finance. "
            "Please fill the checklist in the UI, **or reply in chat** using clear labels "
            "(Project / Sponsor / Cost centre / Benefits / Cost estimate)—the same session carries context.",
        ]
        ws = request.workspace_settings
        if ws and ws.human_checkpoint.summary.strip():
            lines.extend(["", "**Checkpoint summary:**", ws.human_checkpoint.summary.strip()])
        if ws and ws.human_checkpoint.reviewer_focus.strip():
            lines.extend(["", "**What reviewers must verify:**", ws.human_checkpoint.reviewer_focus.strip()])
        return "\n".join(lines)

    @classmethod
    def _form8_hitl_spec(cls) -> list[HitlInputField]:
        return [
            HitlInputField(
                field_id="project_name",
                label="Project / initiative name",
                hint=(
                    "Choose a title approvers will recognise in packs and steering decks.\n"
                    "• Strong: ties to outcome or system (“Accounts payable OCR rollout”, "
                    "“FY27 GL sunset phase 2”).\n"
                    "• Weak: generic labels (“Project Nova”) — add scope so Finance can route budget."
                ),
                placeholder="e.g. Customer billing automation — phase 1",
                required=True,
            ),
            HitlInputField(
                field_id="sponsor_dept",
                label="Sponsor department / budget owner",
                hint=(
                    "Name the executive or department accountable for benefits realisation and spend.\n"
                    "• Include role + name when known (e.g. “VP Customer Operations — Jordan Lee”).\n"
                    "• This is who Finance will chase for sign-off and variance explanations."
                ),
                placeholder="e.g. VP Customer Operations — Pat Kim",
                required=True,
            ),
            HitlInputField(
                field_id="cost_center",
                label="Cost centre or funding source",
                hint=(
                    "The code or programme bucket that will absorb invoices (must exist in COA / FP&A).\n"
                    "• Examples: “CC-4821 Digital Transformation”, “FIN-7700 Group Systems”.\n"
                    "• If split-funded, note primary centre and % split in “Other context” below."
                ),
                placeholder="e.g. CC-4821 — Digital Transformation",
                required=True,
            ),
            HitlInputField(
                field_id="capex_or_opex",
                label="Capex vs Opex (if applicable)",
                hint=(
                    "Drives capitalization rules, approval thresholds, and how subscriptions are booked.\n"
                    "• Capex: capitalised software, hardware, build-out.\n"
                    "• Opex: SaaS seats, time-and-materials consulting, training vendors."
                ),
                placeholder="e.g. Opex — SaaS subscription + implementation",
                required=False,
            ),
            HitlInputField(
                field_id="expected_benefits",
                label="Expected benefits or outcomes",
                hint=(
                    "Quantify wherever possible—Finance models ROI from numbers, not slogans.\n"
                    "• Mix efficiency (“−25% tier‑1 tickets in 12 months”), risk (“SOX control automation”), "
                    "and dollars (“~USD 320k labour/year avoided”).\n"
                    "• Bullets are fine; aim for at least one metric + timeframe per bullet."
                ),
                placeholder="e.g. −30% invoice exceptions by Q4; 400 hrs/month freed in AP",
                required=True,
            ),
            HitlInputField(
                field_id="cost_estimate",
                label="Estimated cost or range (with currency)",
                hint=(
                    "Give Year‑1 all‑in view; split lines help Procurement and FP&A.\n"
                    "• Example: “USD 185k Y1 — USD 120k SaaS, USD 45k integration, USD 20k change mgmt”.\n"
                    "• Use a range if uncertain (“USD 150k–200k”). Avoid “TBD”—ranges are acceptable."
                ),
                placeholder="e.g. USD 150k–185k Y1 (software + SI + training)",
                required=True,
            ),
            HitlInputField(
                field_id="timeline",
                label="Target milestones / approval timing",
                hint=(
                    "Anchor on approval and go-live dates committees track.\n"
                    "• Typical: budget approval → vendor award → pilot → production hypercare.\n"
                    "• Call out hard dependencies (e.g. “after CRM upgrade cutover in Q3”)."
                ),
                placeholder="e.g. Budget Jul 2026; pilot Oct 2026; GA Jan 2027",
                required=False,
            ),
            HitlInputField(
                field_id="risks_and_controls",
                label="Risks, controls, or key dependencies",
                hint=(
                    "Pair risk → mitigation so Internal Audit sees governance.\n"
                    "• Think: adoption, data residency, integration breakage, vendor concentration.\n"
                    "• Note mandatory gates (DPIA, legal review, security architecture sign-off)."
                ),
                placeholder="e.g. Low adoption → phased rollout + exec champions",
                required=False,
            ),
            HitlInputField(
                field_id="additional_context",
                label="Other context for Finance review",
                hint=(
                    "Strategy alignment, policy exceptions, related programmes, or constraints.\n"
                    "• Examples: “Supports FY26 digitise ops KPI”, “requires Treasury liquidity feed”, "
                    "“overlaps with ERP programme wave 2”. Leave blank if nothing material."
                ),
                placeholder="e.g. Aligns to FY26 cost‑takeout target; contingent on network upgrade",
                required=False,
            ),
        ]

    def _effective_form8_hitl_spec(self, request: ChatRequest) -> list[HitlInputField]:
        ws = request.workspace_settings
        if ws and ws.custom_hitl_fields:
            return list(ws.custom_hitl_fields)
        return self._form8_hitl_spec()

    def _required_form8_field_ids(self, request: ChatRequest) -> tuple[str, ...]:
        ws = request.workspace_settings
        if ws and ws.custom_hitl_fields:
            return tuple(f.field_id for f in ws.custom_hitl_fields if f.required)
        return _FORM8_REQUIRED_INPUT_IDS

    def _form8_hitl_fields_for_request(self, request: ChatRequest) -> list[HitlInputField]:
        base = self._effective_form8_hitl_spec(request)
        effective = self._effective_form8_inputs(request)
        return enrich_form8_hitl_fields(base, request.message or "", effective)

    def _form8_missing_required_fields(
        self, payload: Form8InputPayload | None, request: ChatRequest
    ) -> list[str]:
        req_ids = self._required_form8_field_ids(request)
        if payload is None:
            return list(req_ids)
        data = payload.model_dump()
        missing: list[str] = []
        for fid in req_ids:
            val = data.get(fid)
            if not isinstance(val, str) or not self._form8_required_scalar_is_substantive(fid, val):
                missing.append(fid)
        return missing

    def _form8_scalar_normalized(self, raw: str) -> str:
        return re.sub(r"\s+", " ", raw.strip().lower())

    def _form8_value_is_placeholder(self, raw: str) -> bool:
        norm = self._form8_scalar_normalized(raw)
        if not norm:
            return True
        if norm in _FORM8_PLACEHOLDER_PHRASES:
            return True
        skeleton = re.sub(r"[^a-z0-9]", "", norm)
        if skeleton and skeleton in _FORM8_PLACEHOLDER_SKELETONS:
            return True
        if re.fullmatch(r"[\W_]+", norm):
            return True
        return False

    def _form8_cost_estimate_has_quant_signal(self, raw: str) -> bool:
        s = raw.strip()
        if not s:
            return False
        if _COST_SIGNAL_RE.search(s):
            return True
        return len(s) >= 32

    def _form8_required_scalar_is_substantive(self, field_id: str, raw: str) -> bool:
        s = raw.strip()
        if not s:
            return False
        if self._form8_value_is_placeholder(s):
            return False
        min_len = _FORM8_REQUIRED_MIN_LEN.get(field_id, 3)
        if len(s) < min_len:
            return False
        if field_id == "cost_estimate" and not self._form8_cost_estimate_has_quant_signal(s):
            return False
        return True

    def _form8_inputs_ready(self, payload: Form8InputPayload | None, request: ChatRequest) -> bool:
        return not self._form8_missing_required_fields(payload, request)

    def _form8_hitl_partial_summary(self, request: ChatRequest) -> str:
        effective = self._effective_form8_inputs(request)
        if effective is None:
            return ""
        lines: list[str] = []
        for k, v in effective.model_dump(exclude_none=True).items():
            if isinstance(v, str) and v.strip():
                lines.append(f"- {k.replace('_', ' ').title()}: {v.strip()}")
        return "\n".join(lines)

    def _form8_hitl_response(self, session_id: str, request: ChatRequest) -> ChatResponse:
        prompt_text = self._form8_hitl_prompt_text_for_request(request)
        effective = self._effective_form8_inputs(request)
        missing_ids = self._form8_missing_required_fields(effective, request)
        label_by_id = {f.field_id: f.label for f in self._effective_form8_hitl_spec(request)}
        missing_labels = [label_by_id[mid] for mid in missing_ids if mid in label_by_id]
        extra = ""
        if missing_labels:
            extra = (
                "\n\n**Still needed before drafting:** "
                + "; ".join(missing_labels)
                + ". Replace placeholders (such as TBD) with specifics, and ensure cost includes "
                "numbers or currency. Use the checklist or reply with those labelled sections."
            )
        core = (
            "I paused drafting because Form 8 / business-case workflows need factual inputs from you. "
            + prompt_text
            + extra
        )
        coaching: str | None = None
        if self.settings.openai_api_key and missing_labels:
            coaching = compose_form8_hitl_coaching(
                missing_field_labels=missing_labels,
                partial_inputs_summary=self._form8_hitl_partial_summary(request),
                model=self.settings.deepagent_model,
                api_key=self.settings.openai_api_key,
                base_url=self.settings.openai_base_url,
            )
        answer = f"{coaching.strip()}\n\n---\n\n{core}" if coaching else core
        return ChatResponse(
            session_id=session_id,
            answer=answer,
            steps=[
                AgentStep(
                    title="Human checkpoint: structured Form 8 inputs",
                    detail="AutoGPT-style gate—complete the checklist so the governed draft can cite real sponsors, funding, benefits, and cost signals.",
                    status="needs_review",
                    tool="hitl_form8",
                ),
                AgentStep(
                    title="Produce review-ready artefact",
                    detail="Once inputs arrive, DeepAgent routes policy retrieval, drafts the package, and applies your HTML or Word export choice.",
                    status="pending",
                    tool="form8_drafting",
                ),
            ],
            sources=self._default_sources(request.message),
            suggested_actions=[
                "Reply in chat with labelled answers, use the checklist panel, or both",
                "Pick HTML or Word in Output format before sending, if you need a file",
                "Save as a reusable monthly flow after review",
            ],
            needs_human_review=True,
            pending_hitl=True,
            hitl_prompt=prompt_text,
            hitl_fields=self._form8_hitl_fields_for_request(request),
            hitl_suggestions_disclaimer=FORM8_HITL_SUGGESTIONS_DISCLAIMER,
        )

    def _compose_form8_demo_answer(
        self,
        request: ChatRequest,
        tool_json: str,
        *,
        narrative_md: str | None = None,
    ) -> str:
        lines: list[str] = []
        if narrative_md:
            lines.append(narrative_md.rstrip())
            lines.extend(["", "---", ""])
            lines.extend(["### Structured inputs (verbatim)", ""])
            if request.form8_inputs:
                for key, val in request.form8_inputs.model_dump(exclude_none=True).items():
                    if isinstance(val, str) and val.strip():
                        label = key.replace("_", " ").title()
                        lines.append(f"- **{label}:** {val.strip()}")
            else:
                lines.append("_No structured payload attached._")
        else:
            lines.extend(
                [
                    "## Form 8 / business case draft (demo)",
                    "",
                    "Structured inputs you provided (review for accuracy before any approval route):",
                    "",
                ]
            )
            if request.form8_inputs:
                for key, val in request.form8_inputs.model_dump(exclude_none=True).items():
                    if isinstance(val, str) and val.strip():
                        label = key.replace("_", " ").title()
                        lines.append(f"- **{label}:** {val.strip()}")
        lines.extend(["", "### Package outline (governed scaffold)", ""])
        try:
            parsed = json.loads(tool_json)
            if isinstance(parsed, dict):
                sections = parsed.get("sections")
                if isinstance(sections, dict):
                    for title, body in sections.items():
                        if isinstance(body, str):
                            lines.append(f"- **{title.replace('_', ' ').title()}:** {body}")
                missing = parsed.get("missing_inputs")
                if isinstance(missing, list) and missing:
                    lines.append("")
                    lines.append(
                        "**Still clarify with the business:** "
                        + ", ".join(str(x) for x in missing[:8])
                        + ("…" if len(missing) > 8 else "")
                    )
        except json.JSONDecodeError:
            lines.append(self._truncate_tool_text(tool_json, 800))
        lines.extend(
            [
                "",
                "This content is draft-only for human review. Do not submit as an approved Form 8 until "
                "Finance validates numbers, approvals, and system records.",
            ],
        )
        return "\n".join(lines)

    def _apply_output_format(self, response: ChatResponse, fmt: str) -> ChatResponse:
        if getattr(response, "pending_hitl", False) or fmt == "markdown":
            return response
        if fmt not in {"html", "docx"}:
            return response
        body = response.answer or ""
        title = "Form 8 / business case draft"
        if fmt == "html":
            html_doc = build_form8_html_document(title, body)
            response.output_artifact = OutputArtifact(
                filename="form8-draft.html",
                mime_type="text/html; charset=utf-8",
                content_base64=base64_payload(html_doc.encode("utf-8")),
            )
        else:
            docx_bytes = build_form8_docx_bytes(title, body)
            response.output_artifact = OutputArtifact(
                filename="form8-draft.docx",
                mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                content_base64=base64_payload(docx_bytes),
            )
        return response

    def stream_turn(self, request: ChatRequest) -> Iterator[dict]:
        """AutoGPT-style visibility: SSE JSON lines consumed by `/api/chat/stream`."""
        run_id = str(uuid4())
        session_id = request.session_id or str(uuid4())
        counter = [0]

        yield self._stream_emit(
            counter,
            run_id,
            "run_start",
            {
                "title": "Finance DeepAgent run",
                "detail": (request.message or "")[:560],
            },
        )

        agent_runnable = self._resolve_live_agent(request)

        if agent_runnable is None:
            yield from self._stream_demo_mode(session_id, request, run_id, counter)
            return

        yield from self._stream_live_mode(session_id, request, run_id, counter, agent_runnable)

    def _stream_emit(
        self,
        counter: list[int],
        run_id: str,
        event_type: str,
        payload_fields: dict | None,
    ) -> dict:
        seq = counter[0]
        counter[0] += 1
        cleaned = {k: v for k, v in (payload_fields or {}).items() if v is not None}
        payload = AgentStreamPayload(**cleaned) if cleaned else None
        envelope = AgentStreamEnvelope(
            v=1,
            type=event_type,  # type: ignore[arg-type]
            run_id=run_id,
            ts_ms=int(time.time() * 1000),
            seq=seq,
        )
        return AgentStreamEvent(envelope=envelope, payload=payload).model_dump(mode="json")

    def _stream_intent_label_for_request(self, request: ChatRequest) -> str:
        if self._is_form8_case(request):
            tail = request.message.strip() or "continuing earlier Form 8 request"
            if len(tail) > 260:
                tail = tail[:260] + "…"
            return f"Form 8 / business-case thread — latest user message: {tail}"
        return self._stream_intent_label(request.message)

    def _stream_emit_form8_hitl_sequence(
        self,
        session_id: str,
        request: ChatRequest,
        run_id: str,
        counter: list[int],
    ) -> Iterator[dict]:
        yield self._stream_emit(
            counter,
            run_id,
            "planner",
            {
                "title": "Human-in-the-loop gate",
                "detail": "Form 8 drafts need structured finance inputs—reply in chat, use the checklist, or both.",
            },
        )
        specs = self._form8_hitl_fields_for_request(request)
        hp = self._form8_hitl_prompt_text_for_request(request)
        yield self._stream_emit(
            counter,
            run_id,
            "hitl_request",
            {
                "title": "Provide Form 8 case details",
                "detail": hp[:520],
                "hitl_prompt": hp,
                "hitl_fields": [s.model_dump(mode="json") for s in specs],
            },
        )
        hitl_resp = self._form8_hitl_response(session_id, request)
        yield self._stream_emit(
            counter,
            run_id,
            "chat_complete",
            {"chat_response": hitl_resp.model_dump(mode="json")},
        )
        yield self._stream_emit(
            counter,
            run_id,
            "run_end",
            {
                "title": "Waiting on inputs",
                "detail": "Send another message with your answers (same session).",
            },
        )

    def _stream_demo_mode(
        self, session_id: str, request: ChatRequest, run_id: str, counter: list[int]
    ) -> Iterator[dict]:
        msg = request.message
        effective = self._effective_form8_inputs(request)
        enriched = (
            request.model_copy(update={"form8_inputs": effective})
            if effective is not None
            else request
        )

        yield self._stream_emit(
            counter,
            run_id,
            "intent",
            {"title": "Finance intent", "detail": self._stream_intent_label_for_request(request)},
        )

        if self._is_form8_case(request) and not self._form8_inputs_ready(effective, request):
            yield from self._stream_emit_form8_hitl_sequence(session_id, request, run_id, counter)
            return

        plan_detail = "Using governed demo tools (live LLM disabled or unavailable)."
        if (
            self.settings.openai_api_key
            and self._is_form8_case(request)
            and self._form8_inputs_ready(effective, request)
        ):
            plan_detail = (
                "Structured checklist satisfied — enriching with policy/market tools plus chat-model narrative "
                "(OPENAI_API_KEY)."
            )
        yield self._stream_emit(
            counter,
            run_id,
            "planner",
            {
                "title": "Plan",
                "detail": plan_detail,
            },
        )

        if self._is_form8_case(request) and self._form8_inputs_ready(effective, request):
            yield self._stream_emit(
                counter,
                run_id,
                "hitl_resolve",
                {
                    "title": "Structured inputs received",
                    "detail": "Checklist satisfied; continuing with policy retrieval and Form 8 drafting tools.",
                },
            )

        for tool_name, args_preview, result_summary in self._mock_finance_tool_trace(enriched):
            yield self._stream_emit(
                counter,
                run_id,
                "tool_call",
                {
                    "title": f"Call {tool_name}",
                    "detail": "Allowlisted finance tool",
                    "tool_name": tool_name,
                    "tool_args_summary": args_preview,
                },
            )
            yield self._stream_emit(
                counter,
                run_id,
                "tool_result",
                {
                    "title": f"{tool_name} output",
                    "tool_name": tool_name,
                    "tool_result_summary": result_summary,
                },
            )

        response = self._mock_response(session_id, enriched)
        response = self._apply_output_format(response, request.output_format)
        yield self._stream_emit(
            counter,
            run_id,
            "assistant_final",
            {
                "title": "Draft for review",
                "detail": response.answer[:8000],
                "citations": [s.model_dump() for s in response.sources],
            },
        )
        yield self._stream_emit(
            counter,
            run_id,
            "chat_complete",
            {"chat_response": response.model_dump(mode="json")},
        )
        yield self._stream_emit(
            counter,
            run_id,
            "run_end",
            {"title": "Run complete", "detail": "Human review checkpoint."},
        )

    def _stream_intent_label(self, msg: str) -> str:
        m = msg.lower()
        if "form 8" in m or "business case" in m:
            return "Classified as Form 8 / business-case workflow."
        if "excel" in m or "spreadsheet" in m or "visual" in m:
            return "Classified as Excel digitalisation / reporting workflow."
        if "erp" in m or "invoice" in m or "payment" in m:
            return "Classified as ERP / AP / procurement lookup workflow."
        return "General finance copilot routing (policy, reporting, approvals)."

    def _truncate_tool_text(self, text: str, limit: int = 380) -> str:
        collapsed = text.replace("\n", " ").strip()
        if len(collapsed) <= limit:
            return collapsed
        return collapsed[: limit - 1] + "…"

    def _mock_finance_tool_trace(self, request: ChatRequest) -> list[tuple[str, dict[str, object], str]]:
        m = request.message.lower()
        rows: list[tuple[str, dict[str, object], str]] = []
        if self._is_form8_case(request):
            preview: dict[str, object] = {}
            if request.form8_inputs:
                preview = {
                    k: v
                    for k, v in request.form8_inputs.model_dump(exclude_none=True).items()
                    if isinstance(v, str) and v.strip()
                }
            inputs_json = json.dumps(preview) if preview else "{}"
            rows.append(
                (
                    "search_finance_policy",
                    {"query": "Form 8 business case approvals"},
                    self._truncate_tool_text(search_finance_policy("Form 8 business case approvals")),
                ),
            )
            rows.append(
                (
                    "search_market_signals",
                    {"query": request.message[:220]},
                    self._truncate_tool_text(search_market_signals(request.message[:220])),
                ),
            )
            rows.append(
                (
                    "draft_form8_business_case",
                    {"inputs_preview": preview or {"note": "structured fields attached"}},
                    self._truncate_tool_text(draft_form8_business_case(inputs_json)),
                ),
            )
            return rows
        if "excel" in m or "spreadsheet" in m or "visual" in m:
            rows.append(
                (
                    "analyze_excel_workbook",
                    {"file_name": "user_workbook.xlsx"},
                    self._truncate_tool_text(analyze_excel_workbook("user_workbook.xlsx")),
                ),
            )
            rows.append(
                (
                    "create_visualization_spec",
                    {"dataset_description": request.message[:220]},
                    self._truncate_tool_text(create_visualization_spec(request.message[:220])),
                ),
            )
            return rows
        if "erp" in m or "invoice" in m or "payment" in m:
            rows.append(
                (
                    "lookup_erp_record",
                    {"system": "ERP_SAMPLE", "object_type": "invoice", "identifier": "INV-UNKNOWN"},
                    self._truncate_tool_text(
                        lookup_erp_record("ERP_SAMPLE", "invoice", "INV-UNKNOWN")
                    ),
                ),
            )
            return rows

        q = request.message[:220] if request.message else "finance policy routing"
        rows.append(
            (
                "search_finance_policy",
                {"query": q},
                self._truncate_tool_text(search_finance_policy(q)),
            ),
        )
        return rows

    def _stream_live_mode(
        self,
        session_id: str,
        request: ChatRequest,
        run_id: str,
        counter: list[int],
        agent_runnable: object,
    ) -> Iterator[dict]:
        yield self._stream_emit(
            counter,
            run_id,
            "intent",
            {"title": "Finance intent", "detail": self._stream_intent_label_for_request(request)},
        )

        gate_effective = self._effective_form8_inputs(request)
        if self._is_form8_case(request) and not self._form8_inputs_ready(gate_effective, request):
            yield from self._stream_emit_form8_hitl_sequence(session_id, request, run_id, counter)
            return

        enriched_live = (
            request.model_copy(update={"form8_inputs": gate_effective})
            if gate_effective is not None
            else request
        )

        n_hist = len(request.conversation_history)
        planner_detail = (
            "LangGraph stream with replayed conversation from this session "
            f"({n_hist // 2} prior user/assistant turns)."
            if n_hist
            else "Streaming LangGraph / DeepAgents execution with visible checkpoints."
        )
        yield self._stream_emit(
            counter,
            run_id,
            "planner",
            {
                "title": "Planning",
                "detail": planner_detail,
            },
        )

        input_payload = {"messages": self._langchain_messages(enriched_live)}
        final_state: object | None = None

        try:
            stream_fn = getattr(agent_runnable, "stream", None)
            if callable(stream_fn):
                try:
                    chunks = stream_fn(input_payload, stream_mode="values")
                except TypeError:
                    chunks = stream_fn(input_payload)
                except Exception:
                    chunks = ()

                chunk_index = 0
                try:
                    for chunk in chunks:
                        final_state = chunk
                        chunk_index += 1
                        detail = self._stream_graph_chunk_preview(chunk, chunk_index)
                        yield self._stream_emit(
                            counter,
                            run_id,
                            "planner",
                            {
                                "title": f"Graph update #{chunk_index}",
                                "detail": detail,
                            },
                        )
                except Exception as stream_exc:
                    yield self._stream_emit(
                        counter,
                        run_id,
                        "error",
                        {
                            "error_code": type(stream_exc).__name__,
                            "error_message": self._safe_error_message(stream_exc),
                        },
                    )

            if final_state is None:
                final_state = agent_runnable.invoke(input_payload)

            answer = self._extract_answer(final_state)
            response = ChatResponse(
                session_id=session_id,
                answer=answer,
                steps=self._default_steps(request.message),
                sources=self._default_sources(request.message),
                suggested_actions=self._suggested_actions(request.message),
                needs_human_review=True,
            )
            response = self._apply_output_format(response, request.output_format)
            yield self._stream_emit(
                counter,
                run_id,
                "assistant_final",
                {"title": "Model output", "detail": answer[:8000]},
            )
            yield self._stream_emit(
                counter,
                run_id,
                "chat_complete",
                {"chat_response": response.model_dump(mode="json")},
            )
            yield self._stream_emit(
                counter,
                run_id,
                "run_end",
                {"title": "Run complete", "detail": "Review before using in production workflows."},
            )
        except Exception as exc:
            fallback = self._live_agent_error_response(session_id, request, exc)
            fallback = self._apply_output_format(fallback, request.output_format)
            yield self._stream_emit(
                counter,
                run_id,
                "error",
                {"error_code": type(exc).__name__, "error_message": self._safe_error_message(exc)},
            )
            yield self._stream_emit(
                counter,
                run_id,
                "assistant_final",
                {"title": "Demo fallback answer", "detail": fallback.answer[:8000]},
            )
            yield self._stream_emit(
                counter,
                run_id,
                "chat_complete",
                {"chat_response": fallback.model_dump(mode="json")},
            )
            yield self._stream_emit(
                counter,
                run_id,
                "run_end",
                {"title": "Run complete", "detail": "Live model unavailable; demo mode responded."},
            )

    def _stream_graph_chunk_preview(self, chunk: object, index: int) -> str:
        if isinstance(chunk, dict):
            msgs = chunk.get("messages")
            if isinstance(msgs, list) and msgs:
                return self._stream_message_digest(msgs[-1], index)
            keys = ", ".join(str(k) for k in chunk.keys())
            return f"State keys: {keys[:320]}"

        return f"Chunk {index}: {type(chunk).__name__}"

    def _stream_message_digest(self, message_obj: object, index: int) -> str:
        content = getattr(message_obj, "content", None)
        if isinstance(message_obj, dict):
            content = message_obj.get("content", content)

        preview = ""
        if isinstance(content, str):
            preview = content.strip()
        elif isinstance(content, list):
            pieces: list[str] = []
            for block in content:
                if isinstance(block, dict):
                    text = block.get("text")
                    if isinstance(text, str):
                        pieces.append(text)
                elif hasattr(block, "text"):
                    text_piece = getattr(block, "text", None)
                    if isinstance(text_piece, str):
                        pieces.append(text_piece)
            preview = " ".join(pieces)

        preview = preview.replace("\n", " ").strip()
        if not preview:
            return f"Message update #{index}"

        digest = preview[:2800]
        if len(preview) > 2800:
            digest += "…"
        return digest

    def _finance_tools_for_allowlist(self, allowed_tool_names: list[str] | None) -> list[Callable[..., str]]:
        if not allowed_tool_names:
            return [_FINANCE_TOOL_REGISTRY[k] for k in _FINANCE_TOOL_IDS]
        picked = [_FINANCE_TOOL_REGISTRY[n] for n in allowed_tool_names if n in _FINANCE_TOOL_REGISTRY]
        return picked if picked else [_FINANCE_TOOL_REGISTRY[k] for k in _FINANCE_TOOL_IDS]

    def _resolve_live_agent(self, request: ChatRequest):
        lc = request.llm_config
        ws = request.workspace_settings

        if lc is not None and not lc.enable_live_agent:
            return None
        if lc is None and not self.settings.enable_live_agent:
            return None

        needs_custom = bool(ws and ws.enabled_tool_ids) or bool(
            ws and ws.skill_instructions and ws.skill_instructions.strip()
        )

        model = (lc.model if lc else None) or self.settings.deepagent_model
        api_key = (lc.api_key if lc else None) or self.settings.openai_api_key
        base_url = (lc.base_url if lc else None) or self.settings.openai_base_url

        if lc is None and self._agent is not None and not needs_custom:
            return self._agent

        allowed = ws.enabled_tool_ids if ws and ws.enabled_tool_ids else None
        extra = ws.skill_instructions.strip() if ws and ws.skill_instructions else ""

        try:
            return self._create_agent(
                model=model,
                api_key=api_key,
                base_url=base_url,
                allowed_tool_names=allowed,
                extra_system_instructions=extra,
            )
        except Exception:
            return None

    def _create_agent(
        self,
        model: str,
        api_key: str | None,
        base_url: str | None,
        *,
        allowed_tool_names: list[str] | None = None,
        extra_system_instructions: str = "",
    ):
        from deepagents import create_deep_agent

        if api_key:
            os.environ["OPENAI_API_KEY"] = api_key
        if base_url:
            os.environ["OPENAI_BASE_URL"] = base_url

        tools = self._finance_tools_for_allowlist(allowed_tool_names)
        sys_prompt = SYSTEM_PROMPT
        if extra_system_instructions.strip():
            sys_prompt += "\n\n## Workspace skill instructions\n" + extra_system_instructions.strip()

        return create_deep_agent(
            model=self._normalize_openai_model(model),
            tools=tools,
            system_prompt=sys_prompt,
        )

    def _normalize_openai_model(self, model: str) -> str:
        if ":" in model:
            return model
        return f"openai:{model}"

    def _live_agent_error_response(
        self, session_id: str, request: ChatRequest, exc: Exception
    ) -> ChatResponse:
        effective = self._effective_form8_inputs(request)
        enriched = (
            request.model_copy(update={"form8_inputs": effective})
            if effective is not None
            else request
        )
        response = self._mock_response(session_id, enriched)
        response.answer = (
            "The live LLM endpoint could not complete this request, so I switched to demo-safe "
            "workflow mode. The product flow is still available: visible steps, Form 8/business-case "
            "drafting, Excel digitalisation, ERP connector planning, and reusable monthly flows. "
            f"Backend note: {self._safe_error_message(exc)}"
        )
        provider_hint = self._provider_error_hint(exc)
        response.steps = [
            AgentStep(
                title="Call live LangChain DeepAgent",
                detail="The backend attempted to use the configured live model endpoint."
                + (f" Detail: {provider_hint}" if provider_hint else ""),
                status="blocked",
                tool=self._request_model_name(request),
            ),
            AgentStep(
                title="Fallback to demo workflow mode",
                detail="The request was handled without failing the API so the frontend demo can continue.",
                status="completed",
                tool="demo_fallback",
            ),
            *response.steps,
        ]
        response.suggested_actions = self._fallback_suggestions(exc, response.suggested_actions)
        return response

    def _request_model_name(self, request: ChatRequest) -> str:
        if request.llm_config and request.llm_config.model:
            return self._normalize_openai_model(request.llm_config.model)
        return self.settings.deepagent_model

    def _mock_response(self, session_id: str, request: ChatRequest) -> ChatResponse:
        message = request.message.lower()
        steps = self._default_steps(request.message)

        if self._is_form8_case(request):
            payload: dict[str, object] = {}
            if request.form8_inputs:
                payload = {
                    k: v
                    for k, v in request.form8_inputs.model_dump(exclude_none=True).items()
                    if isinstance(v, str) and v.strip()
                }
            tool_raw = draft_form8_business_case(json.dumps(payload))
            narrative_md: str | None = None
            if self.settings.openai_api_key:
                narrative_md = compose_form8_narrative_markdown(
                    user_message=request.message,
                    form8_inputs={str(k): str(v) for k, v in payload.items()},
                    research_digest=extract_research_digest_from_draft_tool_json(tool_raw),
                    model=self.settings.deepagent_model,
                    api_key=self.settings.openai_api_key,
                    base_url=self.settings.openai_base_url,
                )
            answer = self._compose_form8_demo_answer(request, tool_raw, narrative_md=narrative_md)
        elif "excel" in message or "spreadsheet" in message or "visual" in message:
            answer = (
                "I can digitalise the workbook by profiling sheets, detecting manual inputs and formulas, "
                "checking data quality, suggesting structured tables, and drafting visualizations such as "
                "actual-vs-budget trends, variance waterfalls, and exception tables."
            )
        elif "erp" in message or "invoice" in message or "payment" in message:
            answer = (
                "I can use read-only ERP/AP/procurement connectors to retrieve permitted finance records, "
                "summarize the status, cite the source system, and draft the next action for human review."
            )
        else:
            answer = (
                "I can route this finance request through policy search, approved system lookup, Excel analysis, "
                "or a reusable monthly workflow. Tell me the task, period, entity, and desired output format."
            )

        return ChatResponse(
            session_id=session_id,
            answer=answer,
            steps=steps,
            sources=self._default_sources(request.message),
            suggested_actions=self._suggested_actions(request.message),
            needs_human_review=True,
        )

    def _default_steps(self, message: str) -> list[AgentStep]:
        return [
            AgentStep(
                title="Understand finance intent",
                detail=f"Classify the user request and identify whether it is policy, Form 8, Excel, ERP, or reporting work: {message}",
                status="completed",
            ),
            AgentStep(
                title="Select approved tools",
                detail="Choose governed read-only tools and identify any human-review checkpoints.",
                status="completed",
                tool="tool_router",
            ),
            AgentStep(
                title="Gather trusted context",
                detail="Retrieve policy, ERP, Excel, BI, or document context that the user is permitted to access.",
                status="needs_review",
                tool="finance_context",
            ),
            AgentStep(
                title="Draft review-ready output",
                detail="Prepare a cited answer, draft package, visualization spec, or reusable monthly workflow.",
                status="pending",
            ),
        ]

    def _default_sources(self, message: str) -> list[SourceRef]:
        return [
            SourceRef(
                title="Finance Approval Matrix",
                system="finance_policy",
                reference="FIN-APPROVAL-MATRIX:2026",
            ),
            SourceRef(
                title="Read-only Finance Connector",
                system="erp_gateway",
                reference="ERP-GATEWAY:SAMPLE",
            ),
        ]

    def _suggested_actions(self, message: str) -> list[str]:
        return [
            "Fine-tune the current step",
            "Save this as a reusable monthly flow",
            "Export a draft for human review",
        ]

    def _message_body_to_text(self, message_obj: object) -> str | None:
        content = getattr(message_obj, "content", None)
        if isinstance(message_obj, dict):
            content = message_obj.get("content", content)
        if isinstance(content, str) and content.strip():
            return content.strip()
        if isinstance(content, list):
            pieces: list[str] = []
            for block in content:
                if isinstance(block, dict):
                    txt = block.get("text")
                    if isinstance(txt, str):
                        pieces.append(txt)
                elif hasattr(block, "text"):
                    tp = getattr(block, "text", None)
                    if isinstance(tp, str):
                        pieces.append(tp)
            merged = "\n".join(pieces).strip()
            return merged if merged else None
        return None

    def _extract_answer(self, result: object) -> str:
        fallback = (
            "The DeepAgent completed the request. Please review the generated output before using it."
        )
        if not isinstance(result, dict):
            return fallback
        messages = result.get("messages")
        if not isinstance(messages, list) or not messages:
            return fallback

        for msg_obj in reversed(messages):
            type_name = type(msg_obj).__name__.lower()
            if "tool" in type_name:
                continue
            text = self._message_body_to_text(msg_obj)
            if text:
                return text
        return fallback

    def _extract_provider_detail(self, exc: Exception) -> str:
        """Parse OpenAI/Poe-compatible errors. str(exc) is often useless; body may be str, dict, or empty."""
        status = getattr(exc, "status_code", None)
        collected: list[str] = []

        def push(text: str) -> None:
            text = text.replace("\n", " ").strip()
            if text and text not in collected:
                collected.append(text)

        def ingest_payload(obj: object) -> None:
            if obj is None:
                return
            payload = obj
            if isinstance(obj, (bytes, bytearray)):
                try:
                    payload = obj.decode("utf-8")
                except Exception:
                    return
            if isinstance(payload, str):
                s = payload.strip()
                if not s:
                    return
                if s.startswith("{"):
                    try:
                        payload = json.loads(s)
                    except json.JSONDecodeError:
                        push(s[:800])
                        return
                else:
                    push(s[:800])
                    return
            if not isinstance(payload, dict):
                return
            err = payload.get("error")
            if isinstance(err, dict):
                for key in ("message", "type", "code"):
                    val = err.get(key)
                    if val is not None and str(val).strip():
                        push(str(val))
            elif isinstance(err, str) and err.strip():
                push(err)
            elif isinstance(payload.get("message"), str):
                push(payload["message"])

        # Walk wrapping exceptions (LangChain/graph often chains the httpx/OpenAI error)
        chain: list[BaseException] = []
        visited: set[int] = set()
        cursor: BaseException | None = exc
        while cursor is not None and len(chain) < 8:
            cid = id(cursor)
            if cid in visited:
                break
            visited.add(cid)
            chain.append(cursor)
            nxt = cursor.__cause__ if cursor.__cause__ is not None else cursor.__context__
            cursor = nxt if isinstance(nxt, BaseException) else None

        for err in chain:
            ingest_payload(getattr(err, "body", None))

            msg = getattr(err, "message", None)
            if isinstance(msg, str) and msg.strip():
                push(msg)

            resp = getattr(err, "response", None)
            if resp is None:
                continue
            for attr_name in ("json", "_content", "text", "body", "content"):
                blob = getattr(resp, attr_name, None)
                if attr_name == "json" and callable(blob):
                    try:
                        ingest_payload(blob())
                    except Exception:
                        pass
                elif isinstance(blob, (bytes, bytearray, str)):
                    ingest_payload(blob)
                elif isinstance(blob, dict):
                    ingest_payload(blob)

            # OpenAI LegacyAPIResponse exposes .parsed or raw
            hp = getattr(resp, "http_response", None)
            if hp is not None:
                try:
                    ingest_payload(getattr(hp, "content", None))
                except Exception:
                    pass

            for arg in getattr(err, "args", ()) or ():
                if isinstance(arg, dict):
                    ingest_payload(arg)
                elif isinstance(arg, str) and len(arg) > 12 and arg != err.__class__.__name__:
                    push(arg)

        text = "; ".join(collected) if collected else ""
        if not text:
            text = str(exc).strip()
        if not text or text in {exc.__class__.__name__, repr(exc)}:
            text = ""

        if status is not None:
            if text:
                if f"HTTP {status}" not in text and str(status) not in text:
                    text = f"{text} (HTTP {status})"
            else:
                text = (
                    f"HTTP {status} — response body could not be parsed "
                    "(enable backend debug logging or try the same call with curl to see JSON)"
                )

        return text

    def _truncate_detail(self, text: str, limit: int = 420) -> str:
        text = text.replace("\n", " ").strip()
        if len(text) <= limit:
            return text
        return text[: limit - 1] + "…"

    def _provider_error_hint(self, exc: Exception) -> str:
        return self._truncate_detail(self._extract_provider_detail(exc), 360)

    def _safe_error_message(self, exc: Exception) -> str:
        detail = self._extract_provider_detail(exc)
        lower = detail.lower()

        if "quota" in lower or "rate limit" in lower or "rate_limit" in lower or "429" in detail:
            return self._truncate_detail(detail) if len(detail) > 20 else "model quota or rate limit reached"
        if "api_key" in lower or "authentication" in lower or "401" in detail or "403" in detail:
            return self._truncate_detail(detail) if len(detail) > 20 else "model authentication failed"
        if "invalid" in lower and "model" in lower:
            return self._truncate_detail(detail)
        if exc.__class__.__name__ in {"BadRequestError", "APIError"} and len(detail) > len(exc.__class__.__name__):
            return self._truncate_detail(detail)
        if detail and detail != exc.__class__.__name__:
            return self._truncate_detail(detail)
        return exc.__class__.__name__

    def _fallback_suggestions(self, exc: Exception, base: list[str]) -> list[str]:
        detail = self._extract_provider_detail(exc).lower()
        extra: list[str] = []
        if "quota" in detail or "rate" in detail:
            extra.append("Wait and retry, or reduce message size if the provider limits input tokens")
        if "model" in detail and ("invalid" in detail or "not found" in detail or "unknown" in detail):
            extra.append("Confirm the model id on Poe (GET /v1/models) matches DEEPAGENT_MODEL")
        if "400" in detail or "bad request" in detail:
            extra.append("Check base URL, model name, and API key for this provider")
        merged = extra + [
            "Retry after the provider quota resets",
            "Switch ENABLE_LIVE_AGENT=false or disable 'Use live LLM' for a stable demo",
        ]
        seen: set[str] = set()
        out: list[str] = []
        for item in merged + base:
            if item not in seen:
                seen.add(item)
                out.append(item)
        return out
