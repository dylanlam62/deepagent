"""Tests for lane resolution — hints, structured inputs, and keyword routing."""

from app.schemas import ChatRequest, ChatTurn, Form8InputPayload
from app.workflow_inference import infer_workspace_profile_key


def test_hint_overrides_message_keywords() -> None:
    req = ChatRequest(
        message="Create a Form 8 business case.",
        workflow_profile_key="excel",
    )
    assert infer_workspace_profile_key(req) == "excel"


def test_form8_inputs_substantive_prefers_form8_lane() -> None:
    req = ChatRequest(
        message="Continue after checklist.",
        form8_inputs=Form8InputPayload(project_name="Automation hub", sponsor_dept="Finance Ops"),
    )
    assert infer_workspace_profile_key(req) == "form8"


def test_keyword_routing_from_history_and_message() -> None:
    req = ChatRequest(
        message="Anything else?",
        conversation_history=[
            ChatTurn(role="user", content="Please audit our ERP invoice backlog."),
        ],
    )
    assert infer_workspace_profile_key(req) == "erp"


def test_defaults_to_general() -> None:
    req = ChatRequest(message="Hello")
    assert infer_workspace_profile_key(req) == "general"
