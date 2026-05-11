# HKT Finance DeepAgent

Starter implementation for a finance copilot using:

- React frontend for non-technical finance users
- FastAPI backend
- LangChain `deepagents` orchestration
- Redis for sessions and saved reusable flows
- Podman-compatible `compose.yaml`

The first version is intentionally copilot-style: read approved context, explain work, draft outputs, and require human review before anything is submitted or changed.

## Capabilities

- Chat with the finance DeepAgent
- See visible agent steps and review checkpoints
- Draft Form 8 / business-case workflows
- Prepare ERP/AP/procurement lookup flows through a read-only connector pattern
- Upload Excel workbooks for profiling, digitalisation recommendations, and visualization ideas
- Save and rerun reusable monthly flows

## Run With Podman

```bash
cp .env.example .env
podman compose up --build
```

Open:

- Frontend: `http://localhost:8080`
- Backend health: `http://localhost:8000/health`

## Debug tests (pytest)

These tests exercise provider error parsing and live-LLM fallback **without calling Poe/OpenAI**:

```bash
podman compose build backend
podman compose run --rm --no-deps backend pytest tests/test_debug_agent.py -v
```

Local (Python ≥ 3.11 recommended):

```bash
cd backend
pip install -r requirements-dev.txt
pytest tests/test_debug_agent.py -v
```

By default, `ENABLE_LIVE_AGENT=false`, so the backend uses deterministic mock responses while the product flow is developed.

## Run Locally For Development

Start Redis:

```bash
podman run --rm -p 6379:6379 docker.io/library/redis:7-alpine
```

Backend:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

## Enable Live LangChain DeepAgents

Set these in `.env` or container environment:

```bash
ENABLE_LIVE_AGENT=true
DEEPAGENT_MODEL=openai:gpt-5.4
OPENAI_API_KEY=...
```

The backend currently wires these finance tools into DeepAgents:

- `search_finance_policy`
- `lookup_erp_record`
- `draft_form8_business_case`
- `analyze_excel_workbook`
- `create_visualization_spec`

Replace the sample tool implementations in `backend/app/tools.py` with real HKT policy search, ERP, AP, procurement, BI, and document connectors.

## Suggested Next Build Steps

1. Add authentication and role-based access control.
2. Replace mock finance tools with real read-only connector implementations.
3. Add streaming agent execution events so the frontend updates step-by-step in real time.
4. Store workflow definitions in Postgres once flow sharing and versioning become production requirements.
5. Add LangSmith tracing and evaluation for finance-answer quality.
