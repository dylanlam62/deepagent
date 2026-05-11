import json
from typing import Any


def search_finance_policy(query: str) -> str:
    """Search HKT finance policies, SOPs, approval matrices, and month-end guidance."""
    return json.dumps(
        {
            "matches": [
                {
                    "title": "Finance Approval Matrix",
                    "reference": "FIN-APPROVAL-MATRIX:2026",
                    "summary": "Approval threshold and reviewer requirements depend on spend type, cost center, and budget status.",
                },
                {
                    "title": "Month-End Closing SOP",
                    "reference": "FIN-MEC-SOP:AP-ACCRUALS",
                    "summary": "Accrual, variance, and AP reconciliation packs require source evidence and finance manager review.",
                },
            ],
            "query": query,
        }
    )


def lookup_erp_record(system: str, object_type: str, identifier: str) -> str:
    """Read a finance object from an approved ERP, AP, procurement, or BI source."""
    return json.dumps(
        {
            "system": system,
            "object_type": object_type,
            "identifier": identifier,
            "status": "sample-read-only-result",
            "fields": {
                "vendor": "Sample Vendor Limited",
                "cost_center": "FIN-001",
                "amount": 125000,
                "currency": "HKD",
                "approval_status": "Pending finance manager review",
            },
            "source_reference": f"{system}:{object_type}:{identifier}",
        }
    )


def draft_form8_business_case(inputs_json: str) -> str:
    """Draft a Form 8 or business-case package from finance user inputs and retrieved source data."""
    inputs: dict[str, Any] = json.loads(inputs_json or "{}")
    project_name = inputs.get("project_name", "Untitled finance initiative")
    return json.dumps(
        {
            "project_name": project_name,
            "sections": {
                "executive_summary": f"Draft business case for {project_name}, pending finance owner validation.",
                "financial_justification": "Quantify budget impact, payback period, recurring cost, and one-off cost before approval.",
                "risks_and_controls": "Confirm procurement route, approval threshold, data sensitivity, and implementation dependency risks.",
                "approval_path": "Route according to the finance approval matrix after budget and cost-center validation.",
            },
            "missing_inputs": ["budget_owner", "benefit_assumptions", "target_approval_date"],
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
            "reusable_flow": "Create a monthly flow: ingest workbook, validate sheets, refresh charts, draft commentary.",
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
