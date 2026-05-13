import type { WorkspacePipelineStage } from "../types";
import type { WorkflowKind } from "../utils/workflowPresentation";
import { WORKFLOW_META } from "../utils/workflowPresentation";
import { DEFAULT_PIPELINE_STAGES } from "../workspaceConstants";

type MissionPipelineBarProps = {
  workflow: WorkflowKind;
  loading: boolean;
  pendingHitl: boolean;
  hasResponse: boolean;
  objectiveLine: string;
  hasUserTurn: boolean;
  /** When provided (from workspace settings), replaces default mission gates. */
  pipelineStages?: WorkspacePipelineStage[];
  /** When true, hide the coloured workflow tag + description (header already shows it). */
  hideWorkflowBanner?: boolean;
};

/**
 * AutoGPT-style mission strip: coloured workflow tag, numbered gates, objective line.
 */
export function MissionPipelineBar({
  workflow,
  loading,
  pendingHitl,
  hasResponse,
  objectiveLine,
  hasUserTurn,
  pipelineStages,
  hideWorkflowBanner = false,
}: MissionPipelineBarProps) {
  const steps = pipelineStages?.length ? pipelineStages : DEFAULT_PIPELINE_STAGES;

  function stepStateForRole(role: WorkspacePipelineStage["role"]): "todo" | "active" | "done" {
    switch (role) {
      case "route":
        return hasUserTurn ? "done" : "todo";
      case "agent_loop":
        if (loading) return "active";
        return hasUserTurn ? "done" : "todo";
      case "human_gate":
        if (pendingHitl) return "active";
        if (hasResponse && !loading) return "done";
        return "todo";
      case "draft":
        if (hasResponse && !pendingHitl && !loading) return "done";
        return "todo";
      default:
        return "todo";
    }
  }

  return (
    <div
      className={`missionPipelineWrap${hideWorkflowBanner ? " missionPipelineWrap--compact" : ""}`}
    >
      {!hideWorkflowBanner ? (
        <div className="missionPipelineTop">
          <span className={`workflowPill workflowPill--${workflow}`}>{WORKFLOW_META[workflow].tag}</span>
          <div className="missionPipelineMeta">
            <span className="missionPipelineEyebrow">Active workflow</span>
            <p className="missionPipelineBlurb">{WORKFLOW_META[workflow].blurb}</p>
          </div>
        </div>
      ) : null}

      <ol className="missionPipelineSteps" aria-label="Agent mission phases">
        {steps.map((step, index) => {
          const st = stepStateForRole(step.role);
          return (
            <li key={`${step.id}-${index}`} className={`missionPipelineStep missionPipelineStep--${st}`}>
              <span className="missionPipelineDot" aria-hidden>
                {st === "done" ? "✓" : index + 1}
              </span>
              <span className="missionPipelineStepLabel">{step.label}</span>
              {index < steps.length - 1 ? (
                <span className="missionPipelineChevron" aria-hidden>
                  →
                </span>
              ) : null}
            </li>
          );
        })}
      </ol>

      <div className="missionObjective">
        <span className="missionObjectiveLabel">Objective</span>
        <p className="missionObjectiveText">
          {hasUserTurn || objectiveLine
            ? objectiveLine || "Continue in thread…"
            : "Choose a workflow card below or type your own task—each phase lights up as the agent progresses."}
        </p>
      </div>
    </div>
  );
}
