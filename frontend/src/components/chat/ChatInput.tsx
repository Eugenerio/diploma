"use client";

import { useState } from "react";
import { useApp } from "@/context/AppContext";
import { uploadBrief } from "@/lib/api";
import { Composer } from "./Composer";

export function ChatInput({
  onSend, disabled, blockedReason,
}: {
  onSend: (text: string) => void;
  disabled?: boolean;
  /**
   * Why the composer is locked, if it is for a reason the user can act on.
   * Shown above the box and as its tooltip — a greyed-out input with no
   * explanation is what made the approval gate feel like a dead end.
   */
  blockedReason?: string;
}) {
  const { brief, setBrief, clearBrief } = useApp();
  const [text, setText] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const submit = () => {
    const v = text.trim();
    if (!v || disabled) return;
    onSend(v);
    setText("");
  };

  const onPickFile = async (f: File) => {
    setUploading(true);
    setUploadError(null);
    try {
      const b = await uploadBrief(f);
      setBrief(b);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="border-t border-hairline bg-surface-0 px-6 py-4">
      <div className="mx-auto max-w-[840px]">
        {disabled && blockedReason && (
          <div
            className="mb-2 text-[11px] leading-[1.6] text-ink-2"
            data-testid="composer-blocked-reason"
          >
            {blockedReason}
          </div>
        )}
        {uploadError && (
          <div className="mb-2 text-[11px] text-danger">
            Brief upload failed: {uploadError}
          </div>
        )}
        <Composer
          title={disabled ? blockedReason : undefined}
          variant="chat"
          value={text}
          onChange={setText}
          onSend={submit}
          brief={brief}
          onClearBrief={clearBrief}
          onPickFile={onPickFile}
          uploading={uploading}
          disabled={disabled}
        />
      </div>
    </div>
  );
}
