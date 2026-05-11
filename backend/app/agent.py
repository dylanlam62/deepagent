import json
import os
import re
import time
from collections.abc import Iterator
from uuid import uuid4

from app.config import Settings
from app.schemas import (
    AgentStep,
    ChatRequest,
    ChatResponse,
    Form8InputPayload,
    HitlInputField,
    LlmConfig,
    OutputArtifact,
    SourceRef,
)
from app.artifacts import base64_payload, build_form8_docx_bytes, build_form8_html_document
from app.stream_events import AgentStreamEnvelope, AgentStreamEvent, AgentStreamPayload
from app.tools import (
    analyze_excel_workbook,
    create_visualization_spec,
    draft_form8_business_case,
    lookup_erp_record,
    search_finance_policy,
)


SYSTEM_PROMPT = """
You are HKT Finance DeepAgent, a copilot for non-technical finance users.

Operate as a controlled copilot:
- Explain work in visible steps.
- Use approved finance tools before answering factual questions.
- Cite policy, ERP, Excel, or document sources when available.
- Draft outputs for human review; never claim to submit, approve, post, or pay.
- Ask for missing business inputs instead of inventing them; for Form 8 / business cases, insist on sponsor, funding, benefits, cost, timeline before drafting.
- Maintain multi-turn context: respond in the conversation thread, acknowledge prior user answers, and ask follow-up questions when information is incomplete.
- Treat Form 8, business cases, ERP lookups, Excel digitalisation, and visualization as governed finance workflows.
"""


class FinanceDeepAgent:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._agent = None

        if settings.enable_live_agent:
            try:
                self._agent = self._create_agent(
                    model=settings.deepagent_model,
                    api_key=settings.openai_api_key,
                    base_url=settings.openai_base_url,
                )
            except Exception:
                self._agent = None

    def _langchain_messages(self, request: ChatRequest) -> list[dict[str, str]]:
        msgs: list[dict[str, str]] = []
        for turn in request.conversation_history:
            text = turn.content.strip()
            if text:
                msgs.append({"role": turn.role, "content": turn.content})
        cur = request.message.strip()
        if cur:
            msgs.append({"role": "user", "content": cur})
        return msgs

    def _is_form8_case(self, request: ChatRequest) -> bool:
        if self._is_form8_intent(request.message):
            return True
        return any(
            self._is_form8_intent(t.content)
            for t in request.conversation_history
            if t.role == "user"
        )

    def _gather_user_text_for_parsing(self, request: ChatRequest) -> str:
        chunks: list[str] = []
        for turn in request.conversation_history:
            if turn.role == "user" and turn.content.strip():
                chunks.append(turn.content.strip())
        if request.message.strip():
            chunks.append(request.message.strip())
        return "\n".join(chunks)

    def _parse_form8_answer_lines(self, text: str) -> dict[str, str]:
        """Best-effort extraction from free-form chat answers (bullet lists / numbered prompts)."""

        allowed = frozenset(Form8InputPayload.model_fields)
        collected: dict[str, str] = {}

        numbered = re.compile(r"^\s*\d+[\).\]]\s*")
        bullets = re.compile(r"^[\s*\-•]+\s*")

        def scrape_line(raw: str) -> str | None:
            s = bullets.sub("", raw)
            s = numbered.sub("", s).strip()
            s = re.sub(r"^\*\*([^*]+)\*\*", r"\1", s).strip()
            return s if s else None

        kv_patterns: list[tuple[str, re.Pattern[str]]] = [
            ("project_name", re.compile(r"(?i)^(project|initiative)\s*(?:name)?\s*[:\.#\)]\s*(.+)")),
            ("sponsor_dept", re.compile(r"(?i)^(requestor|sponsor).*?[:\.#\)]\s*(.+)")),
            ("cost_center", re.compile(r"(?i)^(cost\s*cent(?:er|re)|bu|business\s*unit|funding)\s*[:\.#\)]\s*(.+)")),
            ("expected_benefits", re.compile(r"(?i)^(benefits?|expected\s*bene\w+|outcomes?)\s*[:\.#\)]\s*(.+)")),
            ("cost_estimate", re.compile(r"(?i)^(cost\s*estimate|estimate|budget|investment)(\s*range)?\s*[:\.#\)]\s*(.+)")),
            ("timeline", re.compile(r"(?i)^(timeline|milestones?|target\s*(?:date)?|approval)\s*[:\.#\)]\s*(.+)")),
            ("risks_and_controls", re.compile(r"(?i)^(risk|controls?|dependencies?)\s*[:\.#\)]\s*(.+)")),
            ("capex_or_opex", re.compile(r"(?i)^(capex|opex|capex\s*vs\s*opex)\s*[:\.#\)]\s*(.+)")),
        ]

        blob_lines = []
        for line in text.replace("\r", "").split("\n"):
            sc = scrape_line(line)
            if sc:
                blob_lines.append(sc)
        blob_text = "\n".join(blob_lines)

        for line in blob_text.split("\n"):
            for field_id, pat in kv_patterns:
                if field_id in collected:
                    continue
                m = pat.match(line.strip())
                if not m:
                    continue
                value = (m.groups()[-1]).strip().strip("\"'")
                value = value.rstrip(".").strip()
                if len(value) > 1 and field_id in allowed:
                    collected[field_id] = value

        fuzzy = [
            ("project_name", r"(?i)(?:project|initiative).*?(?:name)?\s+[:\.]+\s*(.+)"),
            ("sponsor_dept", r"(?i)(?:sponsor|requestor).*?[:\.]+\s*(.+)"),
            ("cost_center", r"(?i)(?:cost\s*(?:center|centre)|\bbu\b|funding).*[:\.]+\s*(.+)"),
            ("expected_benefits", r"(?i)benefits?.*?[:\.]+\s*(.+)"),
            ("cost_estimate", r"(?i)(?:estimated?\s*cost|cost\s*estimate|budget).*[:\.]+\s*(.+)"),
        ]
        for fid, rx in fuzzy:
            if fid in collected:
                continue
            m = re.search(rx, blob_text)
            if m and fid in allowed:
                collected[fid] = m.group(1).strip()

        return collected

    def _effective_form8_inputs(self, request: ChatRequest) -> Form8InputPayload | None:
        blob = self._gather_user_text_for_parsing(request)
        parsed = self._parse_form8_answer_lines(blob) if blob.strip() else {}
        base: dict[str, str | None] = {}
        if request.form8_inputs:
            for k, v in request.form8_inputs.model_dump().items():
                if isinstance(v, str) and v.strip():
                    base[k] = v.strip()
                else:
                    base[k] = None
        for k, val in parsed.items():
            prev = base.get(k)
            if prev is None or (isinstance(prev, str) and not prev.strip()):
                base[k] = val

        prune = {
            kk: vv
            for kk, vv in base.items()
            if vv is not None and isinstance(vv, str) and vv.strip()
        }
        if not prune:
            return None
        try:
            return Form8InputPayload.model_validate(prune)
        except Exception:
            fallback = {}
            for k in Form8InputPayload.model_fields:
                raw = prune.get(k)
                if isinstance(raw, str) and raw.strip():
                    fallback[k] = raw.strip()
            return Form8InputPayload.model_validate(fallback) if fallback else None

    def invoke(self, request: ChatRequest) -> ChatResponse:
        session_id = request.session_id or str(uuid4())
        agent = self._agent

        if request.llm_config is not None:
            agent = self._agent_from_request(request.llm_config)

        effective = self._effective_form8_inputs(request)
        enriched = (
            request.model_copy(update={"form8_inputs": effective})
            if effective is not None
            else request
        )

        if agent is None:
            if self._is_form8_case(request) and not self._form8_inputs_ready(effective):
                return self._form8_hitl_response(session_id, request)
            response = self._mock_response(session_id, enriched)
            return self._apply_output_format(response, request.output_format)

        try:
            result = agent.invoke({"messages": self._langchain_messages(request)})
            answer = self._extract_answer(result)
        except Exception as exc:
            fallback = self._live_agent_error_response(session_id, request, exc)
            return self._apply_output_format(fallback, request.output_format)

        steps = self._default_steps(request.message)
        response = ChatResponse(
            session_id=session_id,
            answer=answer,
            steps=steps,
            sources=self._default_sources(request.message),
            suggested_actions=self._suggested_actions(request.message),
            needs_human_review=True,
        )

        return self._apply_output_format(response, request.output_format)

    @staticmethod
    def _is_form8_intent(raw: str) -> bool:
        m = raw.lower()
        return "form 8" in m or "business case" in m

    @staticmethod
    def _form8_hitl_prompt_text() -> str:
        return (
            "Before generating a Form 8 / business-case package, I need structured inputs from Finance. "
            "Please fill the checklist in the UI, **or reply in chat** using clear labels "
            "(Project / Sponsor / Cost centre / Benefits / Cost estimate)—the same session carries context. "
        )

    @classmethod
    def _form8_hitl_spec(cls) -> list[HitlInputField]:
        return [
            HitlInputField(
                field_id="project_name",
                label="Project / initiative name",
                hint="Short working title for the proposal",
                required=True,
            ),
            HitlInputField(
                field_id="sponsor_dept",
                label="Sponsor department / budget owner",
                required=True,
            ),
            HitlInputField(
                field_id="cost_center",
                label="Cost centre or funding source",
                required=True,
            ),
            HitlInputField(
                field_id="capex_or_opex",
                label="Capex vs Opex (if applicable)",
                hint="One line is enough",
                required=False,
            ),
            HitlInputField(
                field_id="expected_benefits",
                label="Expected benefits or outcomes",
                required=True,
            ),
            HitlInputField(
                field_id="cost_estimate",
                label="Estimated cost or range (with currency)",
                required=True,
            ),
            HitlInputField(
                field_id="timeline",
                label="Target milestones / approval timing",
                required=False,
            ),
            HitlInputField(
                field_id="risks_and_controls",
                label="Risks, controls, or key dependencies",
                required=False,
            ),
            HitlInputField(
                field_id="additional_context",
                label="Other context for Finance review",
                required=False,
            ),
        ]

    def _form8_inputs_ready(self, payload: Form8InputPayload | None) -> bool:
        if payload is None:
            return False
        data = payload.model_dump()
        for fid in (
            "project_name",
            "sponsor_dept",
            "cost_center",
            "expected_benefits",
            "cost_estimate",
        ):
            val = data.get(fid)
            if not isinstance(val, str) or not val.strip():
                return False
        return True

    def _form8_hitl_response(self, session_id: str, request: ChatRequest) -> ChatResponse:
        prompt_text = self._form8_hitl_prompt_text()
        return ChatResponse(
            session_id=session_id,
            answer=(
                "I paused drafting because Form 8 / business-case workflows need factual inputs from you. "
                + prompt_text
            ),
            steps=[
                AgentStep(
                    title="Human checkpoint: structured Form 8 inputs",
                    detail="AutoGPT-style gate—complete the checklist so the governed draft can cite real sponsors, funding, benefits, and cost signals.",
                    status="needs_review",
                    tool="hitl_form8",
                ),
                AgentStep(
                    title="Produce review-ready artefact",
                    detail="Once inputs arrive, DeepAgent routes policy retrieval, drafts the package, and applies your HTML or Word export choice.",
                    status="pending",
                    tool="form8_drafting",
                ),
            ],
            sources=self._default_sources(request.message),
            suggested_actions=[
                "Reply in chat with labelled answers, use the checklist panel, or both",
                "Pick HTML or Word in Output format before sending, if you need a file",
                "Save as a reusable monthly flow after review",
            ],
            needs_human_review=True,
            pending_hitl=True,
            hitl_prompt=prompt_text,
            hitl_fields=self._form8_hitl_spec(),
        )

    def _compose_form8_demo_answer(self, request: ChatRequest, tool_json: str) -> str:
        lines: list[str] = [
            "## Form 8 / business case draft (demo)",
            "",
            "Structured inputs you provided (review for accuracy before any approval route):",
            "",
        ]
        if request.form8_inputs:
            for key, val in request.form8_inputs.model_dump(exclude_none=True).items():
                if isinstance(val, str) and val.strip():
                    label = key.replace("_", " ").title()
                    lines.append(f"- **{label}:** {val.strip()}")
        lines.extend(["", "### Package outline (governed tool)", ""])
        try:
            parsed = json.loads(tool_json)
            if isinstance(parsed, dict):
                sections = parsed.get("sections")
                if isinstance(sections, dict):
                    for title, body in sections.items():
                        if isinstance(body, str):
                            lines.append(f"- **{title.replace('_', ' ').title()}:** {body}")
                missing = parsed.get("missing_inputs")
                if isinstance(missing, list) and missing:
                    lines.append("")
                    lines.append(
                        "**Still clarify with the business:** "
                        + ", ".join(str(x) for x in missing[:6])
                        + ("…" if len(missing) > 6 else "")
                    )
        except json.JSONDecodeError:
            lines.append(self._truncate_tool_text(tool_json, 800))
        lines.extend(
            [
                "",
                "This content is draft-only for human review. Do not submit as an approved Form 8 until "
                "Finance validates numbers, approvals, and system records.",
            ],
        )
        return "\n".join(lines)

    def _apply_output_format(self, response: ChatResponse, fmt: str) -> ChatResponse:
        if getattr(response, "pending_hitl", False) or fmt == "markdown":
            return response
        if fmt not in {"html", "docx"}:
            return response
        body = response.answer or ""
        title = "Form 8 / business case draft"
        if fmt == "html":
            html_doc = build_form8_html_document(title, body)
            response.output_artifact = OutputArtifact(
                filename="form8-draft.html",
                mime_type="text/html; charset=utf-8",
                content_base64=base64_payload(html_doc.encode("utf-8")),
            )
        else:
            docx_bytes = build_form8_docx_bytes(title, body)
            response.output_artifact = OutputArtifact(
                filename="form8-draft.docx",
                mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                content_base64=base64_payload(docx_bytes),
            )
        return response

    def stream_turn(self, request: ChatRequest) -> Iterator[dict]:
        """AutoGPT-style visibility: SSE JSON lines consumed by `/api/chat/stream`."""
        run_id = str(uuid4())
        session_id = request.session_id or str(uuid4())
        counter = [0]

        yield self._stream_emit(
            counter,
            run_id,
            "run_start",
            {
                "title": "Finance DeepAgent run",
                "detail": (request.message or "")[:560],
            },
        )

        agent_runnable = self._agent
        if request.llm_config is not None:
            agent_runnable = self._agent_from_request(request.llm_config)

        if agent_runnable is None:
            yield from self._stream_demo_mode(session_id, request, run_id, counter)
            return

        yield from self._stream_live_mode(session_id, request, run_id, counter, agent_runnable)

    def _stream_emit(
        self,
        counter: list[int],
        run_id: str,
        event_type: str,
        payload_fields: dict | None,
    ) -> dict:
        seq = counter[0]
        counter[0] += 1
        cleaned = {k: v for k, v in (payload_fields or {}).items() if v is not None}
        payload = AgentStreamPayload(**cleaned) if cleaned else None
        envelope = AgentStreamEnvelope(
            v=1,
            type=event_type,  # type: ignore[arg-type]
            run_id=run_id,
            ts_ms=int(time.time() * 1000),
            seq=seq,
        )
        return AgentStreamEvent(envelope=envelope, payload=payload).model_dump(mode="json")

    def _stream_intent_label_for_request(self, request: ChatRequest) -> str:
        if self._is_form8_case(request):
            tail = request.message.strip() or "continuing earlier Form 8 request"
            if len(tail) > 260:
                tail = tail[:260] + "…"
            return f"Form 8 / business-case thread — latest user message: {tail}"
        return self._stream_intent_label(request.message)

    def _stream_demo_mode(
        self, session_id: str, request: ChatRequest, run_id: str, counter: list[int]
    ) -> Iterator[dict]:
        msg = request.message
        effective = self._effective_form8_inputs(request)
        enriched = (
            request.model_copy(update={"form8_inputs": effective})
            if effective is not None
            else request
        )

        yield self._stream_emit(
            counter,
            run_id,
            "intent",
            {"title": "Finance intent", "detail": self._stream_intent_label_for_request(request)},
        )

        if self._is_form8_case(request) and not self._form8_inputs_ready(effective):
            yield self._stream_emit(
                counter,
                run_id,
                "planner",
                {
                    "title": "Human-in-the-loop gate",
                    "detail": "Form 8 drafts need structured finance inputs—reply in chat, use the checklist, or both.",
                },
            )
            specs = self._form8_hitl_spec()
            hp = self._form8_hitl_prompt_text()
            yield self._stream_emit(
                counter,
                run_id,
                "hitl_request",
                {
                    "title": "Provide Form 8 case details",
                    "detail": hp[:520],
                    "hitl_prompt": hp,
                    "hitl_fields": [s.model_dump(mode="json") for s in specs],
                },
            )
            hitl_resp = self._form8_hitl_response(session_id, request)
            yield self._stream_emit(
                counter,
                run_id,
                "chat_complete",
                {"chat_response": hitl_resp.model_dump(mode="json")},
            )
            yield self._stream_emit(
                counter,
                run_id,
                "run_end",
                {"title": "Waiting on inputs", "detail": "Send another message with your answers (same session)."},
            )
            return

        yield self._stream_emit(
            counter,
            run_id,
            "planner",
            {
                "title": "Plan",
                "detail": "Using governed demo tools (live LLM disabled or unavailable).",
            },
        )

        if self._is_form8_case(request) and self._form8_inputs_ready(effective):
            yield self._stream_emit(
                counter,
                run_id,
                "hitl_resolve",
                {
                    "title": "Structured inputs received",
                    "detail": "Checklist satisfied; continuing with policy retrieval and Form 8 drafting tools.",
                },
            )

        for tool_name, args_preview, result_summary in self._mock_finance_tool_trace(enriched):
            yield self._stream_emit(
                counter,
                run_id,
                "tool_call",
                {
                    "title": f"Call {tool_name}",
                    "detail": "Allowlisted finance tool",
                    "tool_name": tool_name,
                    "tool_args_summary": args_preview,
                },
            )
            yield self._stream_emit(
                counter,
                run_id,
                "tool_result",
                {
                    "title": f"{tool_name} output",
                    "tool_name": tool_name,
                    "tool_result_summary": result_summary,
                },
            )

        response = self._mock_response(session_id, enriched)
        response = self._apply_output_format(response, request.output_format)
        yield self._stream_emit(
            counter,
            run_id,
            "assistant_final",
            {
                "title": "Draft for review",
                "detail": response.answer[:8000],
                "citations": [s.model_dump() for s in response.sources],
            },
        )
        yield self._stream_emit(
            counter,
            run_id,
            "chat_complete",
            {"chat_response": response.model_dump(mode="json")},
        )
        yield self._stream_emit(
            counter,
            run_id,
            "run_end",
            {"title": "Run complete", "detail": "Human review checkpoint."},
        )

    def _stream_intent_label(self, msg: str) -> str:
        m = msg.lower()
        if "form 8" in m or "business case" in m:
            return "Classified as Form 8 / business-case workflow."
        if "excel" in m or "spreadsheet" in m or "visual" in m:
            return "Classified as Excel digitalisation / reporting workflow."
        if "erp" in m or "invoice" in m or "payment" in m:
            return "Classified as ERP / AP / procurement lookup workflow."
        return "General finance copilot routing (policy, reporting, approvals)."

    def _truncate_tool_text(self, text: str, limit: int = 380) -> str:
        collapsed = text.replace("\n", " ").strip()
        if len(collapsed) <= limit:
            return collapsed
        return collapsed[: limit - 1] + "…"

    def _mock_finance_tool_trace(self, request: ChatRequest) -> list[tuple[str, dict[str, object], str]]:
        m = request.message.lower()
        rows: list[tuple[str, dict[str, object], str]] = []
        if self._is_form8_case(request):
            preview: dict[str, object] = {}
            if request.form8_inputs:
                preview = {
                    k: v
                    for k, v in request.form8_inputs.model_dump(exclude_none=True).items()
                    if isinstance(v, str) and v.strip()
                }
            inputs_json = json.dumps(preview) if preview else "{}"
            rows.append(
                (
                    "search_finance_policy",
                    {"query": "Form 8 business case approvals"},
                    self._truncate_tool_text(search_finance_policy("Form 8 business case approvals")),
                ),
            )
            rows.append(
                (
                    "draft_form8_business_case",
                    {"inputs_preview": preview or {"note": "structured fields attached"}},
                    self._truncate_tool_text(draft_form8_business_case(inputs_json)),
                ),
            )
            return rows
        if "excel" in m or "spreadsheet" in m or "visual" in m:
            rows.append(
                (
                    "analyze_excel_workbook",
                    {"file_name": "user_workbook.xlsx"},
                    self._truncate_tool_text(analyze_excel_workbook("user_workbook.xlsx")),
                ),
            )
            rows.append(
                (
                    "create_visualization_spec",
                    {"dataset_description": msg[:220]},
                    self._truncate_tool_text(create_visualization_spec(msg[:220])),
                ),
            )
            return rows
        if "erp" in m or "invoice" in m or "payment" in m:
            rows.append(
                (
                    "lookup_erp_record",
                    {"system": "ERP_SAMPLE", "object_type": "invoice", "identifier": "INV-UNKNOWN"},
                    self._truncate_tool_text(
                        lookup_erp_record("ERP_SAMPLE", "invoice", "INV-UNKNOWN")
                    ),
                ),
            )
            return rows

        q = msg[:220] if msg else "finance policy routing"
        rows.append(
            (
                "search_finance_policy",
                {"query": q},
                self._truncate_tool_text(search_finance_policy(q)),
            ),
        )
        return rows

    def _stream_live_mode(
        self,
        session_id: str,
        request: ChatRequest,
        run_id: str,
        counter: list[int],
        agent_runnable: object,
    ) -> Iterator[dict]:
        yield self._stream_emit(
            counter,
            run_id,
            "intent",
            {"title": "Finance intent", "detail": self._stream_intent_label_for_request(request)},
        )
        n_hist = len(request.conversation_history)
        planner_detail = (
            "LangGraph stream with replayed conversation from this session "
            f"({n_hist // 2} prior user/assistant turns)."
            if n_hist
            else "Streaming LangGraph / DeepAgents execution with visible checkpoints."
        )
        yield self._stream_emit(
            counter,
            run_id,
            "planner",
            {
                "title": "Planning",
                "detail": planner_detail,
            },
        )

        input_payload = {"messages": self._langchain_messages(request)}
        final_state: object | None = None

        try:
            stream_fn = getattr(agent_runnable, "stream", None)
            if callable(stream_fn):
                try:
                    chunks = stream_fn(input_payload, stream_mode="values")
                except TypeError:
                    chunks = stream_fn(input_payload)
                except Exception:
                    chunks = ()

                chunk_index = 0
                try:
                    for chunk in chunks:
                        final_state = chunk
                        chunk_index += 1
                        detail = self._stream_graph_chunk_preview(chunk, chunk_index)
                        yield self._stream_emit(
                            counter,
                            run_id,
                            "planner",
                            {
                                "title": f"Graph update #{chunk_index}",
                                "detail": detail,
                            },
                        )
                except Exception as stream_exc:
                    yield self._stream_emit(
                        counter,
                        run_id,
                        "error",
                        {
                            "error_code": type(stream_exc).__name__,
                            "error_message": self._safe_error_message(stream_exc),
                        },
                    )

            if final_state is None:
                final_state = agent_runnable.invoke(input_payload)

            answer = self._extract_answer(final_state)
            response = ChatResponse(
                session_id=session_id,
                answer=answer,
                steps=self._default_steps(request.message),
                sources=self._default_sources(request.message),
                suggested_actions=self._suggested_actions(request.message),
                needs_human_review=True,
            )
            response = self._apply_output_format(response, request.output_format)
            yield self._stream_emit(
                counter,
                run_id,
                "assistant_final",
                {"title": "Model output", "detail": answer[:8000]},
            )
            yield self._stream_emit(
                counter,
                run_id,
                "chat_complete",
                {"chat_response": response.model_dump(mode="json")},
            )
            yield self._stream_emit(
                counter,
                run_id,
                "run_end",
                {"title": "Run complete", "detail": "Review before using in production workflows."},
            )
        except Exception as exc:
            fallback = self._live_agent_error_response(session_id, request, exc)
            fallback = self._apply_output_format(fallback, request.output_format)
            yield self._stream_emit(
                counter,
                run_id,
                "error",
                {"error_code": type(exc).__name__, "error_message": self._safe_error_message(exc)},
            )
            yield self._stream_emit(
                counter,
                run_id,
                "assistant_final",
                {"title": "Demo fallback answer", "detail": fallback.answer[:8000]},
            )
            yield self._stream_emit(
                counter,
                run_id,
                "chat_complete",
                {"chat_response": fallback.model_dump(mode="json")},
            )
            yield self._stream_emit(
                counter,
                run_id,
                "run_end",
                {"title": "Run complete", "detail": "Live model unavailable; demo mode responded."},
            )

    def _stream_graph_chunk_preview(self, chunk: object, index: int) -> str:
        if isinstance(chunk, dict):
            msgs = chunk.get("messages")
            if isinstance(msgs, list) and msgs:
                return self._stream_message_digest(msgs[-1], index)
            keys = ", ".join(str(k) for k in chunk.keys())
            return f"State keys: {keys[:320]}"

        return f"Chunk {index}: {type(chunk).__name__}"

    def _stream_message_digest(self, message_obj: object, index: int) -> str:
        content = getattr(message_obj, "content", None)
        if isinstance(message_obj, dict):
            content = message_obj.get("content", content)

        preview = ""
        if isinstance(content, str):
            preview = content.strip()
        elif isinstance(content, list):
            pieces: list[str] = []
            for block in content:
                if isinstance(block, dict):
                    text = block.get("text")
                    if isinstance(text, str):
                        pieces.append(text)
                elif hasattr(block, "text"):
                    text_piece = getattr(block, "text", None)
                    if isinstance(text_piece, str):
                        pieces.append(text_piece)
            preview = " ".join(pieces)

        preview = preview.replace("\n", " ").strip()
        if not preview:
            return f"Message update #{index}"

        digest = preview[:2800]
        if len(preview) > 2800:
            digest += "…"
        return digest

    def _agent_from_request(self, llm_config: LlmConfig):
        if not llm_config.enable_live_agent:
            return None

        model = llm_config.model or self.settings.deepagent_model
        api_key = llm_config.api_key or self.settings.openai_api_key
        base_url = llm_config.base_url or self.settings.openai_base_url

        try:
            return self._create_agent(model=model, api_key=api_key, base_url=base_url)
        except Exception:
            return None

    def _create_agent(self, model: str, api_key: str | None, base_url: str | None):
        from deepagents import create_deep_agent

        if api_key:
            os.environ["OPENAI_API_KEY"] = api_key
        if base_url:
            os.environ["OPENAI_BASE_URL"] = base_url

        return create_deep_agent(
            model=self._normalize_openai_model(model),
            tools=[
                search_finance_policy,
                lookup_erp_record,
                draft_form8_business_case,
                analyze_excel_workbook,
                create_visualization_spec,
            ],
            system_prompt=SYSTEM_PROMPT,
        )

    def _normalize_openai_model(self, model: str) -> str:
        if ":" in model:
            return model
        return f"openai:{model}"

    def _live_agent_error_response(
        self, session_id: str, request: ChatRequest, exc: Exception
    ) -> ChatResponse:
        effective = self._effective_form8_inputs(request)
        enriched = (
            request.model_copy(update={"form8_inputs": effective})
            if effective is not None
            else request
        )
        response = self._mock_response(session_id, enriched)
        response.answer = (
            "The live LLM endpoint could not complete this request, so I switched to demo-safe "
            "workflow mode. The product flow is still available: visible steps, Form 8/business-case "
            "drafting, Excel digitalisation, ERP connector planning, and reusable monthly flows. "
            f"Backend note: {self._safe_error_message(exc)}"
        )
        provider_hint = self._provider_error_hint(exc)
        response.steps = [
            AgentStep(
                title="Call live LangChain DeepAgent",
                detail="The backend attempted to use the configured live model endpoint."
                + (f" Detail: {provider_hint}" if provider_hint else ""),
                status="blocked",
                tool=self._request_model_name(request),
            ),
            AgentStep(
                title="Fallback to demo workflow mode",
                detail="The request was handled without failing the API so the frontend demo can continue.",
                status="completed",
                tool="demo_fallback",
            ),
            *response.steps,
        ]
        response.suggested_actions = self._fallback_suggestions(exc, response.suggested_actions)
        return response

    def _request_model_name(self, request: ChatRequest) -> str:
        if request.llm_config and request.llm_config.model:
            return self._normalize_openai_model(request.llm_config.model)
        return self.settings.deepagent_model

    def _mock_response(self, session_id: str, request: ChatRequest) -> ChatResponse:
        message = request.message.lower()
        steps = self._default_steps(request.message)

        if self._is_form8_case(request):
            payload: dict[str, object] = {}
            if request.form8_inputs:
                payload = {
                    k: v
                    for k, v in request.form8_inputs.model_dump(exclude_none=True).items()
                    if isinstance(v, str) and v.strip()
                }
            tool_raw = draft_form8_business_case(json.dumps(payload))
            answer = self._compose_form8_demo_answer(request, tool_raw)
        elif "excel" in message or "spreadsheet" in message or "visual" in message:
            answer = (
                "I can digitalise the workbook by profiling sheets, detecting manual inputs and formulas, "
                "checking data quality, suggesting structured tables, and drafting visualizations such as "
                "actual-vs-budget trends, variance waterfalls, and exception tables."
            )
        elif "erp" in message or "invoice" in message or "payment" in message:
            answer = (
                "I can use read-only ERP/AP/procurement connectors to retrieve permitted finance records, "
                "summarize the status, cite the source system, and draft the next action for human review."
            )
        else:
            answer = (
                "I can route this finance request through policy search, approved system lookup, Excel analysis, "
                "or a reusable monthly workflow. Tell me the task, period, entity, and desired output format."
            )

        return ChatResponse(
            session_id=session_id,
            answer=answer,
            steps=steps,
            sources=self._default_sources(request.message),
            suggested_actions=self._suggested_actions(request.message),
            needs_human_review=True,
        )

    def _default_steps(self, message: str) -> list[AgentStep]:
        return [
            AgentStep(
                title="Understand finance intent",
                detail=f"Classify the user request and identify whether it is policy, Form 8, Excel, ERP, or reporting work: {message}",
                status="completed",
            ),
            AgentStep(
                title="Select approved tools",
                detail="Choose governed read-only tools and identify any human-review checkpoints.",
                status="completed",
                tool="tool_router",
            ),
            AgentStep(
                title="Gather trusted context",
                detail="Retrieve policy, ERP, Excel, BI, or document context that the user is permitted to access.",
                status="needs_review",
                tool="finance_context",
            ),
            AgentStep(
                title="Draft review-ready output",
                detail="Prepare a cited answer, draft package, visualization spec, or reusable monthly workflow.",
                status="pending",
            ),
        ]

    def _default_sources(self, message: str) -> list[SourceRef]:
        return [
            SourceRef(
                title="Finance Approval Matrix",
                system="finance_policy",
                reference="FIN-APPROVAL-MATRIX:2026",
            ),
            SourceRef(
                title="Read-only Finance Connector",
                system="erp_gateway",
                reference="ERP-GATEWAY:SAMPLE",
            ),
        ]

    def _suggested_actions(self, message: str) -> list[str]:
        return [
            "Fine-tune the current step",
            "Save this as a reusable monthly flow",
            "Export a draft for human review",
        ]

    def _message_body_to_text(self, message_obj: object) -> str | None:
        content = getattr(message_obj, "content", None)
        if isinstance(message_obj, dict):
            content = message_obj.get("content", content)
        if isinstance(content, str) and content.strip():
            return content.strip()
        if isinstance(content, list):
            pieces: list[str] = []
            for block in content:
                if isinstance(block, dict):
                    txt = block.get("text")
                    if isinstance(txt, str):
                        pieces.append(txt)
                elif hasattr(block, "text"):
                    tp = getattr(block, "text", None)
                    if isinstance(tp, str):
                        pieces.append(tp)
            merged = "\n".join(pieces).strip()
            return merged if merged else None
        return None

    def _extract_answer(self, result: object) -> str:
        fallback = (
            "The DeepAgent completed the request. Please review the generated output before using it."
        )
        if not isinstance(result, dict):
            return fallback
        messages = result.get("messages")
        if not isinstance(messages, list) or not messages:
            return fallback

        for msg_obj in reversed(messages):
            type_name = type(msg_obj).__name__.lower()
            if "tool" in type_name:
                continue
            text = self._message_body_to_text(msg_obj)
            if text:
                return text
        return fallback

    def _extract_provider_detail(self, exc: Exception) -> str:
        """Parse OpenAI/Poe-compatible errors. str(exc) is often useless; body may be str, dict, or empty."""
        status = getattr(exc, "status_code", None)
        collected: list[str] = []

        def push(text: str) -> None:
            text = text.replace("\n", " ").strip()
            if text and text not in collected:
                collected.append(text)

        def ingest_payload(obj: object) -> None:
            if obj is None:
                return
            payload = obj
            if isinstance(obj, (bytes, bytearray)):
                try:
                    payload = obj.decode("utf-8")
                except Exception:
                    return
            if isinstance(payload, str):
                s = payload.strip()
                if not s:
                    return
                if s.startswith("{"):
                    try:
                        payload = json.loads(s)
                    except json.JSONDecodeError:
                        push(s[:800])
                        return
                else:
                    push(s[:800])
                    return
            if not isinstance(payload, dict):
                return
            err = payload.get("error")
            if isinstance(err, dict):
                for key in ("message", "type", "code"):
                    val = err.get(key)
                    if val is not None and str(val).strip():
                        push(str(val))
            elif isinstance(err, str) and err.strip():
                push(err)
            elif isinstance(payload.get("message"), str):
                push(payload["message"])

        # Walk wrapping exceptions (LangChain/graph often chains the httpx/OpenAI error)
        chain: list[BaseException] = []
        visited: set[int] = set()
        cursor: BaseException | None = exc
        while cursor is not None and len(chain) < 8:
            cid = id(cursor)
            if cid in visited:
                break
            visited.add(cid)
            chain.append(cursor)
            nxt = cursor.__cause__ if cursor.__cause__ is not None else cursor.__context__
            cursor = nxt if isinstance(nxt, BaseException) else None

        for err in chain:
            ingest_payload(getattr(err, "body", None))

            msg = getattr(err, "message", None)
            if isinstance(msg, str) and msg.strip():
                push(msg)

            resp = getattr(err, "response", None)
            if resp is None:
                continue
            for attr_name in ("json", "_content", "text", "body", "content"):
                blob = getattr(resp, attr_name, None)
                if attr_name == "json" and callable(blob):
                    try:
                        ingest_payload(blob())
                    except Exception:
                        pass
                elif isinstance(blob, (bytes, bytearray, str)):
                    ingest_payload(blob)
                elif isinstance(blob, dict):
                    ingest_payload(blob)

            # OpenAI LegacyAPIResponse exposes .parsed or raw
            hp = getattr(resp, "http_response", None)
            if hp is not None:
                try:
                    ingest_payload(getattr(hp, "content", None))
                except Exception:
                    pass

            for arg in getattr(err, "args", ()) or ():
                if isinstance(arg, dict):
                    ingest_payload(arg)
                elif isinstance(arg, str) and len(arg) > 12 and arg != err.__class__.__name__:
                    push(arg)

        text = "; ".join(collected) if collected else ""
        if not text:
            text = str(exc).strip()
        if not text or text in {exc.__class__.__name__, repr(exc)}:
            text = ""

        if status is not None:
            if text:
                if f"HTTP {status}" not in text and str(status) not in text:
                    text = f"{text} (HTTP {status})"
            else:
                text = (
                    f"HTTP {status} — response body could not be parsed "
                    "(enable backend debug logging or try the same call with curl to see JSON)"
                )

        return text

    def _truncate_detail(self, text: str, limit: int = 420) -> str:
        text = text.replace("\n", " ").strip()
        if len(text) <= limit:
            return text
        return text[: limit - 1] + "…"

    def _provider_error_hint(self, exc: Exception) -> str:
        return self._truncate_detail(self._extract_provider_detail(exc), 360)

    def _safe_error_message(self, exc: Exception) -> str:
        detail = self._extract_provider_detail(exc)
        lower = detail.lower()

        if "quota" in lower or "rate limit" in lower or "rate_limit" in lower or "429" in detail:
            return self._truncate_detail(detail) if len(detail) > 20 else "model quota or rate limit reached"
        if "api_key" in lower or "authentication" in lower or "401" in detail or "403" in detail:
            return self._truncate_detail(detail) if len(detail) > 20 else "model authentication failed"
        if "invalid" in lower and "model" in lower:
            return self._truncate_detail(detail)
        if exc.__class__.__name__ in {"BadRequestError", "APIError"} and len(detail) > len(exc.__class__.__name__):
            return self._truncate_detail(detail)
        if detail and detail != exc.__class__.__name__:
            return self._truncate_detail(detail)
        return exc.__class__.__name__

    def _fallback_suggestions(self, exc: Exception, base: list[str]) -> list[str]:
        detail = self._extract_provider_detail(exc).lower()
        extra: list[str] = []
        if "quota" in detail or "rate" in detail:
            extra.append("Wait and retry, or reduce message size if the provider limits input tokens")
        if "model" in detail and ("invalid" in detail or "not found" in detail or "unknown" in detail):
            extra.append("Confirm the model id on Poe (GET /v1/models) matches DEEPAGENT_MODEL")
        if "400" in detail or "bad request" in detail:
            extra.append("Check base URL, model name, and API key for this provider")
        merged = extra + [
            "Retry after the provider quota resets",
            "Switch ENABLE_LIVE_AGENT=false or disable 'Use live LLM' for a stable demo",
        ]
        seen: set[str] = set()
        out: list[str] = []
        for item in merged + base:
            if item not in seen:
                seen.add(item)
                out.append(item)
        return out
