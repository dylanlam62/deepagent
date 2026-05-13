"""Attach policy / ERP / market-backed drafts to Form 8 HITL fields."""

from __future__ import annotations

import json
from typing import Any

from app.schemas import Form8InputPayload, HitlInputField, SourceRef
from app.tools import (
    lookup_erp_record,
    search_finance_policy,
    search_market_signals,
    suggest_form8_project_title,
)

FORM8_HITL_SUGGESTIONS_DISCLAIMER = (
    "Suggestions combine finance policy index stubs, ERP sample reads, and illustrative market "
    "bands. They are not approved Finance facts—review, cite internally, and edit every field before submit."
)


def _refs(raw: Any) -> list[SourceRef]:
    if not isinstance(raw, list):
        return []
    out: list[SourceRef] = []
    for x in raw:
        if not isinstance(x, dict):
            continue
        t, s, r = x.get("title"), x.get("system"), x.get("reference")
        if isinstance(t, str) and isinstance(s, str) and isinstance(r, str):
            out.append(SourceRef(title=t, system=s, reference=r))
    return out


def _dedupe_sources(items: list[SourceRef]) -> list[SourceRef]:
    seen: set[tuple[str, str]] = set()
    ordered: list[SourceRef] = []
    for ref in items:
        key = (ref.system, ref.reference)
        if key in seen:
            continue
        seen.add(key)
        ordered.append(ref)
    return ordered


def _policy_snippet(policy: dict[str, Any], key: str, fallback: str = "") -> str:
    sn = policy.get("snippets")
    if isinstance(sn, dict):
        val = sn.get(key)
        if isinstance(val, str):
            return val.strip()
    return fallback


def _first_match_summary(policy: dict[str, Any]) -> str:
    matches = policy.get("matches")
    if isinstance(matches, list) and matches:
        first = matches[0]
        if isinstance(first, dict):
            summ = first.get("summary")
            if isinstance(summ, str):
                return summ.strip()
    return ""


def _build_suggestions(
    message: str,
    effective: Form8InputPayload | None,
) -> dict[str, dict[str, Any]]:
    topic = (message or "").strip()[:800]
    policy = json.loads(search_finance_policy(topic))
    market = json.loads(search_market_signals(topic))
    cc_key = (effective.cost_center or "").strip() if effective else ""
    erp = json.loads(lookup_erp_record("ERP", "cost_center", cc_key or "draft-lookup"))

    policy_c = _refs(policy.get("citations"))
    market_c = _refs(market.get("citations"))
    erp_c = _refs(erp.get("citations"))

    title = suggest_form8_project_title(message)
    cc_label = erp.get("suggested_cost_center_label")
    fields = erp.get("fields")
    if not isinstance(cc_label, str) and isinstance(fields, dict):
        cc_raw = fields.get("cost_center")
        if isinstance(cc_raw, str):
            cc_label = f"{cc_raw} — validate in COA"

    summ = _first_match_summary(policy)

    return {
        "project_name": {
            "text": f"{title} — align with PMO / procurement naming.",
            "sources": _dedupe_sources(market_c[:1] + policy_c[:1]),
        },
        "sponsor_dept": {
            "text": (
                "State the sponsor role + department Finance will route for approval "
                "(see matrix for reviewer thresholds)."
            ),
            "sources": _dedupe_sources(policy_c[:2]),
        },
        "cost_center": {
            "text": (
                f"Sample ERP mapping: {cc_label or 'run live COA lookup'}. "
                "Replace with ledger-backed code before approval."
            ),
            "sources": _dedupe_sources(erp_c + policy_c[:1]),
        },
        "capex_or_opex": {
            "text": _policy_snippet(
                policy,
                "capex_opex",
                "Classify per fixed-asset vs expense policy; split subscriptions vs implementation.",
            ),
            "sources": _dedupe_sources(policy_c[:2]),
        },
        "expected_benefits": {
            "text": str(market.get("benefits_example", "")).strip(),
            "sources": _dedupe_sources(market_c[:2]),
        },
        "cost_estimate": {
            "text": str(market.get("cost_example", "")).strip(),
            "sources": _dedupe_sources(market_c[:2]),
        },
        "timeline": {
            "text": str(market.get("timeline_example", "")).strip(),
            "sources": _dedupe_sources(market_c[-1:] if market_c else []),
        },
        "risks_and_controls": {
            "text": (
                f"{_policy_snippet(policy, 'controls')} {str(market.get('risk_example', '')).strip()}"
            ).strip(),
            "sources": _dedupe_sources(policy_c[:1] + market_c[:1]),
        },
        "additional_context": {
            "text": (
                f"Tie to corporate KPIs / overlapping programmes. Policy cue: {summ[:320]}".strip()
            ),
            "sources": _dedupe_sources(policy_c[:2]),
        },
    }


def enrich_form8_hitl_fields(
    base_fields: list[HitlInputField],
    message: str,
    effective: Form8InputPayload | None,
) -> list[HitlInputField]:
    suggestions = _build_suggestions(message, effective)
    out: list[HitlInputField] = []
    for field in base_fields:
        sug = suggestions.get(field.field_id)
        if not sug:
            out.append(field)
            continue
        text = sug.get("text")
        srcs = sug.get("sources") or []
        if not isinstance(text, str) or not text.strip():
            out.append(field)
            continue
        src_list = srcs if isinstance(srcs, list) else []
        out.append(
            field.model_copy(
                update={
                    "suggested_value": text.strip(),
                    "suggestion_sources": _dedupe_sources(
                        [s for s in src_list if isinstance(s, SourceRef)]
                    ),
                }
            )
        )
    return out
