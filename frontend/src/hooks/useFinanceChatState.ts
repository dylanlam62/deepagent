import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

import { getWorkspaceProfiles, listFlows, profileExcel, putWorkspaceProfiles, saveFlow, streamChatEvents, streamFlowEvents } from "../api";
import type {
  ChatBubble,
  ChatResponse,
  ExcelProfile,
  FlowDefinition,
  LlmConfig,
  OutputFormat,
  WorkspaceProfilesBundle,
  WorkflowKind,
} from "../types";
import type { AgentStreamEvent } from "../streamEventTypes";
import { inferWorkflowKind } from "../utils/workflowPresentation";
import { emptyWorkspaceProfiles } from "../workspaceConstants";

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

export interface StarterPromptItem {
  workflow: WorkflowKind;
  /** Short card title */
  title: string;
  prompt: string;
}

export const starterPromptCatalog: StarterPromptItem[] = [
  {
    workflow: "form8",
    title: "Form 8 — automation programme",
    prompt: "Create a Form 8 business case for a new finance automation project.",
  },
  {
    workflow: "excel",
    title: "Excel — reporting pack",
    prompt: "Digitalise this monthly Excel reporting pack and suggest visualizations.",
  },
  {
    workflow: "erp",
    title: "ERP — invoice status",
    prompt: "Check invoice payment status from ERP and draft a vendor response.",
  },
  {
    workflow: "reporting",
    title: "FP&A — variance commentary",
    prompt: "Explain budget variance and prepare a management commentary draft.",
  },
];

export const starterPrompts = starterPromptCatalog.map((item) => item.prompt);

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

export function useFinanceChatState() {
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
  const [workspaceProfiles, setWorkspaceProfiles] = useState(emptyWorkspaceProfiles);
  const [workspaceProfilesHydrated, setWorkspaceProfilesHydrated] = useState(false);
  const [workspaceProfilesLoadError, setWorkspaceProfilesLoadError] = useState<string | undefined>();
  const [workflowSubmitHint, setWorkflowSubmitHint] = useState<WorkflowKind | undefined>();
  const replyRef = useRef<HTMLTextAreaElement>(null);

  const activeStepIds = useMemo(
    () => response?.steps.map((step) => step.title.toLowerCase().replaceAll(" ", "-")) ?? [],
    [response],
  );

  useEffect(() => {
    void (async () => {
      try {
        setFlows(await listFlows());
      } catch {
        setFlows([]);
      }
      try {
        const bundle = await getWorkspaceProfiles();
        setWorkspaceProfiles({ ...emptyWorkspaceProfiles(), ...bundle.profiles });
        setWorkspaceProfilesLoadError(undefined);
      } catch (err) {
        setWorkspaceProfilesLoadError(
          err instanceof Error
            ? err.message
            : "Could not load workspace profiles — using local lane defaults until the API is reachable.",
        );
      } finally {
        setWorkspaceProfilesHydrated(true);
      }
    })();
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

  async function reloadWorkspaceProfiles() {
    try {
      const bundle = await getWorkspaceProfiles();
      setWorkspaceProfiles({ ...emptyWorkspaceProfiles(), ...bundle.profiles });
      setWorkspaceProfilesLoadError(undefined);
    } catch (err) {
      setWorkspaceProfilesLoadError(
        err instanceof Error ? err.message : "Reload failed — API unreachable or returned an error.",
      );
      throw err;
    }
  }

  async function saveWorkspaceProfiles(bundle: WorkspaceProfilesBundle) {
    const saved = await putWorkspaceProfiles(bundle);
    setWorkspaceProfiles({ ...emptyWorkspaceProfiles(), ...saved.profiles });
    setWorkspaceProfilesLoadError(undefined);
  }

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
    setWorkflowSubmitHint(undefined);
  }

  async function runStream(userText: string, opts?: { workflowProfileKey?: WorkflowKind }) {
    const hint = workflowSubmitHint;
    setWorkflowSubmitHint(undefined);
    const workflowProfileKey =
      opts?.workflowProfileKey ?? hint ?? inferWorkflowKind(userText, response);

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
        workflowProfileKey,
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

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const userText = message.trim();
    if (!userText) return;
    await runStream(userText);
  }

  /**
   * After the user fills the auto-generated checklist form, send a continuation turn that
   * attaches structured field values (form8Draft) for the backend / DeepAgent to merge.
   */
  async function submitStructuredContinuation() {
    const userText =
      "Continue the workflow: I submitted the structured checklist form — use the captured field values.";
    await runStream(userText, { workflowProfileKey: "form8" });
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

  return {
    message,
    setMessage,
    sessionId,
    setSessionId,
    response,
    setResponse,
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
    workspaceProfilesHydrated,
    workspaceProfilesLoadError,
    reloadWorkspaceProfiles,
    saveWorkspaceProfiles,
    workflowSubmitHint,
    setWorkflowSubmitHint,
    chatThread,
    replyRef,
    activeStepIds,
    startNewConversation,
    onSubmit,
    submitStructuredContinuation,
    onSaveFlow,
    onRunFlow,
    onExcelUpload,
    triggerDownloadArtifact,
  };
}

export type FinanceChatState = ReturnType<typeof useFinanceChatState>;
