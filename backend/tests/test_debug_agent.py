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


def test_form8_hitl_when_inputs_missing(agent: FinanceDeepAgent) -> None:
    agent._agent = None  # pylint: disable=protected-access
    out = agent.invoke(ChatRequest(message="Draft a Form 8 business case for cloud migration"))
    assert out.pending_hitl is True
    assert out.hitl_fields
    assert any(f.field_id == "project_name" for f in out.hitl_fields)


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
