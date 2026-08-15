"use client";

import { useState, useEffect, useRef } from "react";

interface TypewriterProps {
  text: string;
  speed?: number;
  onDone?: () => void;
  onTick?: () => void;
  children: (visibleText: string, done: boolean) => React.ReactNode;
}

/**
 * Batched typewriter: uses requestAnimationFrame to advance multiple
 * characters per frame, avoiding per-character re-renders.
 */
export default function Typewriter({ text, speed = 4, onDone, onTick, children }: TypewriterProps) {
  // Derive reset from text change during render (getDerivedStateFromProps pattern)
  const [prevText, setPrevText] = useState(text);
  const [len, setLen] = useState(0);
  const lenRef = useRef(0);
  const progressTextRef = useRef(text);

  if (text !== prevText) {
    setPrevText(text);
    setLen(0);
  }

  const onDoneRef = useRef(onDone);
  const onTickRef = useRef(onTick);

  // Keep latest callback refs without re-triggering animation effect
  useEffect(() => {
    onDoneRef.current = onDone;
    onTickRef.current = onTick;
  });

  // Animation loop using rAF + time-based batching. Progress is tracked in
  // lenRef so callbacks fire outside the state updater (which must stay pure).
  useEffect(() => {
    // Reset progress only on text change, so speed changes don't restart.
    if (progressTextRef.current !== text) {
      progressTextRef.current = text;
      lenRef.current = 0;
    }

    let lastTime = performance.now();
    let raf = 0;

    const tick = (now: number) => {
      const elapsed = now - lastTime;
      lastTime = now;

      const prev = lenRef.current;
      const next = Math.min(prev + Math.max(1, Math.floor(elapsed / speed)), text.length);
      // Ticks roughly every 30 characters for scroll/tick callbacks
      if (Math.floor(next / 30) > Math.floor(prev / 30)) {
        onTickRef.current?.();
      }
      lenRef.current = next;
      setLen(next);

      if (next >= text.length) {
        onDoneRef.current?.();
      } else {
        raf = requestAnimationFrame(tick);
      }
    };

    if (text.length === 0) {
      onDoneRef.current?.();
      return;
    }

    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [text, speed]);

  const isDone = len >= text.length;
  const visible = text.slice(0, len);

  return <>{children(visible, isDone)}</>;
}
