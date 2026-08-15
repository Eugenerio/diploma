"use client";

import { useState } from "react";

interface Props {
  taskId: string;
  onSend: (text: string) => void;
  placeholder?: string;
}

export function WhatIfInput({ taskId, onSend, placeholder }: Props) {
  const [value, setValue] = useState("");

  const submit = () => {
    const trimmed = value.trim();
    if (!trimmed) return;
    // Simple intent: if the value is just a number, assume "shorten by N days".
    const n = Number(trimmed);
    let message: string;
    if (!Number.isNaN(n) && n > 0) {
      message = `What if we shorten ${taskId} by ${n} days?`;
    } else {
      // Free-form: prefix with the task id so the LLM knows scope.
      message = `What if ${trimmed} (${taskId})?`;
    }
    onSend(message);
    setValue("");
  };

  return (
    <input
      type="text"
      value={value}
      onChange={(e) => setValue(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          submit();
        }
      }}
      placeholder={placeholder ?? "what if…"}
      className="font-mono text-[10px] text-ink-0 bg-transparent border-b border-hairline-2 focus:border-ink-3 focus:outline-none w-[140px] py-0.5 px-1"
    />
  );
}
