from contextlib import asynccontextmanager
from io import BytesIO
import json

from fastapi import BackgroundTasks, Body, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from openpyxl import load_workbook
from starlette.responses import StreamingResponse

from app.agent import FinanceDeepAgent
from app.config import get_settings
from app.schemas import (
    ChatRequest,
    ChatResponse,
    ChatTurn,
    ExcelProfile,
    FlowDefinition,
    RunFlowRequest,
    SaveFlowRequest,
    WorkspaceProfilesBundle,
)
from app.session_store import SessionStore


settings = get_settings()


def _turn_records_to_chat_history(turns: list[dict]) -> list[ChatTurn]:
    """Rebuild OpenAI-style history from persisted session turns."""

    hist: list[ChatTurn] = []
    for turn in turns:
        req = turn.get("request") or {}
        res = turn.get("response") or {}
        um = req.get("message")
        if isinstance(um, str) and um.strip():
            hist.append(ChatTurn(role="user", content=um))
        aa = res.get("answer")
        if isinstance(aa, str) and aa.strip():
            hist.append(ChatTurn(role="assistant", content=aa))
    return hist


async def _hydrate_conversation(store: SessionStore, request: ChatRequest) -> ChatRequest:
    sid = request.session_id
    if not sid:
        return request
    if request.conversation_history:
        return request
    turns = await store.list_turns(sid)
    hist = _turn_records_to_chat_history(turns)
    if not hist:
        return request
    return request.model_copy(update={"conversation_history": hist})


def _format_sse(payload: dict) -> bytes:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")


def _chat_sse_response(request: ChatRequest, background_tasks: BackgroundTasks) -> StreamingResponse:
    completion: dict[str, object | None] = {}

    def event_iter():
        for event in app.state.agent.stream_turn(request):
            env = event.get("envelope")
            if isinstance(env, dict) and env.get("type") == "chat_complete":
                payload = event.get("payload") or {}
                boxed = payload.get("chat_response")
                if boxed is not None:
                    completion["chat_response"] = boxed
            yield _format_sse(event)

    async def persist_turn() -> None:
        boxed = completion.get("chat_response")
        if isinstance(boxed, dict):
            validated = ChatResponse.model_validate(boxed)
            await app.state.store.append_turn(request, validated)

    background_tasks.add_task(persist_turn)

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(event_iter(), media_type="text/event-stream", headers=headers)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.agent = FinanceDeepAgent(settings)
    app.state.store = SessionStore(settings)
    yield
    await app.state.store.close()


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


async def _hydrated_chat_request(store: SessionStore, request: ChatRequest) -> ChatRequest:
    conv = await _hydrate_conversation(store, request)
    ws = await store.resolve_workspace_settings(conv)
    return conv.model_copy(update={"workspace_settings": ws})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name}


@app.post(f"{settings.api_prefix}/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    req = await _hydrated_chat_request(app.state.store, request)
    response = app.state.agent.invoke(req)
    await app.state.store.append_turn(req, response)
    return response


@app.post(f"{settings.api_prefix}/chat/stream")
async def chat_stream(request: ChatRequest, background_tasks: BackgroundTasks) -> StreamingResponse:
    req = await _hydrated_chat_request(app.state.store, request)
    return _chat_sse_response(req, background_tasks)


@app.get(f"{settings.api_prefix}/flows", response_model=list[FlowDefinition])
async def list_flows() -> list[FlowDefinition]:
    return await app.state.store.list_flows()


@app.post(f"{settings.api_prefix}/flows", response_model=FlowDefinition)
async def save_flow(request: SaveFlowRequest) -> FlowDefinition:
    return await app.state.store.save_flow(request)


@app.get(f"{settings.api_prefix}/settings/workspace/profiles", response_model=WorkspaceProfilesBundle)
async def read_workspace_profiles() -> WorkspaceProfilesBundle:
    return await app.state.store.get_workspace_profiles()


@app.put(f"{settings.api_prefix}/settings/workspace/profiles", response_model=WorkspaceProfilesBundle)
async def write_workspace_profiles(body: WorkspaceProfilesBundle) -> WorkspaceProfilesBundle:
    return await app.state.store.save_workspace_profiles(body)


@app.post(f"{settings.api_prefix}/flows/{{flow_id}}/run", response_model=ChatResponse)
async def run_flow(flow_id: str, run_request: RunFlowRequest | None = Body(default=None)) -> ChatResponse:
    flow = await app.state.store.get_flow(flow_id)
    if flow is None:
        raise HTTPException(status_code=404, detail="Flow not found")

    request = ChatRequest(
        message=flow.prompt_template,
        flow_id=flow.id,
        llm_config=run_request.llm_config if run_request else None,
        form8_inputs=run_request.form8_inputs if run_request else None,
        output_format=run_request.output_format if run_request else "markdown",
    )
    req = await _hydrated_chat_request(app.state.store, request)
    response = app.state.agent.invoke(req)
    await app.state.store.append_turn(req, response)
    return response


@app.post(f"{settings.api_prefix}/flows/{{flow_id}}/stream")
async def run_flow_stream(
    flow_id: str,
    background_tasks: BackgroundTasks,
    run_request: RunFlowRequest | None = Body(default=None),
) -> StreamingResponse:
    flow = await app.state.store.get_flow(flow_id)
    if flow is None:
        raise HTTPException(status_code=404, detail="Flow not found")

    prompt_request = ChatRequest(
        message=flow.prompt_template,
        flow_id=flow.id,
        llm_config=run_request.llm_config if run_request else None,
        form8_inputs=run_request.form8_inputs if run_request else None,
        output_format=run_request.output_format if run_request else "markdown",
    )
    req = await _hydrated_chat_request(app.state.store, prompt_request)
    return _chat_sse_response(req, background_tasks)


@app.post(f"{settings.api_prefix}/excel/profile", response_model=ExcelProfile)
async def profile_excel(file: UploadFile = File(...)) -> ExcelProfile:
    content = await file.read()
    workbook = load_workbook(BytesIO(content), read_only=True, data_only=False)
    sheets = []

    for worksheet in workbook.worksheets:
        sheets.append(
            {
                "name": worksheet.title,
                "max_row": worksheet.max_row,
                "max_column": worksheet.max_column,
                "has_tables": bool(worksheet.tables),
            }
        )

    return ExcelProfile(
        file_name=file.filename or "uploaded.xlsx",
        sheets=sheets,
        recommendations=[
            "Confirm business owner and reporting month before transformation.",
            "Convert recurring manual ranges into structured tables.",
            "Add validation checks for missing cost centers, stale dates, and formula drift.",
        ],
        visualization_ideas=[
            "Actual vs budget trend",
            "Top unfavorable variances",
            "Cost-center exception dashboard",
        ],
    )
