import React from "react";
import ReactMarkdown from "react-markdown";

/** Module-level constant — never recreated on render. */
export const mdComponents = {
  p: ({ children }: { children?: React.ReactNode }) => <p className="mb-2 last:mb-0">{children}</p>,
  strong: ({ children }: { children?: React.ReactNode }) => <strong className="text-[#e0e0e0] font-semibold">{children}</strong>,
  em: ({ children }: { children?: React.ReactNode }) => <em className="text-[#ccc] italic">{children}</em>,
  h1: ({ children }: { children?: React.ReactNode }) => <h1 className="text-[16px] font-semibold text-[#e0e0e0] mb-2 mt-3">{children}</h1>,
  h2: ({ children }: { children?: React.ReactNode }) => <h2 className="text-[15px] font-semibold text-[#e0e0e0] mb-1.5 mt-2">{children}</h2>,
  h3: ({ children }: { children?: React.ReactNode }) => <h3 className="text-[14px] font-semibold text-[#ddd] mb-1 mt-2">{children}</h3>,
  ul: ({ children }: { children?: React.ReactNode }) => <ul className="list-disc list-inside mb-2 space-y-0.5">{children}</ul>,
  ol: ({ children }: { children?: React.ReactNode }) => <ol className="list-decimal list-inside mb-2 space-y-0.5">{children}</ol>,
  li: ({ children }: { children?: React.ReactNode }) => <li className="text-[#bbb]">{children}</li>,
  code: ({ children, className }: { children?: React.ReactNode; className?: string }) => {
    if (className) {
      return <pre className="bg-[#111] border border-[#1e1e1e] rounded-md px-3 py-2 mb-2 overflow-x-auto text-[12px] text-[#aaa] font-mono"><code>{children}</code></pre>;
    }
    return <code className="bg-[#161616] text-[#ccc] px-1 py-0.5 rounded text-[13px] font-mono">{children}</code>;
  },
  a: ({ href, children }: { href?: string; children?: React.ReactNode }) => <a href={href} target="_blank" rel="noopener noreferrer" className="text-[#888] underline underline-offset-2 hover:text-[#bbb] transition-colors">{children}</a>,
  blockquote: ({ children }: { children?: React.ReactNode }) => <blockquote className="border-l-2 border-[#333] pl-3 text-[#888] mb-2">{children}</blockquote>,
  hr: () => <hr className="border-[#1e1e1e] my-3" />,

  // Tables
  table: ({ children }: { children?: React.ReactNode }) => (
    <div className="overflow-x-auto mb-3 rounded-lg border border-[#1e1e1e]">
      <table className="w-full text-[12px] border-collapse">{children}</table>
    </div>
  ),
  thead: ({ children }: { children?: React.ReactNode }) => (
    <thead className="bg-[#111]">{children}</thead>
  ),
  tbody: ({ children }: { children?: React.ReactNode }) => (
    <tbody>{children}</tbody>
  ),
  tr: ({ children }: { children?: React.ReactNode }) => (
    <tr className="border-b border-[#1a1a1a] last:border-b-0">{children}</tr>
  ),
  th: ({ children }: { children?: React.ReactNode }) => (
    <th className="text-left text-[10px] font-medium uppercase tracking-wider text-[#555] px-3 py-2">{children}</th>
  ),
  td: ({ children }: { children?: React.ReactNode }) => (
    <td className="text-[12px] text-[#bbb] px-3 py-2">{children}</td>
  ),
};

/** Pre-wired react-markdown renderer using the project's component overrides. */
export function Markdown({ children }: { children: string }) {
  return (
    <ReactMarkdown components={mdComponents}>
      {children}
    </ReactMarkdown>
  );
}

