import {
  Download,
  KeyRound,
  Loader2,
  MessageSquare,
  Play,
  RotateCcw,
  Save,
  Send,
  SlidersHorizontal,
} from "lucide-react";
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

import { AgentWorkspaceRail } from "./components/AgentWorkspaceRail";
import { HitlFormDrawer } from "./components/HitlFormDrawer";
import { MissionPipelineBar } from "./components/MissionPipelineBar";
import { WorkspaceSettingsPage } from "./components/WorkspaceSettingsPage";
import { FinanceChatProvider, useFinanceChat } from "./context/FinanceChatContext";
import { starterPromptCatalog, useFinanceChatState } from "./hooks/useFinanceChatState";
import type { ChatResponse } from "./types";
import {
  WORKFLOW_META,
  WORKFLOW_SECTION_ORDER,
  inferWorkflowKind,
} from "./utils/workflowPresentation";
import { defaultWorkspaceSettings } from "./workspaceConstants";

type WorkspaceTabId = "trace" | "plan" | "flows" | "excel";

function phaseFromState(loading: boolean, response: ChatResponse | undefined): {
  key: "ready" | "working" | "input" | "draft";
  title: string;
  hint: string;
} {
  if (loading) {
    return {
      key: "working",
      title: "Working",
      hint: "Processing—numbered steps appear in the Trace tab (workspace panel).",
    };
  }
  if (response?.pending_hitl) {
    return {
      key: "input",
      title: "Needs your input",
      hint: "Human checkpoint is open—use the slide-in form on the chat card.",
    };
  }
  if (response) {
    return {
      key: "draft",
      title: "Draft ready",
      hint: "Review the draft below; detailed plan steps are in the Plan tab.",
    };
  }
  return {
    key: "ready",
    title: "Ready",
    hint: "Pick a tagged workflow starter or type your task. Mission bar tracks each gate.",
  };
}

function AppLayout({ onOpenWorkspaceSettings }: { onOpenWorkspaceSettings: () => void }) {
  const {
    message,
    setMessage,
    response,
    flows,
    excelProfile,
    llmConfig,
    setLlmConfig,
    loading,
    error,
    streamTimeline,
    outputFormat,
    setOutputFormat,
    form8Draft,
    setForm8Draft,
    workspaceProfiles,
    setWorkflowSubmitHint,
    chatThread,
    replyRef,
    startNewConversation,
    onSubmit,
    submitStructuredContinuation,
    onSaveFlow,
    onRunFlow,
    onExcelUpload,
    triggerDownloadArtifact,
  } = useFinanceChat();

  const [workspaceTab, setWorkspaceTab] = useState<WorkspaceTabId>("trace");
  const phase = phaseFromState(loading, response);
  const prevLoadingRef = useRef(false);

  useEffect(() => {
    if (loading && !prevLoadingRef.current) {
      setWorkspaceTab("trace");
    }
    prevLoadingRef.current = loading;
  }, [loading]);

  useEffect(() => {
    if (response?.pending_hitl && (response.hitl_fields?.length ?? 0) > 0) {
      setWorkspaceTab("trace");
    }
  }, [response?.pending_hitl, response?.hitl_fields?.length]);

  const lastUserBubble = useMemo(
    () => [...chatThread].reverse().find((bubble) => bubble.role === "user"),
    [chatThread],
  );
  const objectiveLine = (lastUserBubble?.content ?? message).trim().slice(0, 280);
  const hasUserTurn = chatThread.some((bubble) => bubble.role === "user");
  const workflowKind = inferWorkflowKind(objectiveLine || message, response);
  const showHitlDrawer = Boolean(
    response?.pending_hitl && response.hitl_fields && response.hitl_fields.length > 0,
  );

  const startersGrouped = useMemo(() => {
    const map = new Map<(typeof WORKFLOW_SECTION_ORDER)[number], typeof starterPromptCatalog>();
    for (const item of starterPromptCatalog) {
      const bucket = map.get(item.workflow) ?? [];
      bucket.push(item);
      map.set(item.workflow, bucket);
    }
    return WORKFLOW_SECTION_ORDER.filter((w) => map.has(w)).map((w) => ({
      workflow: w,
      items: map.get(w)!,
    }));
  }, []);

  const starterWorkflowDeck = useMemo(
    () => (
      <div className="starterWorkflowDeck">
        {startersGrouped.map(({ workflow, items }) => (
          <div key={workflow} className="starterWorkflowGroup">
            <div className="starterWorkflowGroupHead">
              <span className={`workflowPill workflowPill--${workflow}`}>{WORKFLOW_META[workflow].tag}</span>
              <span className="starterWorkflowGroupTitle">{WORKFLOW_META[workflow].sectionTitle}</span>
            </div>
            <ul className="starterWorkflowCards" role="list">
              {items.map((item) => (
                <li key={item.prompt}>
                  <button
                    type="button"
                    className="starterWorkflowCard"
                    onClick={() => {
                      setWorkflowSubmitHint(item.workflow);
                      setMessage(item.prompt);
                    }}
                    disabled={loading}
                  >
                    <span className="starterWorkflowCardTitle">{item.title}</span>
                    <span className="starterWorkflowCardPrompt">{item.prompt}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    ),
    [startersGrouped, setMessage, loading],
  );

  const chatScrollAnchorRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    chatScrollAnchorRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [chatThread, response?.answer, response?.pending_hitl, loading, error]);

  return (
    <main className="appShell">
      <header className="appHeader">
        <div className="appHeaderBrand">
          <span className="appHeaderName">DeepAgent</span>
          <span className="appHeaderContext">Finance</span>
          {(hasUserTurn || response) && (
            <span className={`workflowPill workflowPill--header workflowPill--${workflowKind}`}>
              {WORKFLOW_META[workflowKind].tag}
            </span>
          )}
        </div>

        <div
          className="appHeaderPhaseRow"
          title={phase.hint}
          data-phase={phase.key}
          role="status"
          aria-live="polite"
        >
          <span className="appHeaderPhaseBadge">{phase.title}</span>
          <span className="appHeaderPhaseHint">{phase.hint}</span>
        </div>

        <div className="appHeaderActions">
          {loading ? (
            <span className="appHeaderStatus appHeaderStatusBusy">
              <Loader2 size={16} className="chatStatusSpin" aria-hidden />
              Running
            </span>
          ) : (
            <span className="appHeaderStatus">Idle</span>
          )}
          <button type="button" className="btnGhostHeader" onClick={onOpenWorkspaceSettings}>
            <SlidersHorizontal size={16} aria-hidden />
            Workspace settings
          </button>
          <button type="button" className="btnGhostHeader" onClick={startNewConversation} disabled={loading}>
            <RotateCcw size={16} aria-hidden />
            New chat
          </button>
        </div>
      </header>

      <div className="appMain">
        <div className="appPrimary">
          <section className="surfaceCard chatPanel">
            <div className="chatSplitStage">
            <div className="chatSplitWrap">
              <div className="chatScroll chatSplitMain">
                {chatThread.length === 0 ? (
                  <div className="chatEmptyState chatEmptyStatePlain">
                    <MessageSquare size={32} strokeWidth={1.25} className="chatEmptySvg" aria-hidden />
                    <p className="chatEmptyTitle">What do you want to work on?</p>
                    <p className="chatEmptyHint">
                      Choose a <strong>workflow card</strong> (tagged by use case) or describe your own task. The mission
                      bar tracks phases like AutoGPT: route → agent loop → checkpoint → draft.
                    </p>
                  </div>
                ) : null}

                <section className="chatSection chatSectionMission" aria-label="Mission">
                  <MissionPipelineBar
                    workflow={workflowKind}
                    loading={loading}
                    pendingHitl={Boolean(response?.pending_hitl)}
                    hasResponse={Boolean(response)}
                    objectiveLine={objectiveLine}
                    hasUserTurn={hasUserTurn}
                    pipelineStages={
                      workspaceProfiles[workflowKind]?.pipeline_stages ??
                      defaultWorkspaceSettings().pipeline_stages
                    }
                    hideWorkflowBanner={hasUserTurn || Boolean(response)}
                  />
                </section>

                {chatThread.length === 0 ? (
                  <section
                    className="chatSection chatSectionMuted"
                    aria-label="Starter workflows"
                  >
                    <h3 className="chatSectionLabel">Starter workflows</h3>
                    <p className="chatSectionSubtle">
                      Each group matches how Finance routes work—Form 8, Excel, ERP, and commentary paths stay visually
                      separate.
                    </p>
                    {starterWorkflowDeck}
                  </section>
                ) : (
                  <details className="detailsStarterWorkflows chatSection">
                    <summary className="detailsStarterWorkflowsSummary">
                      <span className="detailsStarterWorkflowsTitle">Starter workflows</span>
                      <span className="detailsStarterWorkflowsHint">Show tagged prompts</span>
                    </summary>
                    <p className="chatSectionSubtle detailsStarterWorkflowsLead">
                      Each group matches how Finance routes work—Form 8, Excel, ERP, and commentary paths stay visually
                      separate.
                    </p>
                    {starterWorkflowDeck}
                  </details>
                )}

                {chatThread.length > 0 ? (
                  <section className="chatSection" aria-label="Conversation">
                    <h3 className="chatSectionLabel">Conversation</h3>
                    <div className="chatThread">
                      {chatThread.map((bubble, index) => (
                        <div
                          key={`${bubble.role}-${index}-${bubble.content.slice(0, 24)}`}
                          className={`bubble ${bubble.role}`}
                        >
                          <span className="bubbleRole">{bubble.role === "user" ? "You" : "DeepAgent"}</span>
                          <div className="bubbleText">{bubble.content}</div>
                        </div>
                      ))}
                    </div>
                  </section>
                ) : null}

                {response?.pending_hitl && response.hitl_fields && response.hitl_fields.length > 0 ? (
                  <div className="chatHitlPointer chatHitlPointerAutoGpt" role="note">
                    <p>
                      <strong>Checkpoint (AutoGPT-style gate)</strong> — the structured form{" "}
                      <strong>slides in from the right</strong> over this chat. Fill it to continue the agent run.
                    </p>
                  </div>
                ) : null}

                {error ? (
                  <div className="error chatErrorSoft" role="alert">
                    {error}
                  </div>
                ) : null}

                {response ? (
                  <section className="chatSection">
                    <h3 className="chatSectionLabel">Draft output</h3>
                    <article className={`answer chatDraftCard chatDraftCard--${workflowKind}`}>
                      <p className="chatDraftBody">{response.answer}</p>
                      {response.output_artifact ? (
                        <div className="artifactRow">
                          <button
                            type="button"
                            className="chatDownloadBtn"
                            onClick={() =>
                              triggerDownloadArtifact(
                                response.output_artifact!.filename,
                                response.output_artifact!.mime_type,
                                response.output_artifact!.content_base64,
                              )
                            }
                          >
                            <Download size={16} aria-hidden />
                            Download {response.output_artifact.filename}
                          </button>
                        </div>
                      ) : null}
                      <div className="actionRow chatDraftActions">
                        <button type="button" className="chatSecondaryBtn" onClick={onSaveFlow}>
                          <Save size={16} aria-hidden />
                          Save as flow
                        </button>
                        <button type="button" className="chatSecondaryBtn chatSecondaryBtnQuiet">
                          Fine-tune
                        </button>
                      </div>
                    </article>
                  </section>
                ) : null}

                <details className="detailsAdvanced">
                  <summary>
                    <KeyRound size={16} aria-hidden />
                    Model &amp; API overrides
                  </summary>
                  <div className="llmSettings llmSettingsCompact">
                    <label>
                      Model id
                      <input
                        value={llmConfig.model}
                        onChange={(event) => setLlmConfig((current) => ({ ...current, model: event.target.value }))}
                        placeholder="gemma-4-31b-n"
                      />
                    </label>
                    <label>
                      API key
                      <input
                        type="password"
                        value={llmConfig.apiKey}
                        onChange={(event) => setLlmConfig((current) => ({ ...current, apiKey: event.target.value }))}
                        placeholder="Leave blank for server default"
                        autoComplete="off"
                      />
                    </label>
                    <label>
                      Base URL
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
                      Live LLM
                    </label>
                  </div>
                </details>

                <div ref={chatScrollAnchorRef} className="chatScrollAnchor" aria-hidden />
              </div>

              <aside
                className="workspaceSideShell"
                aria-label="Workspace: execution trace, plan, flows, and Excel"
              >
                <nav className="workspaceSideTabs" role="tablist" aria-label="Workspace panel views">
                  <button
                    type="button"
                    id="workspace-tab-btn-trace"
                    role="tab"
                    aria-selected={workspaceTab === "trace"}
                    aria-controls="workspace-panel-trace"
                    className={`workspaceSideTab${workspaceTab === "trace" ? " workspaceSideTabActive" : ""}`}
                    onClick={() => setWorkspaceTab("trace")}
                  >
                    Trace
                  </button>
                  <button
                    type="button"
                    id="workspace-tab-btn-plan"
                    role="tab"
                    aria-selected={workspaceTab === "plan"}
                    aria-controls="workspace-panel-plan"
                    className={`workspaceSideTab${workspaceTab === "plan" ? " workspaceSideTabActive" : ""}`}
                    onClick={() => setWorkspaceTab("plan")}
                  >
                    Plan
                  </button>
                  <button
                    type="button"
                    id="workspace-tab-btn-flows"
                    role="tab"
                    aria-selected={workspaceTab === "flows"}
                    aria-controls="workspace-panel-flows"
                    className={`workspaceSideTab${workspaceTab === "flows" ? " workspaceSideTabActive" : ""}`}
                    onClick={() => setWorkspaceTab("flows")}
                  >
                    Flows
                  </button>
                  <button
                    type="button"
                    id="workspace-tab-btn-excel"
                    role="tab"
                    aria-selected={workspaceTab === "excel"}
                    aria-controls="workspace-panel-excel"
                    className={`workspaceSideTab${workspaceTab === "excel" ? " workspaceSideTabActive" : ""}`}
                    onClick={() => setWorkspaceTab("excel")}
                  >
                    Excel
                  </button>
                </nav>

                <div className="workspaceSideBody">
                  <div
                    id="workspace-panel-trace"
                    role="tabpanel"
                    aria-labelledby="workspace-tab-btn-trace"
                    hidden={workspaceTab !== "trace"}
                    className="workspaceSidePanelPage"
                  >
                    <AgentWorkspaceRail
                      workflow={workflowKind}
                      streamTimeline={streamTimeline}
                      response={response}
                      loading={loading}
                      form8Draft={form8Draft}
                      setForm8Draft={setForm8Draft}
                      submitStructuredContinuation={submitStructuredContinuation}
                      embedded
                      suppressHitlForm={showHitlDrawer}
                    />
                  </div>

                  <div
                    id="workspace-panel-plan"
                    role="tabpanel"
                    aria-labelledby="workspace-tab-btn-plan"
                    hidden={workspaceTab !== "plan"}
                    className="workspaceSidePanelPage"
                  >
                    <div className="toolsPanelInner workspaceSidePanelInner">
                      <p className="toolsPanelIntro">
                        Goal checklist for this reply—mirrors what AutoGPT-style agents expose as “thought steps”.
                      </p>
                      <ul className="agentPlanSnapshot" aria-label="Plan steps">
                        {(response?.steps ?? []).map((step) => (
                          <li key={step.id} className="agentPlanStep" data-status={step.status}>
                            <span className="agentPlanStepTitle">{step.title}</span>
                            <span className="agentPlanStepDetail">{step.detail}</span>
                            {step.tool ? <span className="agentPlanStepTool">{step.tool}</span> : null}
                          </li>
                        ))}
                      </ul>
                      {(response?.steps ?? []).length === 0 ? (
                        <p className="empty">Nothing yet—send a message first.</p>
                      ) : null}
                      <h3 className="toolsSubhead">Sources</h3>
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
                  </div>

                  <div
                    id="workspace-panel-flows"
                    role="tabpanel"
                    aria-labelledby="workspace-tab-btn-flows"
                    hidden={workspaceTab !== "flows"}
                    className="workspaceSidePanelPage"
                  >
                    <div className="toolsPanelInner workspaceSidePanelInner">
                      <p className="toolsPanelIntro">Run a saved prompt template.</p>
                      <div className="flowList">
                        {flows.map((flow) => (
                          <div key={flow.id} className="flow">
                            <strong>{flow.name}</strong>
                            <p>{flow.prompt_template}</p>
                            <button type="button" onClick={() => void onRunFlow(flow.id)}>
                              <Play size={14} aria-hidden />
                              Run
                            </button>
                          </div>
                        ))}
                        {flows.length === 0 && <p className="empty">No saved flows (needs Redis).</p>}
                      </div>
                    </div>
                  </div>

                  <div
                    id="workspace-panel-excel"
                    role="tabpanel"
                    aria-labelledby="workspace-tab-btn-excel"
                    hidden={workspaceTab !== "excel"}
                    className="workspaceSidePanelPage"
                  >
                    <div className="toolsPanelInner workspaceSidePanelInner">
                      <p className="toolsPanelIntro">Profile a workbook for digitalisation ideas.</p>
                      <label className="upload uploadCompact">
                        Upload .xlsx / .xlsm
                        <input
                          type="file"
                          accept=".xlsx,.xlsm"
                          onChange={(event) => void onExcelUpload(event.target.files?.[0])}
                        />
                      </label>
                      {excelProfile ? (
                        <div className="excelProfile excelProfileCompact">
                          <h3>{excelProfile.file_name}</h3>
                          <strong>Sheets</strong>
                          <ul>
                            {excelProfile.sheets.map((sheet) => (
                              <li key={String(sheet.name)}>
                                {String(sheet.name)}: {String(sheet.max_row)}×{String(sheet.max_column)}
                              </li>
                            ))}
                          </ul>
                          <strong>Ideas</strong>
                          <ul>
                            {excelProfile.recommendations.map((item) => (
                              <li key={item}>{item}</li>
                            ))}
                          </ul>
                          <strong>Charts</strong>
                          <ul>
                            {excelProfile.visualization_ideas.map((item) => (
                              <li key={item}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}
                    </div>
                  </div>
                </div>
              </aside>
            </div>
            </div>

            <div className="chatComposer">
              <div className="chatComposerInner">
                {loading ? (
                  <p className="composerBusyLine">
                    <Loader2 size={15} className="chatStatusSpin" aria-hidden />
                    Wait for this reply to finish before sending again.
                  </p>
                ) : null}
                <form
                  onSubmit={(event: FormEvent) => {
                    void onSubmit(event);
                  }}
                  className="chatForm"
                >
                  <label className="composerMainLabel">
                    <span className="composerLabelRow">
                      <span>Message</span>
                      <span className="composerLabelHint">Optional if you only use the checklist</span>
                    </span>
                    <textarea
                      ref={replyRef}
                      value={message}
                      onChange={(event) => setMessage(event.target.value)}
                      placeholder="Budget line, approvals, dates, amounts…"
                      rows={4}
                      readOnly={loading}
                      aria-busy={loading}
                    />
                  </label>
                  <div className="composerActions">
                    <label className="inlineFormatLabel">
                      <span className="composerFormatLabel">Export</span>
                      <select
                        value={outputFormat}
                        onChange={(event) => setOutputFormat(event.target.value as typeof outputFormat)}
                        disabled={loading}
                      >
                        <option value="markdown">In app</option>
                        <option value="html">HTML</option>
                        <option value="docx">Word</option>
                      </select>
                    </label>
                    <button type="submit" className="chatSendBtn" disabled={loading}>
                      <Send size={18} aria-hidden />
                      {loading ? "Sending…" : "Send"}
                    </button>
                  </div>
                </form>
              </div>
            </div>
            {showHitlDrawer && response ? (
              <HitlFormDrawer
                response={response}
                form8Draft={form8Draft}
                setForm8Draft={setForm8Draft}
                submitStructuredContinuation={submitStructuredContinuation}
                loading={loading}
              />
            ) : null}
          </section>
        </div>
      </div>
    </main>
  );
}

function AppShell() {
  const [view, setView] = useState<"chat" | "settings">(() =>
    typeof window !== "undefined" && window.location.hash === "#settings" ? "settings" : "chat",
  );

  useEffect(() => {
    const sync = () => setView(window.location.hash === "#settings" ? "settings" : "chat");
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);

  const openWorkspaceSettings = () => {
    window.location.hash = "#settings";
    setView("settings");
  };

  const backToChat = () => {
    if (window.location.hash === "#settings") {
      window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
    }
    setView("chat");
  };

  return view === "settings" ? (
    <WorkspaceSettingsPage onBack={backToChat} />
  ) : (
    <AppLayout onOpenWorkspaceSettings={openWorkspaceSettings} />
  );
}

export default function AppRoot() {
  const chat = useFinanceChatState();

  return (
    <FinanceChatProvider value={chat}>
      <AppShell />
    </FinanceChatProvider>
  );
}
