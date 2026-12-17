import { Fragment, useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";

interface CodeBlockProps {
  code: string;
  lang?: string;
  className?: string;
}

export function CodeBlock({ code, lang, className = "" }: CodeBlockProps) {
  const [copied, setCopied] = useState(false);

  function handleCopy() {
    navigator.clipboard?.writeText(code).then(
      () => {
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1500);
      },
      () => {}
    );
  }

  return (
    <div
      className={`rounded-lg border border-slate-800 bg-slate-950 text-slate-200 overflow-hidden ${className}`.trim()}
    >
      <div className="flex items-center justify-between px-3 py-1.5 border-b border-slate-800/90 bg-slate-900/70">
        <span className="text-[11px] font-mono text-slate-400 uppercase tracking-wide">
          {lang || "shell"}
        </span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 text-[11px] text-slate-300 hover:text-white px-1.5 py-0.5 rounded hover:bg-slate-800 transition-colors"
          title="复制代码"
        >
          {copied ? (
            <>
              <Check className="w-3 h-3 text-emerald-400" />
              <span className="text-emerald-400">已复制</span>
            </>
          ) : (
            <>
              <Copy className="w-3 h-3" />
              <span>复制</span>
            </>
          )}
        </button>
      </div>
      <pre className="p-3 text-xs font-mono leading-relaxed overflow-x-auto">
        <code>{code}</code>
      </pre>
    </div>
  );
}

function renderInline(text: string): ReactNode[] {
  const parts = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("`") && part.endsWith("`") && part.length >= 2) {
      return (
        <code key={idx} className="inline-code">
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("**") && part.endsWith("**") && part.length >= 4) {
      return (
        <strong key={idx} className="font-semibold text-[var(--text-primary)]">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return <Fragment key={idx}>{part}</Fragment>;
  });
}

function renderTextBlocks(text: string, keyPrefix: string): ReactNode[] {
  const blocks = text.trim().split(/\n{2,}/).filter(Boolean);
  return blocks.map((block, bIdx) => {
    const lines = block.split("\n");
    const isUl = lines.every((l) => /^\s*[-*]\s+/.test(l));
    const isOl = lines.every((l) => /^\s*\d+\.\s+/.test(l));

    if (isUl) {
      return (
        <ul key={`${keyPrefix}-ul-${bIdx}`} className="list-disc pl-5 space-y-1">
          {lines.map((l, i) => (
            <li key={i}>{renderInline(l.replace(/^\s*[-*]\s+/, ""))}</li>
          ))}
        </ul>
      );
    }
    if (isOl) {
      return (
        <ol key={`${keyPrefix}-ol-${bIdx}`} className="list-decimal pl-5 space-y-1">
          {lines.map((l, i) => (
            <li key={i}>{renderInline(l.replace(/^\s*\d+\.\s+/, ""))}</li>
          ))}
        </ol>
      );
    }

    return (
      <p key={`${keyPrefix}-p-${bIdx}`} className="leading-relaxed">
        {lines.map((l, i) => (
          <Fragment key={i}>
            {i > 0 && <br />}
            {renderInline(l)}
          </Fragment>
        ))}
      </p>
    );
  });
}

export function SimpleMarkdown({ content, className = "" }: { content: string; className?: string }) {
  const segments = content.split(/(```[\w-]*\n[\s\S]*?\n```|```[\w-]*\n[\s\S]*?```)/g);

  return (
    <div className={`space-y-2.5 text-xs text-[var(--text-muted)] ${className}`.trim()}>
      {segments.map((seg, idx) => {
        if (!seg.trim()) return null;
        const fence = seg.match(/^```([\w-]*)\n([\s\S]*?)\n?```$/);
        if (fence) {
          return <CodeBlock key={`code-${idx}`} lang={fence[1] || "bash"} code={fence[2].trimEnd()} />;
        }
        return <Fragment key={`txt-${idx}`}>{renderTextBlocks(seg, `seg-${idx}`)}</Fragment>;
      })}
    </div>
  );
}
