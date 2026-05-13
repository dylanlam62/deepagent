import { Loader2, Plus, RotateCcw, Save, Trash2 } from "lucide-react";
import { FormEvent, useEffect, useState } from "react";

import { useFinanceChat } from "../context/FinanceChatContext";
import type { HitlInputField, PipelineStageRole, WorkspacePipelineStage, WorkspaceSettings, WorkflowKind } from "../types";
import { WORKFLOW_META, WORKFLOW_SECTION_ORDER } from "../utils/workflowPresentation";
import { FINANCE_TOOL_CATALOG, defaultWorkspaceSettings, emptyWorkspaceProfiles } from "../workspaceConstants";

function uid(prefix: string) {
  return `${prefix}-${Math.random().toString(36).slice(2, 9)}`;
}

function blankHitlDrafts(): Record<WorkflowKind, string> {
  const rec = {} as Record<WorkflowKind, string>;
  for (const k of WORKFLOW_SECTION_ORDER) rec[k] = "";
  return rec;
}

export function WorkspaceSettingsPage({ onBack }: { onBack: () => void }) {
  const {
    workspaceProfiles,
    workspaceProfilesHydrated,
    workspaceProfilesLoadError,
    reloadWorkspaceProfiles,
    saveWorkspaceProfiles,
  } = useFinanceChat();
  const [activeLane, setActiveLane] = useState<WorkflowKind>("form8");
  const [draftProfiles, setDraftProfiles] = useState(emptyWorkspaceProfiles);
  const [hitlDraftByLane, setHitlDraftByLane] = useState<Record<WorkflowKind, string>>(blankHitlDrafts);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>();

  useEffect(() => {
    const merged = { ...emptyWorkspaceProfiles(), ...workspaceProfiles };
    setDraftProfiles(merged);
    const nextHitl = blankHitlDrafts();
    for (const k of WORKFLOW_SECTION_ORDER) {
      const fields = merged[k].custom_hitl_fields;
      nextHitl[k] = fields.length > 0 ? JSON.stringify(fields, null, 2) : "";
    }
    setHitlDraftByLane(nextHitl);
  }, [workspaceProfiles]);

  async function handleReload() {
    setLoading(true);
    try {
      await reloadWorkspaceProfiles();
    } finally {
      setLoading(false);
    }
  }

  const lane = draftProfiles[activeLane];
  const hitlJson = hitlDraftByLane[activeLane];

  function setHitlJson(next: string) {
    setHitlDraftByLane((prev) => ({ ...prev, [activeLane]: next }));
  }

  function patchLane(patch: Partial<WorkspaceSettings>) {
    setDraftProfiles((prev) => ({
      ...prev,
      [activeLane]: { ...prev[activeLane], ...patch },
    }));
  }

  function updateStage(index: number, patch: Partial<WorkspacePipelineStage>) {
    const stages = [...lane.pipeline_stages];
    stages[index] = { ...stages[index], ...patch };
    patchLane({ pipeline_stages: stages });
  }

  function addStage() {
    patchLane({
      pipeline_stages: [
        ...lane.pipeline_stages,
        { id: uid("phase"), label: "New gate", role: "agent_loop" },
      ],
    });
  }

  function removeStage(index: number) {
    patchLane({
      pipeline_stages: lane.pipeline_stages.filter((_, i) => i !== index),
    });
  }

  function toggleTool(id: string) {
    const has = lane.enabled_tool_ids.includes(id);
    const enabled_tool_ids = has
      ? lane.enabled_tool_ids.filter((x) => x !== id)
      : [...lane.enabled_tool_ids, id];
    patchLane({ enabled_tool_ids });
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    let custom_hitl_fields: HitlInputField[] = [];
    const rawHitl = hitlDraftByLane[activeLane].trim();
    if (rawHitl) {
      try {
        const parsed = JSON.parse(rawHitl) as unknown;
        if (!Array.isArray(parsed)) throw new Error("Expected JSON array");
        custom_hitl_fields = parsed as HitlInputField[];
      } catch {
        setError("Custom checklist JSON must be a valid array of field objects.");
        return;
      }
    }

    const mergedLane: WorkspaceSettings = {
      ...lane,
      custom_hitl_fields,
    };
    const profiles = { ...draftProfiles, [activeLane]: mergedLane };

    setSaving(true);
    setError(undefined);
    try {
      await saveWorkspaceProfiles({ profiles });
    } catch {
      setError("Save failed — check backend / Redis.");
    } finally {
      setSaving(false);
    }
  }

  function resetLaneDefaults() {
    setDraftProfiles((prev) => ({
      ...prev,
      [activeLane]: defaultWorkspaceSettings(),
    }));
    setHitlDraftByLane((prev) => ({ ...prev, [activeLane]: "" }));
  }

  const roles: PipelineStageRole[] = ["route", "agent_loop", "human_gate", "draft"];

  return (
    <main className="workspaceSettingsShell">
      <header className="workspaceSettingsHeader">
        <div>
          <p className="workspaceSettingsEyebrow">Finance workspace</p>
          <h1 className="workspaceSettingsTitle">Lane profiles — mission flow &amp; agent controls</h1>
          <p className="workspaceSettingsLead">
            Each finance lane has its own record: mission gates, tools, skill instructions, checkpoint wording, and optional
            checklist JSON. Chat runs resolve server-side to the lane inferred from text (with a hint when you pick a starter
            card).
          </p>
        </div>
        <div className="workspaceSettingsHeaderActions">
          <button type="button" className="btnGhostHeader" onClick={() => void handleReload()} disabled={loading}>
            {loading ? <Loader2 size={16} className="chatStatusSpin" aria-hidden /> : <RotateCcw size={16} aria-hidden />}
            Reload from server
          </button>
          <button type="button" className="btnGhostHeader" onClick={onBack}>
            Back to chat
          </button>
        </div>
      </header>

      <nav className="workspaceLaneTabs" aria-label="Workflow lane">
        {WORKFLOW_SECTION_ORDER.map((key) => (
          <button
            key={key}
            type="button"
            className={`workspaceLaneTab${activeLane === key ? " workspaceLaneTab--active" : ""}`}
            onClick={() => setActiveLane(key)}
          >
            {WORKFLOW_META[key].tag}
          </button>
        ))}
      </nav>

      <p className="workspaceLaneBlurb">{WORKFLOW_META[activeLane].blurb}</p>

      {!workspaceProfilesHydrated ? (
        <div className="workspaceSettingsBootstrap" role="status">
          <Loader2 size={18} className="chatStatusSpin" aria-hidden />
          <span>Loading workspace profiles from the server…</span>
        </div>
      ) : null}

      {workspaceProfilesHydrated && workspaceProfilesLoadError ? (
        <div className="workspaceSettingsBanner workspaceSettingsBanner--warn" role="alert">
          <p>
            <strong>Could not sync with the API.</strong> {workspaceProfilesLoadError} Use the same origin as this app (
            requests go to <code className="workspaceInlineCode">/api/...</code>). After fixing the backend or network, retry
            load before saving.
          </p>
          <button type="button" className="chatSecondaryBtn workspaceBannerRetry" onClick={() => void handleReload()}>
            Retry load
          </button>
        </div>
      ) : null}

      <form className="workspaceSettingsForm surfaceCard" onSubmit={(e) => void handleSubmit(e)}>
        {error ? (
          <div className="error workspaceSettingsError" role="alert">
            {error}
          </div>
        ) : null}

        <section className="workspaceSettingsSection">
          <h2>Mission pipeline ({WORKFLOW_META[activeLane].tag})</h2>
          <p className="workspaceSettingsHint">
            Gates shown on the mission strip while this lane is active. Roles drive colouring.
          </p>
          <div className="workspaceStagesTable">
            <div className="workspaceStagesHead">
              <span>Key</span>
              <span>Label</span>
              <span>Role</span>
              <span />
            </div>
            {lane.pipeline_stages.map((stage, index) => (
              <div key={`${stage.id}-${index}`} className="workspaceStagesRow">
                <input
                  value={stage.id}
                  onChange={(event) => updateStage(index, { id: event.target.value })}
                  aria-label={`Stage ${index + 1} id`}
                />
                <input
                  value={stage.label}
                  onChange={(event) => updateStage(index, { label: event.target.value })}
                  aria-label={`Stage ${index + 1} label`}
                />
                <select
                  value={stage.role}
                  onChange={(event) => updateStage(index, { role: event.target.value as PipelineStageRole })}
                  aria-label={`Stage ${index + 1} role`}
                >
                  {roles.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
                <button type="button" className="workspaceIconBtn" onClick={() => removeStage(index)} aria-label="Remove stage">
                  <Trash2 size={16} aria-hidden />
                </button>
              </div>
            ))}
          </div>
          <button type="button" className="chatSecondaryBtn workspaceAddStageBtn" onClick={addStage}>
            <Plus size={16} aria-hidden />
            Add gate
          </button>
        </section>

        <section className="workspaceSettingsSection">
          <h2>Agent tools</h2>
          <p className="workspaceSettingsHint">
            Unchecked = allow every finance tool for this lane. Selecting tools restricts DeepAgents when this lane resolves.
          </p>
          <div className="workspaceToolGrid">
            {FINANCE_TOOL_CATALOG.map((tool) => (
              <label key={tool.id} className="workspaceToolTile">
                <span className="workspaceToolPick">
                  <input type="checkbox" checked={lane.enabled_tool_ids.includes(tool.id)} onChange={() => toggleTool(tool.id)} />
                  <span className="workspaceToolTileTitle">{tool.label}</span>
                </span>
                <span className="workspaceToolTileMeta">{tool.id}</span>
                <span className="workspaceToolTileDesc">{tool.description}</span>
              </label>
            ))}
          </div>
        </section>

        <section className="workspaceSettingsSection">
          <h2>Skills / operating instructions</h2>
          <textarea
            className="workspaceSkillsArea"
            rows={8}
            value={lane.skill_instructions}
            onChange={(event) => patchLane({ skill_instructions: event.target.value })}
            placeholder={`Lane cues for ${WORKFLOW_META[activeLane].tag}…`}
          />
        </section>

        <section className="workspaceSettingsSection">
          <h2>Human checkpoint copy</h2>
          <label className="workspaceFieldLabel">
            Gate summary
            <textarea
              rows={4}
              value={lane.human_checkpoint.summary}
              onChange={(event) =>
                patchLane({
                  human_checkpoint: { ...lane.human_checkpoint, summary: event.target.value },
                })
              }
            />
          </label>
          <label className="workspaceFieldLabel">
            What reviewers must verify
            <textarea
              rows={4}
              value={lane.human_checkpoint.reviewer_focus}
              onChange={(event) =>
                patchLane({
                  human_checkpoint: { ...lane.human_checkpoint, reviewer_focus: event.target.value },
                })
              }
            />
          </label>
        </section>

        <section className="workspaceSettingsSection">
          <h2>Custom checklist JSON</h2>
          <p className="workspaceSettingsHint">
            Optional — replaces built-in Form&nbsp;8 checklist when non-empty (typically edit under Form&nbsp;8 lane).
          </p>
          <textarea
            className="workspaceSkillsArea workspaceMonospace"
            rows={10}
            value={hitlJson}
            onChange={(event) => setHitlJson(event.target.value)}
            spellCheck={false}
          />
        </section>

        <div className="workspaceSettingsFooter">
          <button type="button" className="chatSecondaryBtn" onClick={resetLaneDefaults}>
            Reset this lane (editor)
          </button>
          <button type="submit" className="chatSendBtn" disabled={saving || !workspaceProfilesHydrated}>
            {saving ? <Loader2 size={18} className="chatStatusSpin" aria-hidden /> : <Save size={18} aria-hidden />}
            Save workspace profiles
          </button>
        </div>
      </form>
    </main>
  );
}
