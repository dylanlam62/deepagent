"""Explicit ranking for Form 8 data sourcing integrations.

1. **ERP / COA / sponsor directory** — Authoritative codes, owners, and routing.
2. **Finance policy RAG** — Capex vs opex, approval thresholds, control language.
3. **Market / web benchmarks** — Illustrative benefits bands and TCO ranges only.

Wire systems in this order so identifiers stay ledger-accurate before layering benchmarks.
"""

FORM8_SOURCE_INTEGRATION_PRIORITY: tuple[str, ...] = (
    "erp_coa_and_directory",
    "finance_policy_rag",
    "market_and_web_benchmarks",
)

FORM8_SOURCE_PRIORITY_SUMMARY: str = (
    "Recommended rollout: connect ERP and sponsor directory first for cost centres and "
    "budget owners; finance policy search second for capex/opex and controls; external "
    "market signals last for illustrative benefit and cost ranges (always cited and edited)."
)
