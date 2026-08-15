"use client";

import { useRef, type KeyboardEvent } from "react";
import type { Brief } from "@/lib/types";

// The backend model is env-configurable (GEMINI_MODEL), so the badge must
// not hardcode a model name. NEXT_PUBLIC_ vars are inlined at build time.
export const MODEL_LABEL = process.env.NEXT_PUBLIC_MODEL_LABEL || "Gemini";

export function Composer({
  variant = "chat",
  value, onChange, onSend,
  brief, onClearBrief,
  onPickFile,
  uploading = false,
  disabled = false,
  placeholder,
  title,
}: {
  variant?: "hero" | "chat";
  value: string;
  onChange: (s: string) => void;
  onSend: () => void;
  brief?: Brief | null;
  onClearBrief?: () => void;
  onPickFile?: (f: File) => void;
  uploading?: boolean;
  disabled?: boolean;
  placeholder?: string;
  /** Native tooltip, used to explain a disabled composer. */
  title?: string;
}) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const canSend = !disabled && !uploading && value.trim().length > 0;
  const isHero = variant === "hero";

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (canSend) onSend();
    }
  };

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const f = e.dataTransfer.files[0];
    if (f && onPickFile) onPickFile(f);
  };

  return (
    <div
      className={`bg-surface-1 border border-hairline rounded-2xl overflow-hidden transition-all focus-within:border-ring ${
        isHero ? "shadow-[0_0_80px_rgba(255,255,255,0.015)]" : ""
      }`}
      onDragOver={e => e.preventDefault()}
      onDrop={onDrop}
      title={title}
      aria-disabled={disabled || undefined}
    >
      {brief && (
        <div className="flex items-center gap-2 px-5 pt-3 pb-1">
          <span className="text-[11px] text-ink-2 bg-surface-3 rounded-lg px-2.5 py-1 truncate max-w-[300px]">
            {brief.filename}
          </span>
          {onClearBrief && (
            <button
              type="button"
              onClick={onClearBrief}
              className="text-[10px] text-ink-3 hover:text-ink-2 cursor-pointer transition-colors"
            >
              remove
            </button>
          )}
        </div>
      )}

      {uploading && (
        <div className="px-5 pt-3 pb-1 text-[11px] text-ink-3">uploading…</div>
      )}

      <div className="px-5 pt-4 pb-1.5">
        <textarea
          value={value}
          onChange={e => onChange(e.target.value)}
          onKeyDown={onKey}
          disabled={disabled}
          rows={1}
          placeholder={placeholder ?? (brief
            ? "Ask about the document, or just send to analyze…"
            : isHero
            ? "Describe your project…"
            : "Message scheduler…")}
          className="w-full bg-transparent text-[14px] leading-[1.6] text-ink-0 placeholder-ink-3 outline-none resize-none font-sans"
          style={{ minHeight: 24, maxHeight: 160 }}
          onInput={e => {
            const t = e.target as HTMLTextAreaElement;
            t.style.height = "auto";
            t.style.height = Math.min(t.scrollHeight, 160) + "px";
          }}
        />
      </div>

      <div className="flex items-center justify-between px-4 pb-3">
        <div className="flex items-center gap-3">
          {onPickFile && (
            <>
              <input
                ref={fileRef}
                type="file"
                accept="application/pdf"
                className="hidden"
                onChange={e => {
                  const f = e.target.files?.[0];
                  if (f) onPickFile(f);
                  e.target.value = "";
                }}
              />
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                disabled={disabled || uploading}
                className="text-[10px] text-ink-4 hover:text-ink-3 cursor-pointer transition-colors tracking-wider disabled:opacity-40"
              >
                attach
              </button>
            </>
          )}
          <span className="text-[10px] text-ink-4 select-none tracking-wider">
            {MODEL_LABEL}
          </span>
        </div>
        <button
          type="button"
          onClick={() => canSend && onSend()}
          disabled={!canSend}
          aria-label="Send message"
          className={`w-8 h-8 flex items-center justify-center rounded-lg transition-all cursor-pointer ${
            canSend
              ? "text-surface-0 bg-ink-0 hover:bg-white"
              : "text-ink-4 bg-surface-3"
          } disabled:cursor-default`}
        >
          <span className="text-[14px]">↑</span>
        </button>
      </div>
    </div>
  );
}
