import {
  Bot,
  Download,
  FileSpreadsheet,
  KeyRound,
  Play,
  RotateCcw,
  Save,
  Send,
  Workflow,
} from "lucide-react";
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

import { listFlows, profileExcel, saveFlow, streamChatEvents, streamFlowEvents } from "./api";
import type {
  ChatBubble,
  ChatResponse,
  ExcelProfile,
  FlowDefinition,
  LlmConfig,
  OutputFormat,
} from "./types";
import type { AgentStreamEvent } from "./streamEventTypes";

function triggerDownloadArtifact(filename: string, mime_type: string, content_base64: string) {
  const binary = Uint8Array.from(atob(content_base64), (character) => character.charCodeAt(0));
  const blob = new Blob([binary], { type: mime_type });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  anchor.click();
  URL.revokeObjectURL(url);
}

const starterPrompts = [
  "Create a Form 8 business case for a new finance automation project.",
  "Digitalise this monthly Excel reporting pack and suggest visualizations.",
  "Check invoice payment status from ERP and draft a vendor response.",
  "Explain budget variance and prepare a management commentary draft.",
];

const defaultLlmConfig: LlmConfig = {
  model: "gemma-4-31b-n",
  apiKey: "",
  baseUrl: "https://api.poe.com/v1",
  enableLiveAgent: true,
};

function getInitialLlmConfig(): LlmConfig {
  const storedConfig = window.localStorage.getItem("hkt-finance-llm-config");
  if (!storedConfig) return defaultLlmConfig;

  try {
    return { ...defaultLlmConfig, ...JSON.parse(storedConfig) };
  } catch {
    return defaultLlmConfig;
  }
}

function App() {
  const [message, setMessage] = useState(starterPrompts[0]);
  const [sessionId, setSessionId] = useState<string>();
  const [response, setResponse] = useState<ChatResponse>();
  const [flows, setFlows] = useState<FlowDefinition[]>([]);
  const [excelProfile, setExcelProfile] = useState<ExcelProfile>();
  const [llmConfig, setLlmConfig] = useState<LlmConfig>(getInitialLlmConfig);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>();
  const [streamTimeline, setStreamTimeline] = useState<AgentStreamEvent[]>([]);
  const [outputFormat, setOutputFormat] = useState<OutputFormat>("markdown");
  const [form8Draft, setForm8Draft] = useState<Record<string, string>>({});
  const [chatThread, setChatThread] = useState<ChatBubble[]>([]);
  const replyRef = useRef<HTMLTextAreaElement>(null);

  const activeStepIds = useMemo(
    () => response?.steps.map((step) => step.title.toLowerCase().replaceAll(" ", "-")) ?? [],
    [response],
  );

  useEffect(() => {
    void refreshFlows();
  }, []);

  useEffect(() => {
    window.localStorage.setItem(
      "hkt-finance-llm-config",
      JSON.stringify({ ...llmConfig, apiKey: "" }),
    );
  }, [llmConfig]);

  useEffect(() => {
    if (!loading && replyRef.current) {
      replyRef.current.focus();
    }
  }, [loading]);

  async function refreshFlows() {
    try {
      setFlows(await listFlows());
    } catch {
      setFlows([]);
    }
  }

  function startNewConversation() {
    setSessionId(undefined);
    setChatThread([]);
    setResponse(undefined);
    setStreamTimeline([]);
    setForm8Draft({});
    setError(undefined);
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const userText = message.trim();
    if (!userText) return;

    setLoading(true);
    setError(undefined);
    setStreamTimeline([]);
    setChatThread((prev) => [...prev, { role: "user", content: userText }]);

    try {
      for await (const ev of streamChatEvents({
        message: userText,
        sessionId,
        llmConfig,
        outputFormat,
        form8Inputs: form8Draft,
      })) {
        setStreamTimeline((prev) => [...prev, ev]);
        if (ev.envelope.type === "chat_complete" && ev.payload?.chat_response) {
          const cr = ev.payload.chat_response;
          setResponse(cr);
          setSessionId(cr.session_id);
          setChatThread((prev) => [...prev, { role: "assistant", content: cr.answer }]);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to contact backend");
    } finally {
      setLoading(false);
    }
  }

  async function onSaveFlow() {
    if (!response) return;

    const flowName = window.prompt("Name this reusable finance flow", "Monthly finance workflow");
    if (!flowName) return;

    await saveFlow(flowName, message, activeStepIds);
    await refreshFlows();
  }

  async function onRunFlow(flowId: string) {
    setLoading(true);
    setError(undefined);
    setStreamTimeline([]);

    try {
      for await (const ev of streamFlowEvents({
        flowId,
        llmConfig,
        outputFormat,
        form8Inputs: form8Draft,
      })) {
        setStreamTimeline((prev) => [...prev, ev]);
        if (ev.envelope.type === "chat_complete" && ev.payload?.chat_response) {
          const cr = ev.payload.chat_response;
          setResponse(cr);
          setSessionId(cr.session_id);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to run flow");
    } finally {
      setLoading(false);
    }
  }

  async function onExcelUpload(file?: File) {
    if (!file) return;

    setError(undefined);
    try {
      setExcelProfile(await profileExcel(file));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to profile Excel file");
    }
  }

  return (
    <main className="shell">
      <section className="hero">
        <div>
          <p className="eyebrow">HKT Finance DeepAgent</p>
          <h1>Finance copilot for Form 8, ERP lookups, Excel digitalisation, and monthly flows.</h1>
          <p className="heroText">
            Built for non-technical finance users: clear steps, human review, reusable workflows, and read-only
            connectors first.
          </p>
        </div>
        <div className="statusCard">
          <Bot size={28} />
          <span>LangChain DeepAgents backend</span>
          <strong>{loading ? "Working..." : "Ready for review-led workflows"}</strong>
        </div>
      </section>

      <section className="grid">
        <div className="panel chatPanel">
          <div className="panelHeader chatHeaderRow">
            <div>
              <h2>Talk To DeepAgent</h2>
              <span>Type your reply below (fixed to the bottom of this panel) — scroll up for transcript and drafts</span>
            </div>
            <button type="button" className="ghostBtn" onClick={startNewConversation} disabled={loading}>
              <RotateCcw size={16} />
              New conversation
            </button>
          </div>

          <div className="chatScroll">
            {chatThread.length > 0 && (
              <div className="chatThread" aria-label="Conversation with DeepAgent">
                {chatThread.map((bubble, index) => (
                  <div
                    key={`${bubble.role}-${index}-${bubble.content.slice(0, 24)}`}
                    className={`bubble ${bubble.role}`}
                  >
                    <span className="bubbleRole">{bubble.role === "user" ? "You" : "DeepAgent"}</span>
                    <pre className="bubbleText">{bubble.content}</pre>
                  </div>
                ))}
              </div>
            )}

            <div className="promptButtons">
              {starterPrompts.map((prompt) => (
                <button key={prompt} type="button" onClick={() => setMessage(prompt)}>
                  {prompt}
                </button>
              ))}
            </div>

            <details className="llmDetails">
              <summary className="llmSummary">
                <KeyRound size={18} />
                Advanced LLM connection (click to expand)
              </summary>
              <div className="llmSettings">
                <label>
                  DEEPAGENT_MODEL
                  <input
                    value={llmConfig.model}
                    onChange={(event) => setLlmConfig((current) => ({ ...current, model: event.target.value }))}
                    placeholder="gemma-4-31b-n"
                  />
                </label>
                <label>
                  OPENAI_API_KEY
                  <input
                    type="password"
                    value={llmConfig.apiKey}
                    onChange={(event) => setLlmConfig((current) => ({ ...current, apiKey: event.target.value }))}
                    placeholder="Leave blank to use backend .env"
                    autoComplete="off"
                  />
                </label>
                <label>
                  OPENAI_BASE_URL
                  <input
                    value={llmConfig.baseUrl}
                    onChange={(event) => setLlmConfig((current) => ({ ...current, baseUrl: event.target.value }))}
                    placeholder="https://api.poe.com/v1"
                  />
                </label>
                <label className="checkboxLabel">
                  <input
                    type="checkbox"
                    checked={llmConfig.enableLiveAgent}
                    onChange={(event) =>
                      setLlmConfig((current) => ({ ...current, enableLiveAgent: event.target.checked }))
                    }
                  />
                  Use live LLM when available
                </label>
              </div>
            </details>

            {response?.pending_hitl && response.hitl_fields && response.hitl_fields.length > 0 && (
              <div className="form8Hitl">
                <h3 className="form8HitlTitle">Human checkpoint — Form 8 inputs</h3>
                <p className="form8HitlIntro">
                  {response.hitl_prompt ??
                    "Provide the checklist below, keep the same message or refine it, then Send again."}
                </p>
                {response.hitl_fields.map((field) => (
                  <label key={field.field_id} className="form8Field">
                    <span className="form8Label">
                      {field.label}
                      {field.required ? <em className="req">*</em> : null}
                    </span>
                    {field.hint ? <small className="form8Hint">{field.hint}</small> : null}
                    <input
                      type="text"
                      value={form8Draft[field.field_id] ?? ""}
                      placeholder={field.hint ?? ""}
                      onChange={(event) =>
                        setForm8Draft((current) => ({ ...current, [field.field_id]: event.target.value }))
                      }
                      autoComplete="off"
                    />
                  </label>
                ))}
                <p className="form8Footnote">
                  Or type the same answers in Your reply below, then Send. Pick HTML / Word next to Send for downloads.
                </p>
              </div>
            )}

            {error && <div className="error">{error}</div>}

            {response && (
              <article className="answer">
                <h3>Draft Answer</h3>
                <p>{response.answer}</p>
                {response.output_artifact ? (
                  <div className="artifactRow">
                    <button
                      type="button"
                      onClick={() =>
                        triggerDownloadArtifact(
                          response.output_artifact!.filename,
                          response.output_artifact!.mime_type,
                          response.output_artifact!.content_base64,
                        )
                      }
                    >
                      <Download size={16} />
                      Download {response.output_artifact.filename}
                    </button>
                  </div>
                ) : null}
                <div className="actionRow">
                  <button type="button" onClick={onSaveFlow}>
                    <Save size={16} />
                    Save Flow
                  </button>
                  <button type="button">Fine-tune Current Step</button>
                </div>
              </article>
            )}
          </div>

          <div className="chatComposer">
            {loading ? <div className="composerHint">Receiving stream from backend… Send is locked until finished.</div> : null}
            <form onSubmit={onSubmit} className="chatForm">
              <label className="composerMainLabel">
                Your reply — required fields (#1–#3, etc.)
                <textarea
                  ref={replyRef}
                  value={message}
                  onChange={(event) => setMessage(event.target.value)}
                  placeholder="Example: Budget owner FIN-8811; estimate HKD 95k for 2× Mac mini 16GB/512GB; target approval Feb 2026…"
                  rows={6}
                  readOnly={loading}
                />
              </label>
              <div className="composerActions">
                <label className="inlineFormatLabel">
                  Output format
                  <select
                    value={outputFormat}
                    onChange={(event) => setOutputFormat(event.target.value as OutputFormat)}
                    disabled={loading}
                  >
                    <option value="markdown">Markdown (in-app)</option>
                    <option value="html">HTML file</option>
                    <option value="docx">Word (.docx)</option>
                  </select>
                </label>
                <button type="submit" disabled={loading}>
                  <Send size={18} />
                  {loading ? "Working…" : "Send"}
                </button>
              </div>
            </form>
          </div>
        </div>

        <div className="panel">
          <div className="panelHeader">
            <h2>Visible Agent Steps</h2>
            <span>Human review checkpoints</span>
          </div>
          {streamTimeline.length > 0 && (
            <div className="streamBlock">
              <h3 className="streamHeading">Streaming timeline</h3>
              <ul className="streamTimeline">
                {streamTimeline.map((ev) => (
                  <li key={`${ev.envelope.run_id}-${ev.envelope.seq}`}>
                    <div className="streamMeta">
                      <code>{ev.envelope.type}</code>
                      <span className="streamSeq">#{ev.envelope.seq}</span>
                    </div>
                    {ev.payload?.title ? <strong>{ev.payload.title}</strong> : null}
                    {ev.payload?.detail ? <p>{ev.payload.detail}</p> : null}
                    {ev.payload?.tool_name ? (
                      <small className="streamTool">{ev.payload.tool_name}</small>
                    ) : null}
                    {ev.envelope.type === "error" && ev.payload?.error_message ? (
                      <p className="streamError">{ev.payload.error_message}</p>
                    ) : null}
                    {ev.envelope.type === "hitl_request" && ev.payload?.hitl_prompt ? (
                      <p className="streamHitl">{ev.payload.hitl_prompt}</p>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="steps">
            {(response?.steps ?? []).map((step) => (
              <div key={step.id} className={`step ${step.status}`}>
                <strong>{step.title}</strong>
                <p>{step.detail}</p>
                <small>{step.tool ?? "agent"}</small>
              </div>
            ))}
            {!response && <p className="empty">Send a request to see what the DeepAgent is working on.</p>}
          </div>

          <h3>Sources</h3>
          <div className="sources">
            {(response?.sources ?? []).map((source) => (
              <div key={`${source.system}-${source.reference}`}>
                <strong>{source.title}</strong>
                <span>{source.system}</span>
                <code>{source.reference}</code>
              </div>
            ))}
          </div>
        </div>

        <div className="panel">
          <div className="panelHeader">
            <h2>Reusable Monthly Flows</h2>
            <Workflow size={22} />
          </div>
          <div className="flowList">
            {flows.map((flow) => (
              <div key={flow.id} className="flow">
                <strong>{flow.name}</strong>
                <p>{flow.prompt_template}</p>
                <button type="button" onClick={() => void onRunFlow(flow.id)}>
                  <Play size={14} />
                  Run
                </button>
              </div>
            ))}
            {flows.length === 0 && <p className="empty">Saved flows will appear here after Redis is running.</p>}
          </div>
        </div>

        <div className="panel">
          <div className="panelHeader">
            <h2>Excel Digitalisation</h2>
            <FileSpreadsheet size={22} />
          </div>
          <label className="upload">
            Upload Excel workbook
            <input type="file" accept=".xlsx,.xlsm" onChange={(event) => void onExcelUpload(event.target.files?.[0])} />
          </label>

          {excelProfile && (
            <div className="excelProfile">
              <h3>{excelProfile.file_name}</h3>
              <strong>Sheets</strong>
              <ul>
                {excelProfile.sheets.map((sheet) => (
                  <li key={String(sheet.name)}>
                    {String(sheet.name)}: {String(sheet.max_row)} rows, {String(sheet.max_column)} columns
                  </li>
                ))}
              </ul>
              <strong>Recommendations</strong>
              <ul>
                {excelProfile.recommendations.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
              <strong>Visualization Ideas</strong>
              <ul>
                {excelProfile.visualization_ideas.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </section>
    </main>
  );
}

export default App;
