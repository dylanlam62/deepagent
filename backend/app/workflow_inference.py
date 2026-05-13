"""Infer finance workspace lane from chat payloads — mirrors frontend ``inferWorkflowKind`` heuristics."""

import re
from typing import TYPE_CHECKING

from app.schemas import WORKSPACE_PROFILE_KEYS, WorkspaceProfileKey

if TYPE_CHECKING:
    from app.schemas import ChatRequest

_FORM8_RX = re.compile(r"\bform\s*8\b|business\s*case|hitl_form8")
_EXCEL_RX = re.compile(r"excel|spreadsheet|workbook|\.xlsx|digitalis")
_ERP_RX = re.compile(r"\berp\b|invoice|payment|procurement|vendor|\bap\b")
_REPORT_RX = re.compile(r"variance|commentary|budget line|management commentary")


def infer_workspace_profile_key(request: "ChatRequest") -> WorkspaceProfileKey:
    hinted = request.workflow_profile_key
    if hinted is not None and hinted in WORKSPACE_PROFILE_KEYS:
        return hinted

    if request.form8_inputs:
        filled = sum(
            1
            for v in request.form8_inputs.model_dump(exclude_none=True).values()
            if isinstance(v, str) and len(v.strip()) > 2
        )
        if filled >= 2:
            return "form8"

    parts: list[str] = []
    for turn in request.conversation_history:
        parts.append(turn.content or "")
    parts.append(request.message or "")
    blob = " ".join(parts).lower()

    if _FORM8_RX.search(blob):
        return "form8"
    if _EXCEL_RX.search(blob):
        return "excel"
    if _ERP_RX.search(blob):
        return "erp"
    if _REPORT_RX.search(blob):
        return "reporting"
    return "general"
