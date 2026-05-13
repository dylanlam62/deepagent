"""
Debug-oriented tests for LLM fallback and provider error parsing.

Run locally (needs Python ≥ 3.11 for this project):

    cd backend && pip install -r requirements-dev.txt && pytest tests/test_debug_agent.py -v

Recommended (matches production):

    podman compose build backend
    podman compose run --rm --no-deps backend pytest tests/test_debug_agent.py -v

No live Poe/OpenAI calls; Redis is not required for these tests.
"""

from typing import Any
from unittest.mock import MagicMock

import pytest

from app.agent import FinanceDeepAgent
from app.config import Settings
from app.schemas import ChatRequest, ChatResponse, ChatTurn, Form8InputPayload, LlmConfig


class FakeLegacyResponse:
    """Shape similar to SDK responses that expose .json()."""

    def __init__(self, payload: dict[str, Any] | None) -> None:
        self._payload = payload or {}

    def json(self) -> dict[str, Any]:
        return self._payload


class FakeOpenAICompatError(Exception):
    """Enough surface area for FinanceDeepAgent._extract_provider_detail."""

    def __init__(
        self,
        *,
        status_code: int = 400,
        body: dict[str, Any] | str | None = None,
        response_payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(self.__class__.__name__)
        self.status_code = status_code
        self.body = body
        self.response: FakeLegacyResponse | None = None
        if response_payload is not None:
            self.response = FakeLegacyResponse(response_payload)


@pytest.fixture
def agent(debug_settings: Settings) -> FinanceDeepAgent:
    return FinanceDeepAgent(debug_settings)


def test_extract_detail_from_nested_error_body(agent: FinanceDeepAgent) -> None:
    exc = FakeOpenAICompatError(
        status_code=400,
        body={"error": {"message": "Model not found", "type": "invalid_request_error"}},
    )
    text = agent._extract_provider_detail(exc)
    assert "Model not found" in text
    assert "invalid_request_error" in text


def test_extract_detail_from_body_json_string(agent: FinanceDeepAgent) -> None:
    exc = FakeOpenAICompatError(
        status_code=429,
        body='{"error": {"message": "quota exceeded"}}',
    )
    collected = agent._extract_provider_detail(exc)
    assert "quota exceeded" in collected.lower()


def test_extract_detail_follows_exception_chain(agent: FinanceDeepAgent) -> None:
    inner = FakeOpenAICompatError(
        body={"error": {"message": "inner provider message"}},
    )
    wrapper = RuntimeError("outer noise")
    wrapper.__cause__ = inner

    text = agent._extract_provider_detail(wrapper)
    assert "inner provider message" in text


def test_safe_error_message_prefers_provider_text_over_class_name(agent: FinanceDeepAgent) -> None:
    exc = FakeOpenAICompatError(
        status_code=400,
        body={"error": {"message": "unsupported parameter for this model"}},
    )
    summary = agent._safe_error_message(exc)
    assert "unsupported parameter" in summary


def test_live_agent_invoke_falls_back_on_mocked_failure(agent: FinanceDeepAgent, debug_settings: Settings) -> None:
    """Simulate LangChain/DeepAgents failing at invoke() — API must not 500."""

    fake = MagicMock()
    fake.invoke.side_effect = FakeOpenAICompatError(
        status_code=400,
        body={"error": {"message": "Debug fake provider failure"}},
    )

    agent._agent = fake  # pylint: disable=protected-access

    req = ChatRequest(message="Summarize month-end closing controls for the finance demo")
    out = agent.invoke(req)

    assert out.needs_human_review is True
    assert "demo-safe" in out.answer.lower() or "switched to demo" in out.answer.lower()
    assert "Debug fake provider failure" in out.answer or "failure" in out.answer.lower()
    assert any(s.tool == "demo_fallback" for s in out.steps)
    assert fake.invoke.called


def test_mock_mode_skips_invoke_when_live_disabled(agent: FinanceDeepAgent) -> None:
    """When _agent is None, path is deterministic demo copy."""

    agent._agent = None  # pylint: disable=protected-access
    out = agent.invoke(ChatRequest(message="Explain budget variance for monthly commentary draft."))

    assert (
        "budget" in out.answer.lower()
        or "variance" in out.answer.lower()
        or "budget" in out.steps[0].detail.lower()
        or "variance" in out.steps[0].detail.lower()
    )
    assert len(out.steps) >= 4


def test_live_disabled_via_llm_config_returns_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Per-request disable should mirror ENABLE_LIVE_AGENT=false."""

    graph = MagicMock()

    def _stub_create_agent(self: FinanceDeepAgent, *_a: object, **_kw: object) -> MagicMock:
        return graph

    monkeypatch.setattr(FinanceDeepAgent, "_create_agent", _stub_create_agent)

    live_settings = Settings(
        enable_live_agent=True,
        deepagent_model="openai:any",
        redis_url="redis://127.0.0.1:6379/0",
        openai_api_key="dummy",
        openai_base_url="https://example.invalid/v1",
        cors_origins=["http://localhost:8080"],
    )
    a = FinanceDeepAgent(live_settings)
    assert a._agent is graph  # pylint: disable=protected-access

    out = a.invoke(
        ChatRequest(
            message="ERP invoice check",
            llm_config=LlmConfig(
                enable_live_agent=False,
            ),
        ),
    )

    graph.invoke.assert_not_called()
    assert "erp" in out.answer.lower() or "finance" in out.answer.lower()


def test_stream_turn_emits_chat_complete_with_valid_chat_response(agent: FinanceDeepAgent) -> None:
    agent._agent = None  # pylint: disable=protected-access
    events = list(agent.stream_turn(ChatRequest(message="Form 8 business case sanity check")))
    types_in_order = [e["envelope"]["type"] for e in events]
    assert "chat_complete" in types_in_order

    chat_complete_evt = next(e for e in events if e["envelope"]["type"] == "chat_complete")
    payload = chat_complete_evt.get("payload") or {}
    boxed = payload.get("chat_response")
    assert isinstance(boxed, dict)
    validated = ChatResponse.model_validate(boxed)
    assert validated.session_id
    assert validated.answer.strip()



def test_langchain_messages_includes_prior_turns(agent: FinanceDeepAgent) -> None:
    req = ChatRequest(
        message="Second turn",
        conversation_history=[
            ChatTurn(role="user", content="Hello"),
            ChatTurn(role="assistant", content="Hi"),
        ],
    )
    msgs = agent._langchain_messages(req)
    assert len(msgs) == 3
    assert msgs[0]["role"] == "user" and msgs[0]["content"] == "Hello"
    assert msgs[-1]["content"] == "Second turn"


FORM8_MULTILINE_TEMPLATE_USER_MESSAGE = """Create a Form 8 business case for a new finance automation project.

Project / initiative name:
Customer Support AI Automation Rollout

Sponsor department / budget owner:
Customer Experience (CX) Department – VP of Customer Operations

Cost centre or funding source:
CC-4821 – Digital Transformation Program

Capex vs Opex (if applicable):
Opex (SaaS subscription and implementation services)

Expected benefits or outcomes:

Reduce inbound support tickets by 25% within 12 months
Decrease average response time from 18 hours to under 2 hours
Annual labor cost savings of approximately $320,000

Estimated cost or range (with currency):
$185,000 total Year 1 cost (USD)

Target milestones / approval timing:
Finance approval: July 2026

Risks, controls, or key dependencies:
Risk of low user adoption → Mitigation: structured training

Other context for Finance review:
Project aligns with FY2026 strategic objective to digitize customer operations.
"""


def test_form8_multiline_template_parses_required_fields(agent: FinanceDeepAgent) -> None:
    """Regression: checklist-style labels with values on the following lines must satisfy Form 8 gates."""

    req = ChatRequest(message=FORM8_MULTILINE_TEMPLATE_USER_MESSAGE)
    effective = agent._effective_form8_inputs(req)
    assert effective is not None
    assert agent._form8_inputs_ready(effective, req)
    assert effective.project_name == "Customer Support AI Automation Rollout"
    assert "CX" in (effective.sponsor_dept or "")
    assert "CC-4821" in (effective.cost_center or "")
    assert "25%" in (effective.expected_benefits or "")
    assert (effective.cost_estimate or "") and "185" in (effective.cost_estimate or "").replace(",", "")


def test_form8_multiline_template_skips_hitl_in_mock_mode(agent: FinanceDeepAgent) -> None:
    agent._agent = None  # pylint: disable=protected-access
    out = agent.invoke(ChatRequest(message=FORM8_MULTILINE_TEMPLATE_USER_MESSAGE))
    assert out.pending_hitl is False
    assert "Form 8" in out.answer or "Package outline" in out.answer


def test_form8_follow_up_without_form8_keyword_completes_demo(agent: FinanceDeepAgent) -> None:
    agent._agent = None  # pylint: disable=protected-access
    hist = [
        ChatTurn(role="user", content="Form 8 business case for Mac AI rollout"),
        ChatTurn(role="assistant", content="Tell me sponsor, cost centre, benefits, estimate."),
    ]
    follow = ChatRequest(
        message=(
            "Project name: Finance AI Mac rollout\n"
            "Sponsor: Alice Chan — CFO Office\n"
            "Cost centre: FIN-7700\n"
            "Benefits: shorter close\n"
            "Cost estimate: HKD 1.9M\n"
        ),
        conversation_history=hist,
    )
    out = agent.invoke(follow)
    assert out.pending_hitl is False
    assert "Form 8" in out.answer


def test_effective_form8_merges_cost_from_follow_up_line(agent: FinanceDeepAgent) -> None:
    r = ChatRequest(
        message="Estimated cost: HKD 425k",
        form8_inputs=Form8InputPayload(
            project_name="Ledger sync",
            sponsor_dept="FIN",
            cost_center="990",
            expected_benefits="Fewer journals",
        ),
    )
    eff = agent._effective_form8_inputs(r)
    assert eff is not None and "425" in (eff.cost_estimate or "")


def test_normalize_openai_model_adds_prefix(agent: FinanceDeepAgent) -> None:
    assert agent._normalize_openai_model("gemma-4-31b-n") == "openai:gemma-4-31b-n"
    assert agent._normalize_openai_model("openai:custom") == "openai:custom"


def test_form8_hitl_spec_includes_guidance_and_placeholders() -> None:
    """Checklist fields ship concrete examples so users know what “good” looks like."""

    fields = FinanceDeepAgent._form8_hitl_spec()
    by_id = {f.field_id: f for f in fields}
    required_ids = (
        "project_name",
        "sponsor_dept",
        "cost_center",
        "expected_benefits",
        "cost_estimate",
    )
    for fid in required_ids:
        spec = by_id[fid]
        assert spec.hint and len(spec.hint) >= 80, fid
        assert spec.placeholder and len(spec.placeholder.strip()) >= 8, fid
        assert "\n" in spec.hint or "•" in spec.hint, fid


def test_form8_hitl_when_inputs_missing(agent: FinanceDeepAgent) -> None:
    agent._agent = None  # pylint: disable=protected-access
    out = agent.invoke(ChatRequest(message="Draft a Form 8 business case for cloud migration"))
    assert out.pending_hitl is True
    assert out.hitl_fields
    assert any(f.field_id == "project_name" for f in out.hitl_fields)
    assert "Still needed before drafting" in out.answer
    assert out.hitl_suggestions_disclaimer
    benefits = next(f for f in out.hitl_fields if f.field_id == "expected_benefits")
    assert benefits.suggested_value and len(benefits.suggestion_sources) >= 1


def test_form8_hitl_exposes_all_required_field_ids(agent: FinanceDeepAgent) -> None:
    agent._agent = None  # pylint: disable=protected-access
    out = agent.invoke(ChatRequest(message="I need a business case"))
    required_ids = {
        "project_name",
        "sponsor_dept",
        "cost_center",
        "expected_benefits",
        "cost_estimate",
    }
    assert required_ids <= {f.field_id for f in out.hitl_fields}


def test_form8_partial_follow_up_triggers_hitl(agent: FinanceDeepAgent) -> None:
    """After Form 8 intent in-thread, sending only project + sponsor must still open the checklist."""

    agent._agent = MagicMock()
    hist = [
        ChatTurn(role="user", content="Form 8 business case for data lake"),
        ChatTurn(role="assistant", content="Share sponsor, funding, benefits, cost."),
    ]
    req = ChatRequest(
        message="Project name: Lakehouse\nSponsor: CIO Office\n",
        conversation_history=hist,
    )
    out = agent.invoke(req)
    assert out.pending_hitl is True
    agent._agent.invoke.assert_not_called()  # type: ignore[union-attr]
    assert "Still needed before drafting" in out.answer
    assert "cost" in out.answer.lower()


def test_form8_live_invoke_blocked_until_required_fields(agent: FinanceDeepAgent) -> None:
    fake = MagicMock()
    agent._agent = fake  # pylint: disable=protected-access
    out = agent.invoke(ChatRequest(message="Prepare a business case for SOC 2 tooling"))
    assert out.pending_hitl is True
    fake.invoke.assert_not_called()


def test_form8_live_invoke_proceeds_when_template_complete(agent: FinanceDeepAgent) -> None:
    class AIMsg:
        content = "## Model Form 8 outline (stub)"

    fake = MagicMock()
    fake.invoke.return_value = {"messages": [AIMsg()]}
    agent._agent = fake  # pylint: disable=protected-access
    out = agent.invoke(ChatRequest(message=FORM8_MULTILINE_TEMPLATE_USER_MESSAGE))
    assert out.pending_hitl is False
    assert "Model Form 8 outline" in out.answer
    fake.invoke.assert_called_once()
    call_kw = fake.invoke.call_args[0][0]
    user_blob = call_kw["messages"][-1]["content"]
    assert "Structured Form 8 checklist inputs" in user_blob
    assert "Customer Support AI Automation Rollout" in user_blob


def test_non_form8_live_still_calls_llm(agent: FinanceDeepAgent) -> None:
    class AIMsg:
        content = "Look up INV-99 in the AP sandbox."

    fake = MagicMock()
    fake.invoke.return_value = {"messages": [AIMsg()]}
    agent._agent = fake  # pylint: disable=protected-access
    out = agent.invoke(ChatRequest(message="Lookup invoice INV-99 in ERP"))
    assert out.pending_hitl is False
    fake.invoke.assert_called_once()
    assert "INV-99" in out.answer or "sandbox" in out.answer.lower()


def test_form8_langchain_messages_prefix_when_checklist_ready(agent: FinanceDeepAgent) -> None:
    inp = Form8InputPayload(
        project_name="Widget",
        sponsor_dept="Operations Control",
        cost_center="CC-1",
        expected_benefits="Speed up reporting cycle by two business days",
        cost_estimate="USD 50k",
    )
    req = ChatRequest(message="Form 8 — polish wording only.", form8_inputs=inp)
    msgs = agent._langchain_messages(req)
    body = msgs[-1]["content"]
    assert "Structured Form 8 checklist inputs" in body
    assert "polish wording" in body.lower()
    assert "Widget" in body


def test_form8_stream_live_mode_emits_hitl_when_incomplete(agent: FinanceDeepAgent) -> None:
    fake = MagicMock()
    agent._agent = fake  # pylint: disable=protected-access
    events = list(agent.stream_turn(ChatRequest(message="Form 8 for warehouse robots")))
    types_in_order = [e["envelope"]["type"] for e in events]
    assert "hitl_request" in types_in_order
    fake.invoke.assert_not_called()
    chat_done = next(e for e in events if e["envelope"]["type"] == "chat_complete")
    boxed = (chat_done.get("payload") or {}).get("chat_response") or {}
    assert boxed.get("pending_hitl") is True


def test_form8_placeholder_cost_estimate_keeps_hitl(agent: FinanceDeepAgent) -> None:
    agent._agent = None  # pylint: disable=protected-access
    msg = (
        "Form 8 business case\n\n"
        "Project name: Ledger bots\n"
        "Sponsor: Group Finance\n"
        "Cost centre: FIN-900\n"
        "Benefits: Fewer manual postings during close\n"
        "Cost estimate: TBD\n"
    )
    out = agent.invoke(ChatRequest(message=msg))
    assert out.pending_hitl is True
    assert "Still needed before drafting" in out.answer
    assert "cost" in out.answer.lower()


def test_form8_vague_cost_without_signal_keeps_hitl(agent: FinanceDeepAgent) -> None:
    agent._agent = None  # pylint: disable=protected-access
    inp = Form8InputPayload(
        project_name="Alpha",
        sponsor_dept="CFO Office",
        cost_center="CC-1",
        expected_benefits="Automation reduces manual handling effort company-wide",
        cost_estimate="expensive",
    )
    assert agent._form8_missing_required_fields(inp, ChatRequest(message="Form 8 draft please")) == [
        "cost_estimate"
    ]
    out = agent.invoke(ChatRequest(message="Form 8 draft please", form8_inputs=inp))
    assert out.pending_hitl is True


def test_form8_benefits_too_short_keeps_hitl(agent: FinanceDeepAgent) -> None:
    inp = Form8InputPayload(
        project_name="Alpha rollout",
        sponsor_dept="CFO Office",
        cost_center="CC-1",
        expected_benefits="save time",
        cost_estimate="USD 90k",
    )
    assert "expected_benefits" in agent._form8_missing_required_fields(
        inp, ChatRequest(message="Form 8 draft please")
    )


def test_form8_substantive_required_payload_is_ready(agent: FinanceDeepAgent) -> None:
    inp = Form8InputPayload(
        project_name="Alpha rollout",
        sponsor_dept="CFO Office",
        cost_center="CC-1",
        expected_benefits="Automation reduces close cycle time and rework",
        cost_estimate="USD 90k",
    )
    f8_req = ChatRequest(message="Form 8 draft")
    assert agent._form8_inputs_ready(inp, f8_req)
    assert agent._form8_missing_required_fields(inp, f8_req) == []


def test_form8_missing_required_fields_helper(agent: FinanceDeepAgent) -> None:
    partial = Form8InputPayload(
        project_name="Only title",
        sponsor_dept=None,
        cost_center="",
        expected_benefits="   ",
        cost_estimate=None,
    )
    missing = agent._form8_missing_required_fields(partial, ChatRequest(message="Form 8"))
    assert "sponsor_dept" in missing
    assert "cost_center" in missing
    assert "expected_benefits" in missing
    assert "cost_estimate" in missing
    assert "project_name" not in missing


def test_form8_completes_with_structured_answer_and_optional_html(agent: FinanceDeepAgent) -> None:
    agent._agent = None  # pylint: disable=protected-access
    from app.schemas import Form8InputPayload

    inp = Form8InputPayload(
        project_name="Cloud GL migration",
        sponsor_dept="Group Finance Systems",
        cost_center="FIN-991",
        capex_or_opex="Capex",
        expected_benefits="Fewer manual journals and faster close",
        cost_estimate="HKD 1.8M – 2.4M",
        timeline="FY27 Q1 rollout",
        risks_and_controls="Data cutover regression",
        additional_context=None,
    )
    out_md = agent.invoke(ChatRequest(message="Form 8 for cloud migration", form8_inputs=inp))
    assert out_md.pending_hitl is False
    assert "### Package outline" in out_md.answer or "Form 8" in out_md.answer
    assert out_md.output_artifact is None

    out_html = agent.invoke(
        ChatRequest(message="Form 8 for cloud migration", form8_inputs=inp, output_format="html"),
    )
    assert out_html.output_artifact is not None
    assert out_html.output_artifact.mime_type.startswith("text/html")
    assert out_html.output_artifact.filename.endswith(".html")
