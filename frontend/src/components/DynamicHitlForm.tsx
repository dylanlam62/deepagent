import { FormEvent, type CSSProperties } from "react";

import type { HitlInputField } from "../types";

function preferTextareaField(field: HitlInputField): boolean {
  const id = field.field_id.toLowerCase();
  if (
    id.includes("context") ||
    id.includes("benefits") ||
    id.includes("risks") ||
    id.includes("timeline") ||
    id.includes("cost_estimate") ||
    id.includes("description") ||
    id.includes("detail")
  ) {
    return true;
  }
  return (field.label?.length ?? 0) > 42;
}

type Props = {
  title: string;
  intro?: string | null;
  fields: HitlInputField[];
  values: Record<string, string>;
  onValuesChange: (next: Record<string, string>) => void;
  disabled?: boolean;
  /** Called after native form validation passes */
  onContinue: () => void | Promise<void>;
  variant?: "panel" | "compact" | "drawer";
  /** Stagger header, fields, and submit so the form feels “generated” into the page */
  animateReveal?: boolean;
  /** Server-provided governance banner for research-backed suggestion strips */
  suggestionsDisclaimer?: string | null;
};

/**
 * Auto-generated from server `hitl_fields` for the main chat UI.
 */
export function DynamicHitlForm({
  title,
  intro,
  fields,
  values,
  onValuesChange,
  disabled,
  onContinue,
  variant = "panel",
  animateReveal = false,
  suggestionsDisclaimer,
}: Props) {
  function setField(fieldId: string, value: string) {
    onValuesChange({ ...values, [fieldId]: value });
  }

  async function onFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    if (!form.reportValidity()) return;
    await onContinue();
  }

  const wrapClass = [
    variant === "compact"
      ? "dynamicHitl dynamicHitlCompact"
      : variant === "drawer"
        ? "dynamicHitl dynamicHitlDrawer"
        : "dynamicHitl",
    animateReveal ? "dynamicHitlAnimated" : "",
  ]
    .filter(Boolean)
    .join(" ");

  const revealStyle = (idx: number): CSSProperties | undefined =>
    animateReveal ? ({ "--reveal-idx": idx } as CSSProperties) : undefined;

  const showDisclaimer = Boolean(suggestionsDisclaimer?.trim());
  const fieldRevealOffset = showDisclaimer ? 2 : 1;

  return (
    <form className={wrapClass} onSubmit={(e) => void onFormSubmit(e)} noValidate={false}>
      <div className={`dynamicHitlHeader${animateReveal ? " dynamicHitlRevealEl" : ""}`} style={revealStyle(0)}>
        <h3 className="dynamicHitlTitle">{title}</h3>
        {intro ? <p className="dynamicHitlIntro">{intro}</p> : null}
      </div>
      {showDisclaimer ? (
        <p
          className={`dynamicHitlDisclaimer${animateReveal ? " dynamicHitlRevealEl" : ""}`}
          style={revealStyle(1)}
          role="note"
        >
          {suggestionsDisclaimer}
        </p>
      ) : null}
      <div className="dynamicHitlGrid">
        {fields.map((field, index) => {
          const textarea = preferTextareaField(field);
          const val = values[field.field_id] ?? "";
          const sug = field.suggested_value?.trim();
          const srcs = field.suggestion_sources ?? [];
          return (
            <label
              key={field.field_id}
              className={`dynamicHitlField${animateReveal ? " dynamicHitlRevealEl" : ""}`}
              style={revealStyle(index + fieldRevealOffset)}
            >
              <span className="dynamicHitlLabel">
                {field.label}
                {field.required ? <em className="req">*</em> : null}
              </span>
              {field.hint ? <small className="dynamicHitlHint">{field.hint}</small> : null}
              {sug ? (
                <div className="dynamicHitlSuggestion" aria-label="Research-backed suggestion">
                  <div className="dynamicHitlSuggestionHeader">
                    <span className="dynamicHitlSuggestionTag">Suggested draft</span>
                    <span className="dynamicHitlSuggestionMeta">Research aid — edit before submit</span>
                  </div>
                  <p className="dynamicHitlSuggestionBody">{sug}</p>
                  {srcs.length > 0 ? (
                    <ul className="dynamicHitlSuggestionSources">
                      {srcs.map((ref) => (
                        <li key={`${ref.system}:${ref.reference}`}>
                          <strong>{ref.title}</strong>
                          <span>
                            {ref.system} · <code>{ref.reference}</code>
                          </span>
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  <button
                    type="button"
                    className="dynamicHitlApplySuggestion"
                    disabled={disabled}
                    onClick={() => setField(field.field_id, sug)}
                  >
                    Apply suggestion to field
                  </button>
                </div>
              ) : null}
              {textarea ? (
                <textarea
                  name={field.field_id}
                  value={val}
                  required={field.required}
                  disabled={disabled}
                  placeholder={field.placeholder ?? ""}
                  rows={variant === "compact" ? 3 : 4}
                  onChange={(e) => setField(field.field_id, e.target.value)}
                  autoComplete="off"
                />
              ) : (
                <input
                  type="text"
                  name={field.field_id}
                  value={val}
                  required={field.required}
                  disabled={disabled}
                  placeholder={field.placeholder ?? ""}
                  onChange={(e) => setField(field.field_id, e.target.value)}
                  autoComplete="off"
                />
              )}
            </label>
          );
        })}
      </div>
      <div
        className={`dynamicHitlActions${animateReveal ? " dynamicHitlRevealEl" : ""}`}
        style={revealStyle(fields.length + fieldRevealOffset)}
      >
        <button type="submit" className="primaryHitlSubmit" disabled={disabled}>
          {disabled ? "Working…" : "Submit answers & continue"}
        </button>
      </div>
    </form>
  );
}
