"""Optional LLM layers for Form 8 — used when OpenAI-compatible credentials are configured.

Keeps deterministic gates (required fields, placeholders) in ``FinanceDeepAgent``; this module only
adds narrative prose so demo/streaming paths feel like a copilot rather than a static template.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)


def strip_provider_prefix(model: str) -> str:
    """``deepagent_model`` may be ``openai:gpt-4o-mini`` — ChatOpenAI expects the suffix."""
    m = (model or "").strip()
    if ":" in m:
        return m.split(":", 1)[1].strip()
    return m


def _invoke_chat(
    *,
    system: str,
    user: str,
    model: str,
    api_key: str | None,
    base_url: str | None,
    temperature: float,
    max_tokens: int | None = 4096,
) -> str | None:
    if not api_key:
        return None
    try:
        from langchain_core.messages import HumanMessage, SystemMessage
        from langchain_openai import ChatOpenAI
    except ImportError:
        logger.warning("langchain_openai/langchain_core unavailable for Form 8 narrative")
        return None

    kwargs: dict[str, Any] = {
        "model": strip_provider_prefix(model),
        "api_key": api_key,
        "temperature": temperature,
        "timeout": 120,
    }
    if base_url:
        kwargs["base_url"] = base_url
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens

    try:
        llm = ChatOpenAI(**kwargs)
        out = llm.invoke([SystemMessage(content=system), HumanMessage(content=user)])
        content = getattr(out, "content", None)
        if isinstance(content, str) and content.strip():
            return content.strip()
    except Exception:
        logger.exception("Form 8 LLM invocation failed")
    return None


def compose_form8_narrative_markdown(
    *,
    user_message: str,
    form8_inputs: dict[str, str],
    research_digest: str,
    model: str,
    api_key: str | None,
    base_url: str | None,
) -> str | None:
    """Draft a reviewer-facing Form 8 memo body (markdown). Returns None if LLM unavailable."""
    inputs_blob = json.dumps(form8_inputs, ensure_ascii=False, indent=2)
    sys = """You are HKT Finance DeepAgent drafting an internal Form 8 / business-case style memo.

Rules:
- Use ONLY the structured checklist JSON for factual claims about sponsor, cost centre, figures, timelines, and scope.
- Treat the research digest as illustrative internal/policy context — cite it qualitatively; do not invent approvals, signatures, or budget IDs.
- Write concise executive-ready prose with clear headings (## / ###).
- Include sections: Executive summary; Problem / objective; Financial justification (tie to figures given); Risks, controls & dependencies; Implementation / milestones; Approvals path (generic matrix language only).
- End with one short bullet list titled "## Review checklist for Finance" (what humans must validate).
- Do not claim the Form 8 is submitted or approved. Tone: collaborative, precise, finance-native."""

    user = f"""User message (intent / emphasis):\n{user_message.strip()[:2400]}

Structured checklist (source of truth):\n{inputs_blob}

Research digest (policy / illustrative benchmarks — verify internally):\n{(research_digest or '(none)')[:6500]}

Produce markdown body only (no outer JSON). Start with "## Form 8 / business case draft"."""

    return _invoke_chat(
        system=sys,
        user=user,
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=0.35,
    )


def compose_form8_hitl_coaching(
    *,
    missing_field_labels: list[str],
    partial_inputs_summary: str,
    model: str,
    api_key: str | None,
    base_url: str | None,
) -> str | None:
    """Short conversational nudge when the checklist is incomplete."""
    if not missing_field_labels:
        return None
    sys = """You are HKT Finance DeepAgent helping a colleague complete Form 8 intake.
Write 2–4 sentences: friendly, specific, no filler. Name what's still missing using their labels.
Do not invent numbers, sponsors, or cost centres. Do not apologize excessively."""

    user = (
        "Still missing checklist items:\n- "
        + "\n- ".join(missing_field_labels)
        + "\n\nWhat we already have (may be partial):\n"
        + (partial_inputs_summary.strip()[:1800] or "(nothing structured yet)")
    )
    return _invoke_chat(
        system=sys,
        user=user,
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=0.45,
        max_tokens=512,
    )


def extract_research_digest_from_draft_tool_json(tool_json: str) -> str:
    try:
        parsed = json.loads(tool_json)
        if isinstance(parsed, dict):
            digest = parsed.get("research_digest")
            if isinstance(digest, str):
                return digest
    except (json.JSONDecodeError, TypeError):
        pass
    return ""


_DIGIT_RE = re.compile(r"\d")


def infer_residual_clarifications(inputs: dict[str, Any]) -> list[str]:
    """Human-readable follow-ups derived from optional fields (not the five required gates)."""

    missing: list[str] = []

    sponsor = str(inputs.get("sponsor_dept") or "").strip()
    if sponsor and len(sponsor) < 12:
        missing.append(
            "named_budget_owner_or_exec_sponsor — add accountable owner (name/role) if policy requires"
        )

    timeline = str(inputs.get("timeline") or "").strip()
    if len(timeline) < 6:
        missing.append(
            "target_approval_or_key_milestone_dates — anchor steering committees and procurement gates"
        )

    benefits = str(inputs.get("expected_benefits") or "").strip()
    if benefits and not _DIGIT_RE.search(benefits):
        missing.append(
            "quantified_benefit_assumptions — add at least one metric, dollar estimate, or % with timeframe"
        )

    capex = str(inputs.get("capex_or_opex") or "").strip()
    if not capex:
        missing.append("capex_vs_opex_classification — affects capitalization and threshold routing")

    return missing[:8]
