"use client";

interface Props {
  text: string;
  onExpand?: () => void;
}

export function ProvenanceChain({ text, onExpand }: Props) {
  if (!text) return null;
  const parts = text.split(" ← ");
  return (
    <button
      type="button"
      onClick={onExpand}
      className="mt-2 font-mono text-[10px] text-ink-3 hover:text-ink-0 text-left block"
    >
      <span className="uppercase tracking-[0.14em] text-ink-3">§ provenance — </span>
      {parts.map((p, i) => (
        <span key={i}>
          {i > 0 && <span className="mx-1 text-ink-3">←</span>}
          <span className="text-ink-2">{p}</span>
        </span>
      ))}
    </button>
  );
}
