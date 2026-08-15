"use client";

export default function LoadingDots() {
  return (
    <div className="flex gap-1.5">
      <span className="dot-blink w-1 h-1 rounded-full bg-ink-3" />
      <span className="dot-blink w-1 h-1 rounded-full bg-ink-3" />
      <span className="dot-blink w-1 h-1 rounded-full bg-ink-3" />
    </div>
  );
}
