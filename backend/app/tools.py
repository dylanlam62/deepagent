import json
import logging
import re
import urllib.error
import urllib.request
from typing import Any

from app.config import get_settings
from app.form8_llm import infer_residual_clarifications

logger = logging.getLogger(__name__)


def _json_post(url: str, payload: dict[str, Any], timeout_s: float = 12.0) -> dict[str, Any] | None:
    try:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = resp.read().decode("utf-8")
            parsed = json.loads(body)
            return parsed if isinstance(parsed, dict) else None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        logger.debug("form8 HTTP backend failed for %s: %s", url, exc)
        return None


def search_finance_policy(query: str) -> str:
    """Search HKT finance policies, SOPs, approval matrices, and month-end guidance.

    JSON shape includes `citations` (title, system, reference) for UI sourcing strips.
    Optional: set ``FORM8_POLICY_SEARCH_URL`` to POST ``{"query": "<text>"}`` and merge with stubs.
    """
    settings = get_settings()
    merged_matches: list[dict[str, Any]] = []
    merged_citations: list[dict[str, str]] = []
    snippets: dict[str, str] = {}

    remote = None
    if settings.form8_policy_search_url:
        remote = _json_post(settings.form8_policy_search_url, {"query": query})
    if remote:
        rm = remote.get("matches")
        if isinstance(rm, list):
            merged_matches.extend([x for x in rm if isinstance(x, dict)])
        rc = remote.get("citations")
        if isinstance(rc, list):
            merged_citations.extend([x for x in rc if isinstance(x, dict)])
        rs = remote.get("snippets")
        if isinstance(rs, dict):
            for k, v in rs.items():
                if isinstance(k, str) and isinstance(v, str):
                    snippets[k] = v

    merged_matches.extend(
        [
            {
                "title": "Finance Approval Matrix",
                "reference": "FIN-APPROVAL-MATRIX:2026",
                "summary": (
                    "Approval threshold and reviewer requirements depend on spend type, cost center, "
                    "and budget status."
                ),
            },
            {
                "title": "Month-End Closing SOP",
                "reference": "FIN-MEC-SOP:AP-ACCRUALS",
                "summary": (
                    "Accrual, variance, and AP reconciliation packs require source evidence and "
                    "finance manager review."
                ),
            },
        ]
    )
    merged_citations.extend(
        [
            {"title": "Finance Approval Matrix", "system": "PolicyIndex", "reference": "FIN-APPROVAL-MATRIX:2026"},
            {"title": "Month-End Closing SOP", "system": "PolicyIndex", "reference": "FIN-MEC-SOP:AP-ACCRUALS"},
        ]
    )
    if not snippets:
        snippets = {
            "capex_opex": (
                "Capitalise software/hardware per fixed-asset policy; expense SaaS seats, training, "
                "and T&M consulting unless capitalization criteria are met."
            ),
            "controls": (
                "Document procurement route, segregation of duties, and evidence packs for audit trail."
            ),
        }

    out = {
        "query": query,
        "matches": merged_matches,
        "citations": merged_citations,
        "snippets": snippets,
    }
    return json.dumps(out)


def lookup_erp_record(system: str, object_type: str, identifier: str) -> str:
    """Read a finance object from an approved ERP, AP, procurement, or BI source.

    Optional: ``FORM8_ERP_LOOKUP_URL`` POST body
    ``{"system": "...", "object_type": "...", "identifier": "..."}``.
    """
    settings = get_settings()
    remote = None
    if settings.form8_erp_lookup_url:
        remote = _json_post(
            settings.form8_erp_lookup_url,
            {"system": system, "object_type": object_type, "identifier": identifier},
        )

    source_reference = f"{system}:{object_type}:{identifier}"
    fields = {
        "vendor": "Sample Vendor Limited",
        "cost_center": "FIN-001",
        "amount": 125000,
        "currency": "HKD",
        "approval_status": "Pending finance manager review",
    }
    if remote and isinstance(remote.get("fields"), dict):
        fields.update({str(k): v for k, v in remote["fields"].items()})

    citations = [
        {"title": "ERP master read", "system": system, "reference": source_reference},
    ]
    if remote and isinstance(remote.get("citations"), list):
        citations.extend([x for x in remote["citations"] if isinstance(x, dict)])

    cc_label = fields.get("cost_center")
    suggested_label = None
    if isinstance(cc_label, str):
        suggested_label = f"{cc_label} — validate description in live COA"

    out = {
        "system": system,
        "object_type": object_type,
        "identifier": identifier,
        "status": remote.get("status") if remote else "sample-read-only-result",
        "fields": fields,
        "source_reference": remote.get("source_reference") if remote else source_reference,
        "suggested_cost_center_label": suggested_label,
        "citations": citations,
    }
    return json.dumps(out)


def search_market_signals(query: str, category_hint: str | None = None) -> str:
    """Illustrative finance-automation benchmarks (not quotes)—always cite and verify internally.

    Optional: ``FORM8_MARKET_SEARCH_URL`` POST ``{"query": "...", "category_hint": "..."}``.
    """
    settings = get_settings()
    remote = None
    if settings.form8_market_search_url:
        remote = _json_post(
            settings.form8_market_search_url,
            {"query": query, "category_hint": category_hint or ""},
        )

    stub = {
        "query": query,
        "category_hint": category_hint,
        "citations": [
            {
                "title": "Finance automation productivity benchmarks",
                "system": "MarketSignalStub",
                "reference": "MS-FIN-AUTO:2026-Q2",
            },
            {
                "title": "SaaS implementation timeline bands",
                "system": "MarketSignalStub",
                "reference": "MS-SaaS-IMPL:2026-Q2",
            },
        ],
        "benefits_example": (
            "Illustrative: −20–35% invoice exception volume within 12 months for AP automation "
            "(peer median—substitute internal KPIs)."
        ),
        "cost_example": (
            "Illustrative Y1 TCO band USD 120k–250k for mid-market finance SaaS plus SI "
            "(not a procurement quote)."
        ),
        "timeline_example": (
            "Typical 6–10 months from vendor award to steady-state for governed finance SaaS; "
            "align gates to your fiscal calendar."
        ),
        "risk_example": (
            "Common themes: vendor concentration, integration breakage, adoption lag—pair each "
            "risk with mitigation and Internal Audit visibility."
        ),
    }
    if remote:
        for key in ("citations", "benefits_example", "cost_example", "timeline_example", "risk_example"):
            val = remote.get(key)
            if val is not None:
                stub[key] = val

    return json.dumps(stub)


def draft_form8_business_case(inputs_json: str) -> str:
    """Draft a Form 8 or business-case package from finance user inputs and retrieved source data."""
    inputs: dict[str, Any] = json.loads(inputs_json or "{}")
    pn_raw = inputs.get("project_name")
    project_name = (
        str(pn_raw).strip()
        if pn_raw is not None and str(pn_raw).strip()
        else "Untitled finance initiative"
    )

    q_pol = f"Form 8 approvals business case capex opex funding {project_name}"
    q_mkt = f"{project_name} finance automation SaaS implementation benefits benchmarks"
    q_mkt = q_mkt[:280]

    policy_raw = search_finance_policy(q_pol)
    market_raw = search_market_signals(q_mkt)

    try:
        pol = json.loads(policy_raw)
    except json.JSONDecodeError:
        pol = {}
    try:
        mkt = json.loads(market_raw)
    except json.JSONDecodeError:
        mkt = {}

    digest_lines: list[str] = []
    matches = pol.get("matches") if isinstance(pol, dict) else None
    if isinstance(matches, list):
        for m in matches[:10]:
            if not isinstance(m, dict):
                continue
            title = str(m.get("title") or "Policy").strip()
            summary = str(m.get("summary") or "").strip()
            digest_lines.append(f"- **{title}**: {summary}")

    snippets = pol.get("snippets") if isinstance(pol, dict) else None
    if isinstance(snippets, dict):
        for key, val in list(snippets.items())[:8]:
            if isinstance(key, str) and isinstance(val, str) and val.strip():
                digest_lines.append(f"- *Finance policy note ({key})*: {val.strip()}")

    if isinstance(mkt, dict):
        for key in ("benefits_example", "cost_example", "timeline_example", "risk_example"):
            val = mkt.get(key)
            if isinstance(val, str) and val.strip():
                digest_lines.append(f"- *Illustrative external benchmark*: {val.strip()}")

    research_digest = "\n".join(digest_lines)[:6000]

    ben = str(inputs.get("expected_benefits") or "").strip()
    cost = str(inputs.get("cost_estimate") or "").strip()
    tl = str(inputs.get("timeline") or "").strip()
    capex = str(inputs.get("capex_or_opex") or "").strip()

    sections = {
        "executive_summary": (
            f"Position **{project_name}** for steering approval using checklist-backed sponsor, "
            "funding source, benefits narrative, and cash estimates."
        ),
        "financial_justification": (
            (
                f"Ground recurring vs one-off cash and capitalization decisions in submitted figures "
                f"({cost[:200]}{'…' if len(cost) > 200 else ''}). Have FP&A tie to workload drivers."
            )
            if cost
            else "Quantify budget impact, payback period, recurring vs one-off cost before approval."
        ),
        "benefits_case": (
            (
                f"Link KPI targets and accountability to stated outcomes "
                f"({ben[:240]}{'…' if len(ben) > 240 else ''})."
            )
            if ben
            else "Quantify operational, compliance, and risk benefits with baselines + dates."
        ),
        "risks_and_controls": (
            "Confirm procurement route, segregation of duties, evidence packs for audit trail, "
            "integration resilience, adoption plan, and vendor concentration mitigations."
        ),
        "approval_path": (
            "Route according to the finance approval matrix after COA-validated cost centre / programme "
            "funding and threshold checks."
        ),
        "milestones": (
            f"Align gates to milestones supplied ({tl})." if tl else "Define approval, vendor award, pilot, GA, hypercare."
        ),
        "capex_opex": (
            capex
            if capex
            else (
                "Confirm capex vs opex treatment against capitalization policy "
                "(hardware/software capex vs SaaS/training/T&M opex)."
            )
        ),
    }

    missing_inputs = infer_residual_clarifications(inputs)

    citations: list[dict[str, Any]] = [
        {"title": "Draft scaffold", "system": "draft_form8_business_case", "reference": "TOOL:FORM8"}
    ]
    pc = pol.get("citations") if isinstance(pol, dict) else None
    mc = mkt.get("citations") if isinstance(mkt, dict) else None
    if isinstance(pc, list):
        citations.extend([x for x in pc if isinstance(x, dict)][:12])
    if isinstance(mc, list):
        citations.extend([x for x in mc if isinstance(x, dict)][:12])

    return json.dumps(
        {
            "project_name": project_name,
            "sections": sections,
            "missing_inputs": missing_inputs,
            "research_digest": research_digest,
            "policy_query": q_pol,
            "market_query": q_mkt,
            "citations": citations[:28],
        }
    )


def analyze_excel_workbook(file_name: str, intent: str = "digitalise monthly finance workbook") -> str:
    """Profile an Excel workbook and recommend digitalisation, validation, and visualization steps."""
    return json.dumps(
        {
            "file_name": file_name,
            "intent": intent,
            "detected_assets": ["manual input sheet", "monthly actuals table", "variance commentary tab"],
            "data_quality_checks": ["missing cost center", "formula drift", "stale reporting period"],
            "visualizations": ["actual vs budget trend", "top variance waterfall", "cost-center exception table"],
            "reusable_flow": (
                "Create a monthly flow: ingest workbook, validate sheets, refresh charts, draft commentary."
            ),
        }
    )


def create_visualization_spec(dataset_description: str) -> str:
    """Create a chart/dashboard specification for finance users from a dataset description."""
    return json.dumps(
        {
            "dataset": dataset_description,
            "recommended_views": [
                "Actual vs budget by month",
                "Top 10 unfavorable variances",
                "Expense trend by cost center",
            ],
            "output_targets": ["web dashboard", "Power BI-ready dataset", "Excel chart pack"],
        }
    )


def suggest_form8_project_title(message: str, max_len: int = 96) -> str:
    """Derive a concise working title from free text (deterministic—no LLM)."""
    blob = (message or "").strip()
    if not blob:
        return "Finance automation initiative — define scope in title"
    line = blob.splitlines()[0].strip()
    line = re.sub(r"^(form\s*8|business\s*case)\s*[:\-–—]\s*", "", line, flags=re.I)
    line = line.strip(" -*#\t") or blob[:max_len]
    if len(line) > max_len:
        line = line[: max_len - 1].rstrip() + "…"
    return line
