/**
 * Canonical UI recipes — the single source for repeated class strings.
 * Full system + per-component migration rules: docs/ui-style-guide.md.
 *
 * IMPORTANT: keep every constant a complete literal string. Never build
 * classes from fragments (`max-w-[${w}px]`) — Tailwind's scanner only picks
 * up full literals.
 */

/** Chat column content width. Messages, chips and the composer share one edge. */
export const CHAT_COL = "max-w-[840px] w-full";

/* ── Captions / eyebrows ─────────────────────────────────────────────── */

/** Sans eyebrow — section captions in panels, report sections, stat labels. */
export const EYEBROW = "text-[10px] uppercase tracking-[0.1em] text-ink-3";

/** Status-colored eyebrows (same metrics, semantic color only). */
export const EYEBROW_OK = "text-[10px] uppercase tracking-[0.1em] text-ok";
export const EYEBROW_DANGER = "text-[10px] uppercase tracking-[0.1em] text-danger";

/** Mono artifact header — the "§" family on charts and memory artifacts.
 *  The literal "§ " prefix stays in the content, exactly where it is today. */
export const EYEBROW_MONO = "font-mono text-[10px] uppercase tracking-[0.16em] text-ink-2";

/** Mono sub-label inside artifacts (WhatIf metric labels and the like). */
export const SUBLABEL_MONO = "font-mono text-[9px] uppercase tracking-[0.14em] text-ink-3";

/** Table header cell (th). Add text-left / text-center / widths per column. */
export const TH = "text-[10px] font-normal uppercase tracking-[0.1em] text-ink-3";

/* ── Buttons ─────────────────────────────────────────────────────────── */

/** Primary CTA — inverted fill ("Re-plan with agents", "Save as PDF"). */
export const BTN_PRIMARY =
  "rounded bg-ink-0 px-3 py-1.5 text-[11px] font-medium text-surface-0 " +
  "transition-colors hover:bg-white cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed";

/** Ghost / secondary button — bordered chrome ("Report"). */
export const BTN_GHOST =
  "rounded border border-hairline-2 bg-surface-2 px-2.5 py-1 text-[11px] text-ink-0 " +
  "transition-colors hover:bg-surface-3 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed";

/** Quiet text-only button ("Close", "Reject all"). */
export const BTN_QUIET =
  "text-[12px] text-ink-2 transition-colors hover:text-ink-0 cursor-pointer disabled:opacity-40";

/** Mono "system command" button — the deliberate [ bracket ] idiom. */
export const BTN_MONO =
  "font-mono text-[11px] border border-hairline-2 px-3 py-1 hover:border-ink-2 cursor-pointer";

/**
 * Approve / reject tone fills for stateful buttons (ProposalCard, ProposalList).
 * These are swapped in CONDITIONALLY in place of the neutral border/bg/text —
 * never stacked on a recipe that already sets border-color or background.
 */
export const TONE_OK = "border-[#3a5a3a] bg-[#1a3320] text-ok-soft";
export const TONE_OK_HOVER = "hover:bg-[#223a22]";
export const TONE_DANGER = "border-[#5a3a3a] bg-[#331a1a] text-danger-soft";
