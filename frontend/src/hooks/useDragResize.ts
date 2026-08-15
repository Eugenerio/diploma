"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export interface DragStart {
  startX: number;
  startWidth: number;
}

export interface UseDragResizeOptions {
  /** localStorage key the width persists under. */
  storageKey: string;
  /** Minimum panel width in px. */
  min: number;
  /** Initial width when nothing is persisted. Functions may read `window`. */
  defaultWidth: number | (() => number);
  /** Maximum width, recomputed per mousemove (viewport-dependent). */
  computeMax: () => number;
  /** Raw (unclamped) width for the current pointer position. */
  computeWidth: (e: MouseEvent, start: DragStart) => number;
  /** Re-clamp the width when the window resizes. */
  clampOnWindowResize?: boolean;
}

// Drag-to-resize for side panels. Window listeners are attached once per
// mount; the latest width/options live in refs so the effect needs no
// width dependency (no listener churn on every mousemove).
export function useDragResize({
  storageKey,
  min,
  defaultWidth,
  computeMax,
  computeWidth,
  clampOnWindowResize = false,
}: UseDragResizeOptions): { width: number; onDragStart: (e: React.MouseEvent) => void } {
  const [width, setWidth] = useState<number>(() => {
    if (typeof window === "undefined") {
      return typeof defaultWidth === "number" ? defaultWidth : 0;
    }
    const saved = Number(localStorage.getItem(storageKey) || 0);
    if (saved > 0) return saved;
    return typeof defaultWidth === "number" ? defaultWidth : defaultWidth();
  });

  // startRef doubles as the "dragging" flag and the delta anchor.
  const startRef = useRef<DragStart | null>(null);
  const widthRef = useRef(width);
  const computeRef = useRef({ computeMax, computeWidth });

  // Keep refs in sync outside render (react-hooks/refs). onMove also writes
  // widthRef directly, so it stays fresh mid-drag regardless of render timing.
  useEffect(() => {
    widthRef.current = width;
  }, [width]);
  useEffect(() => {
    computeRef.current = { computeMax, computeWidth };
  });

  const onDragStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    startRef.current = { startX: e.clientX, startWidth: widthRef.current };
    document.body.style.userSelect = "none";
    document.body.style.cursor = "col-resize";
  }, []);

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      const start = startRef.current;
      if (!start) return;
      const raw = computeRef.current.computeWidth(e, start);
      const max = computeRef.current.computeMax();
      const next = Math.max(min, Math.min(max, raw));
      widthRef.current = next;
      setWidth(next);
    };
    const onUp = () => {
      if (!startRef.current) return;
      startRef.current = null;
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      try { localStorage.setItem(storageKey, String(Math.round(widthRef.current))); } catch { /* ignore */ }
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [min, storageKey]);

  useEffect(() => {
    if (!clampOnWindowResize) return;
    const onResize = () => {
      setWidth(w => Math.max(min, Math.min(computeRef.current.computeMax(), w)));
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [clampOnWindowResize, min]);

  return { width, onDragStart };
}
