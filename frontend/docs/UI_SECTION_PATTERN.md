# UI section pattern (reuse guide)

This document describes the **current app shell and section structure** used in `App.tsx` so you can **reuse the same layout, class names, and behavior** when adding new pages or major UI blocks.

---

## 1. High-level structure

```
<main className="appShell">
  <header className="appHeader"> … global brand + phase + actions … </header>
  <div className="appMain">
    <div className="appPrimary"> … primary workspace … </div>
    <aside className="appTools surfaceCard"> … tabbed secondary tools … </aside>
  </div>
</main>
```

| Region        | Purpose |
|---------------|---------|
| `appShell`    | Page container: max-width, padding, min-height. |
| `appHeader`   | Brand, **phase** (what the user should do now), status (Idle/Running), **New chat**. |
| `appMain`     | CSS grid: primary column + sticky tools column (see breakpoints). |
| `appPrimary`  | Main feature card(s)—here the chat + agent split. |
| `appTools`    | Secondary affordances as **tabs** (This turn / Flows / Excel). |

Reference implementation: `frontend/src/App.tsx` (`AppLayout`).

---

## 2. App header pattern

**Goal:** One place for **identity** + **current task state** + **primary action**.

- **Brand:** `appHeaderBrand` → `appHeaderName` + `appHeaderContext` (pill).
- **Phase:** `appHeaderPhaseRow` with `data-phase={ready|working|input|draft}` for styling.
  - `appHeaderPhaseBadge` — short label (e.g. “Working”).
  - `appHeaderPhaseHint` — one sentence guiding the user.
- **Actions:** `appHeaderActions` → `appHeaderStatus` / `appHeaderStatusBusy`, `btnGhostHeader`.

**Reuse:** For a new section, keep the same header grid; only change copy, `data-phase` values, or wire `phaseFromState` to your own store.

Helper in `App.tsx`: `phaseFromState(loading, response)` — copy or generalize for other flows.

---

## 3. Primary workspace card (`surfaceCard` + domain classes)

The main chat block uses:

```html
<section class="surfaceCard chatPanel">
  <div class="chatSplitWrap">
    <div class="chatScroll chatSplitMain"> … scrollable content … </div>
    <aside> <!-- AgentWorkspaceRail --> </aside>
  </div>
  <div class="chatComposer"> … fixed composer … </div>
</section>
```

| Class | Role |
|-------|------|
| `surfaceCard` | White card: border, radius, subtle shadow (`styles.css`). |
| `chatPanel` | Flex column, max-height, `padding: 0`; holds split + composer. |
| `chatSplitWrap` | Two-column grid: transcript left, agent rail right. |
| `chatScroll` + `chatSplitMain` | Scrollable primary column. |
| `chatComposer` | Pinned input area at bottom of `chatPanel`. |

**Reuse:** Any large primary feature can be `surfaceCard` + a **split** or single column. For a **new section** (e.g. “Reports”), replace inner content but keep:

- `surfaceCard` for consistency.
- Optional `chatSplitWrap` if you need **main + side panel** behavior.

---

## 4. Content sections inside the scroll area (chat column)

Repeating pattern for blocks inside `chatScroll`:

```html
<section class="chatSection" aria-label="…">
  <h3 class="chatSectionLabel">UPPERCASE LABEL</h3>
  <!-- content -->
</section>
```

Optional: `chatSectionMuted` when the block is secondary (e.g. examples before first message).

| Class | Use |
|-------|-----|
| `chatSection` | Vertical spacing between logical blocks. |
| `chatSectionLabel` | Small caps / overline style section title. |
| `chatStarterChips` + `chatStarterChip` | List of full-width suggestion buttons. |
| `chatThread` / `bubble` / `bubbleRole` / `bubbleText` | Message list. |
| `chatHitlPointer` | Short callout (e.g. “check the right panel”). |
| `chatDraftCard` + `chatDraftBody` | Main output text. |
| `detailsAdvanced` + `llmSettingsCompact` | Collapsed “power user” settings. |

**Reuse:** New pages can use the same **section + `chatSectionLabel`** pattern for consistency.

---

## 5. Tools column: tabbed `appTools`

Pattern:

```html
<aside class="appTools surfaceCard" aria-label="…">
  <nav class="toolsTabs" role="tablist"> … toolsTab toolsTabActive … </nav>
  <div class="toolsPanel">
    <div class="toolsPanelInner"> … </div>
  </div>
</aside>
```

| Class | Role |
|-------|------|
| `toolsTabs` | Tab strip background. |
| `toolsTab` / `toolsTabActive` | Individual tab; `aria-selected` for a11y. |
| `toolsPanel` / `toolsPanelInner` | Scrollable body; `toolsPanelIntro` for one-line intro. |
| `toolsSubhead` | Small caps subheading inside a tab (e.g. “Sources”). |

State in `App.tsx`: `useState<ToolsTabId>('plan')` with `'plan' | 'flows' | 'excel'`.

**Reuse:** Add `'reports' | 'settings'` etc.: extend the union type, add buttons, render a new `toolsPanelInner` branch.

---

## 6. Design tokens (`styles.css` `:root`)

Key variables to align new sections:

- `--bg-page`, `--surface`, `--surface-elevated`
- `--border`, `--border-soft`
- `--text-muted`, `--accent`, `--accent-soft`, `--calm-teal`
- `--radius`, `--radius-lg`

Prefer these over hard-coded hex in new CSS.

---

## 7. Related components (not the shell, but part of the flow)

| File | Role |
|------|------|
| `components/AgentWorkspaceRail.tsx` | Right rail: streaming “thinking” timeline; HITL form or redirect when drawer is open. |
| `components/DynamicHitlForm.tsx` | Generated checklist; `animateReveal` for staged fields. |
| `components/HitlFormDrawer.tsx` | Slide-in HITL panel over the chat card. |
| `context/FinanceChatContext.tsx` | Shared chat state for the main UI. |
| `hooks/useFinanceChatState.ts` | Messages, SSE, `form8Draft`, actions. |

---

## 8. Responsive behavior

- `@media (max-width: 980px)`: `appMain` becomes one column; `appTools` loses sticky; `chatSplitWrap` stacks (chat main then agent rail). See `styles.css` near `chatSplitWrap` / `appMain`.

---

## 9. Checklist for a **new top-level section** (same product)

1. Wrap route/page in `<main className="appShell">`.
2. Reuse `appHeader` (or extract `<AppHeader phase={…} onNewChat={…} />`).
3. Use `appMain` → `appPrimary` with at least one `surfaceCard`.
4. If you need secondary tools, reuse `appTools` + `toolsTabs` pattern.
5. Inside primary content, use `chatSection` + `chatSectionLabel` for sub-blocks.
6. Rely on `:root` tokens for colors and radii.

This keeps new screens visually and structurally aligned with the current Finance DeepAgent UI.
