from app.form8_source_priorities import FORM8_SOURCE_INTEGRATION_PRIORITY, FORM8_SOURCE_PRIORITY_SUMMARY
from app.form8_research import enrich_form8_hitl_fields
from app.agent import FinanceDeepAgent
from app.schemas import Form8InputPayload


def test_source_priority_ordering() -> None:
    assert FORM8_SOURCE_INTEGRATION_PRIORITY[0] == "erp_coa_and_directory"
    assert "policy" in FORM8_SOURCE_INTEGRATION_PRIORITY[1]
    assert "market" in FORM8_SOURCE_INTEGRATION_PRIORITY[2]
    assert len(FORM8_SOURCE_PRIORITY_SUMMARY) > 40


def test_enrich_adds_suggestions_and_sources() -> None:
    base = FinanceDeepAgent._form8_hitl_spec()
    eff = Form8InputPayload(cost_center="FIN-7700")
    fields = enrich_form8_hitl_fields(base, "Form 8: automate vendor onboarding in AP", eff)
    by_id = {f.field_id: f for f in fields}
    assert by_id["project_name"].suggested_value
    assert by_id["cost_center"].suggested_value and "FIN" in by_id["cost_center"].suggested_value
    assert by_id["expected_benefits"].suggestion_sources
    raw_spec = next(f for f in base if f.field_id == "project_name")
    assert raw_spec.suggested_value is None
