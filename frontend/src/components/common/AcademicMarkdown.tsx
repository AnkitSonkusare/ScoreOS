import React, { useMemo, useState } from "react";
import { createPortal } from "react-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import rehypeHighlight from "rehype-highlight";
import { Check, Copy, FileText } from "lucide-react";
import type { Citation } from "@/types/api";
import { cn } from "@/utils/cn";

const _LATEX_ENV_RE =
  /(^|\n)[ \t]*(\\begin\{(?:align\*?|aligned|equation\*?|gather\*?|bmatrix|pmatrix|vmatrix|matrix|cases|split)\}[\s\S]*?\\end\{(?:align\*?|aligned|equation\*?|gather\*?|bmatrix|pmatrix|vmatrix|matrix|cases|split)\})[ \t]*(?=\n|$)/g;

/**
 * Escapes bare `|` and `\|` inside inline math spans on Markdown table rows
 * (`remark-gfm` otherwise splits `$|\psi\rangle$` or `$|\alpha|^2$` across columns
 * and rejects the entire table, collapsing it into raw pipe text!).
 */
function repairMarkdownTables(text: string): string {
  // 1. Restore collapsed single-line tables like: | A | B | |---|---| | 1 | 2 |
  let out = text.replace(
    /(\|[^\n|]+(?:\|[^\n|]+)+\|)[ \t]+(\|(?:\s*:?-{2,}:?\s*\|)+)/g,
    "$1\n$2"
  );
  // Restore collapsed data rows right after a table separator row or previous row (`| |`)
  out = out.replace(/(\|[ \t]*:?-{2,}:?[ \t]*\|(?:\s*:?-{2,}:?\s*\|)*)[ \t]+(\|)/g, "$1\n$2");

  // 2. Process line by line: rewrite `$...$` pipes on any row containing pipes
  const lines = out.split("\n");
  const isSepLine = (ln: string) =>
    /^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*(?::?-{2,}:?\s*\|?)?\s*$/.test(ln) && ln.includes("-");

  // Split any remaining single-line multi-row sequence after a separator line
  const expanded: string[] = [];
  for (let i = 0; i < lines.length; i++) {
    const ln = lines[i];
    if (
      i > 0 &&
      isSepLine(expanded[expanded.length - 1] || "") &&
      ln.includes("| |") &&
      ln.trim().startsWith("|")
    ) {
      const subRows = ln.split(/\|[ \t]+\|/).map((part, idx, arr) => {
        let row = part.trim();
        if (idx > 0 && !row.startsWith("|")) row = `| ${row}`;
        if (idx < arr.length - 1 && !row.endsWith("|")) row = `${row} |`;
        return row;
      });
      expanded.push(...subRows);
      continue;
    }
    expanded.push(ln);
  }

  const fixedLines: string[] = [];
  for (let i = 0; i < expanded.length; i++) {
    const ln = expanded[i];
    const trimmed = ln.trim();
    const looksLikeTableRow =
      trimmed.startsWith("|") && trimmed.endsWith("|") && trimmed.length > 2;
    const prevIsTable =
      fixedLines.length > 0 &&
      fixedLines[fixedLines.length - 1].trim().startsWith("|") &&
      fixedLines[fixedLines.length - 1].trim().endsWith("|");
    const nextIsTable =
      i + 1 < expanded.length &&
      expanded[i + 1].trim().startsWith("|") &&
      expanded[i + 1].trim().endsWith("|");

    if (looksLikeTableRow && !isSepLine(trimmed)) {
      // Ensure blank line before table start
      if (!prevIsTable && fixedLines.length > 0 && fixedLines[fixedLines.length - 1].trim() !== "") {
        fixedLines.push("");
      }
      // Replace `\|` -> `\Vert` and unescaped `|` -> `\vert` strictly inside inline `$...$`
      const safeLine = ln.replace(/(?<!\\)\$(?!\$)((?:\\.|[^$\n\\])+?)(?<!\\)\$/g, (_m, inner: string) => {
        const cleaned = inner.replace(/\\\|/g, " \\Vert ").replace(/(?<!\\)\|/g, " \\vert ");
        return `$${cleaned}$`;
      });
      fixedLines.push(safeLine);
      // Ensure blank line after table end
      if (!nextIsTable && i + 1 < expanded.length && expanded[i + 1].trim() !== "") {
        fixedLines.push("");
      }
    } else {
      if (isSepLine(trimmed)) {
        fixedLines.push(ln);
        if (!nextIsTable && i + 1 < expanded.length && expanded[i + 1].trim() !== "") {
          fixedLines.push("");
        }
      } else {
        fixedLines.push(ln);
      }
    }
  }
  return fixedLines.join("\n");
}

/**
 * Pulls trailing citations like `\text{ [3]}` or `\quad [1]` out of display math
 * `$$...$$` so they render as clickable superscript badges beside the equation instead
 * of awkward raw `[3]` text inside KaTeX math italics.
 */
function hoistCitationsFromDisplayMath(text: string): string {
  return text.replace(/\$\$([\s\S]*?)\$\$/g, (_full, body: string) => {
    const hoisted: string[] = [];
    const cleaned = body.replace(
      /(?:\\q?quad|\s)*\\text\{\s*(\[\d+(?:\s*,\s*\d+)*\])\s*\}\s*$/g,
      (_m, cite: string) => {
        hoisted.push(cite);
        return "";
      }
    );
    if (hoisted.length === 0) return `$$${body}$$`;
    return `$$${cleaned.trimEnd()}$$\n${hoisted.join(" ")}`;
  });
}

/**
 * Normalizes math delimiters, GFM table pipes inside math, citations inside display
 * equations, and Markdown spacing across LLM / Vision outputs so every page, chunk,
 * and chat answer renders beautifully via KaTeX & GFM.
 * Leaves fenced code blocks and inline code untouched.
 */
export function normalizeAcademicMarkdown(raw: string): string {
  if (!raw) return "";
  const input = raw.replace(/\r\n/g, "\n");

  // Split out fenced code blocks so we never mutate code snippets
  const parts = input.split(/(```[\s\S]*?```)/g);
  return parts
    .map((part) => {
      if (part.startsWith("```")) return part;

      // Split out inline code spans too
      const inlineParts = part.split(/(`[^`\n]*`)/g);
      const normalized = inlineParts
        .map((seg) => {
          if (seg.startsWith("`") && seg.endsWith("`")) return seg;

          let s = seg;
          // Convert stray HTML line breaks and entities from Vision/table exports into clean Markdown
          s = s.replace(/<br\s*\/?>/gi, "\n");
          s = s.replace(/&nbsp;|&#0*160;|&#x0*a0;/gi, " ");
          // Clean literal escaped asterisks inside prose/bold (e.g., **AND \* (NOT ⊗ OR)**)
          const nonMathParts = s.split(/(\$\$[\s\S]*?\$\$|\$[^$\n]+\$)/g);
          s = nonMathParts
            .map((chunk) => {
              if (chunk.startsWith("$")) return chunk;
              return chunk.replace(/\\\*/g, "∗");
            })
            .join("");
          // Convert LaTeX block delimiters \[ ... \] -> $$ ... $$ with blank lines
          s = s.replace(/\\\[([\s\S]*?)\\\]/g, (_m, expr: string) => {
            return `\n\n$$\n${expr.trim()}\n$$\n\n`;
          });
          // Convert LaTeX inline delimiters \( ... \) -> $...$
          s = s.replace(/\\\(([\s\S]*?)\\\)/g, (_m, expr: string) => {
            const inner = expr.trim();
            return inner ? `$${inner}$` : "";
          });
          // Wrap bare LaTeX math environments in $$...$$ when not already inside math
          const mathSplit = s.split(/(\$\$[\s\S]*?\$\$)/g);
          s = mathSplit
            .map((chunk) => {
              if (chunk.startsWith("$$")) return chunk;
              return chunk.replace(_LATEX_ENV_RE, (_m, lead: string, env: string) => `${lead}\n$$\n${env}\n$$\n`);
            })
            .join("");
          // Move \text{ [N]} citations outside $$...$$ equations
          s = hoistCitationsFromDisplayMath(s);
          // Ensure headings after tight text have a blank line
          s = s.replace(/([^\n])\n(#{1,6}\s+)/g, "$1\n\n$2");
          return s;
        })
        .join("");

      return repairMarkdownTables(normalized).replace(/\n{3,}/g, "\n\n");
    })
    .join("");
}

/**
 * Replaces compact bracket citation references like [1], [2], [1, 2] outside
 * code/math with special markdown links `#cite-N` so ReactMarkdown can render
 * hoverable numbered superscript badges instead of noisy inline text.
 */
function injectCitationLinks(md: string, validIndices: Set<number>): string {
  if (validIndices.size === 0) return md;
  const parts = md.split(/(```[\s\S]*?```|`[^`\n]*`|\$\$[\s\S]*?\$\$|\$[^$\n]+\$)/g);
  return parts
    .map((part) => {
      if (part.startsWith("```") || part.startsWith("`") || part.startsWith("$")) {
        return part;
      }
      // Match [1] or [1, 2] (not followed by '(' which is already a markdown link)
      return part.replace(/\[(\d+(?:\s*,\s*\d+)*)\](?!\()/g, (full, nums: string) => {
        const list = nums
          .split(",")
          .map((n) => Number(n.trim()))
          .filter((n) => validIndices.has(n));
        if (list.length === 0) return full;
        return list.map((n) => `[${n}](#scoreos-cite-${n})`).join("");
      });
    })
    .join("");
}

function extractTextContent(node: React.ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(extractTextContent).join("");
  if (React.isValidElement(node)) {
    const props = node.props as { children?: React.ReactNode };
    return extractTextContent(props.children);
  }
  return "";
}

function CodeBlock({
  children,
  ...props
}: React.HTMLAttributes<HTMLPreElement>) {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    const text = extractTextContent(children).replace(/\n$/, "");
    navigator.clipboard.writeText(text).catch(() => undefined);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };

  return (
    <div className="group relative my-3 overflow-hidden rounded-[12px] border border-white/10 bg-[#0d111a]">
      <div className="flex items-center justify-between border-b border-white/8 bg-white/[0.03] px-3.5 py-1.5 text-[10.5px] font-mono text-[#9aa5b8]">
        <span>code</span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10.5px] hover:bg-white/10 hover:text-white cursor-pointer transition-colors"
        >
          {copied ? (
            <>
              <Check className="h-3 w-3 text-emerald-400" /> Copied
            </>
          ) : (
            <>
              <Copy className="h-3 w-3" /> Copy
            </>
          )}
        </button>
      </div>
      <pre {...props} className="!m-0 !rounded-none !border-0 !bg-transparent !px-4 !py-3 overflow-x-auto">
        {children}
      </pre>
    </div>
  );
}

function InlineCitationBadge({
  citation,
  onSelect,
}: {
  citation: Citation;
  onSelect?: (citation: Citation) => void;
}) {
  const [coords, setCoords] = useState<{ top: number; left: number } | null>(null);

  const show = (e: React.MouseEvent<HTMLButtonElement> | React.FocusEvent<HTMLButtonElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const width = 320;
    const left = Math.max(12, Math.min(rect.left + rect.width / 2 - width / 2, window.innerWidth - width - 12));
    const flipAbove = rect.bottom + 180 > window.innerHeight;
    const top = flipAbove ? Math.max(12, rect.top - 168) : rect.bottom + 8;
    setCoords({ top, left });
  };

  const hide = () => setCoords(null);

  return (
    <>
      <button
        type="button"
        onMouseEnter={show}
        onMouseLeave={hide}
        onFocus={show}
        onBlur={hide}
        onClick={() => onSelect?.(citation)}
        aria-label={`Source ${citation.citation_index}: ${citation.filename}${citation.page_number ? `, page ${citation.page_number}` : ""}`}
        className="inline-flex h-[18px] min-w-[18px] align-super mx-[1.5px] items-center justify-center rounded-full border border-[var(--accent-primary)]/35 bg-[var(--accent-primary-soft)] px-1 font-mono text-[9.5px] font-semibold leading-none text-[var(--accent-primary)] hover:bg-[var(--accent-primary)] hover:text-[var(--accent-primary-fg)] transition-colors cursor-pointer"
      >
        {citation.citation_index}
      </button>
      {coords &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            style={{ position: "fixed", top: coords.top, left: coords.left, width: 320, zIndex: 90 }}
            className="pointer-events-none rounded-[14px] border border-[var(--border-default)] bg-[var(--surface-elevated)] p-3 shadow-[var(--shadow-lg)] space-y-1.5"
          >
            <div className="flex items-start gap-2">
              <FileText className="h-3.5 w-3.5 mt-0.5 text-[var(--accent-primary)] shrink-0" />
              <div className="min-w-0">
                <p className="text-[11.5px] font-semibold text-[var(--text-primary)] truncate">
                  [{citation.citation_index}] {citation.filename}
                </p>
                <p className="text-[10.5px] text-[var(--text-tertiary)]">
                  {citation.page_number != null ? `Page ${citation.page_number}` : "Document excerpt"}
                  {citation.subject_name ? ` · ${citation.subject_name}` : ""}
                  {citation.section_title ? ` · ${citation.section_title}` : ""}
                </p>
              </div>
            </div>
            {citation.excerpt && (
              <div className="max-h-24 overflow-hidden border-t border-[var(--border-subtle)] pt-1.5">
                <AcademicMarkdown
                  content={citation.excerpt}
                  className="text-[11px] leading-[1.45] text-[var(--text-secondary)]"
                />
              </div>
            )}
          </div>,
          document.body
        )}
    </>
  );
}

export function stabilizeStreamingMarkdown(raw: string): string {
  let s = raw;
  // Temporarily balance unclosed fenced code blocks so layout doesn't jump mid-stream
  const fenceMatches = s.match(/```/g);
  if (fenceMatches && fenceMatches.length % 2 === 1) {
    s += "\n```";
  }
  // Temporarily balance unclosed display math $$ blocks so KaTeX doesn't glitch mid-equation
  const blockMathMatches = s.match(/\$\$/g);
  if (blockMathMatches && blockMathMatches.length % 2 === 1) {
    s += "\n$$";
  }
  return s;
}

export function AcademicMarkdown({
  content,
  className,
  citations,
  onCitationClick,
  streaming = false,
  inline = false,
}: {
  content: string;
  className?: string;
  citations?: Citation[];
  onCitationClick?: (citation: Citation) => void;
  streaming?: boolean;
  inline?: boolean;
}) {
  const citationMap = useMemo(() => {
    const map = new Map<number, Citation>();
    for (const c of citations ?? []) map.set(c.citation_index, c);
    return map;
  }, [citations]);

  const prepared = useMemo(() => {
    const base = streaming ? stabilizeStreamingMarkdown(content) : content;
    const normalized = normalizeAcademicMarkdown(base);
    if (citationMap.size === 0) return normalized;
    return injectCitationLinks(normalized, new Set(citationMap.keys()));
  }, [content, citationMap, streaming]);

  const Tag = inline ? "span" : "div";

  return (
    <Tag
      className={cn(
        inline
          ? "scoreos-prose-inline break-words [&_p]:inline [&_p]:m-0"
          : "scoreos-prose break-words",
        streaming && "scoreos-streaming",
        className
      )}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[[rehypeKatex, { throwOnError: false, strict: "ignore" }], rehypeHighlight]}
        components={{
          pre: ({ node: _node, ...props }) => <CodeBlock {...props} />,
          table: ({ node: _node, children, ...props }) => (
            <div className="scoreos-table-wrap">
              <table {...props}>{children}</table>
            </div>
          ),
          a: ({ href, children, ...props }) => {
            if (href && href.startsWith("#scoreos-cite-")) {
              const num = Number(href.replace("#scoreos-cite-", ""));
              const found = citationMap.get(num);
              if (found) {
                return (
                  <InlineCitationBadge
                    citation={found}
                    onSelect={onCitationClick}
                  />
                );
              }
            }
            const safeHref =
              href &&
              (/^(https?:|mailto:|#)/i.test(href.trim()) || href.trim().startsWith("/"))
                ? href
                : undefined;
            return (
              <a
                href={safeHref}
                target="_blank"
                rel="noopener noreferrer"
                className="text-[var(--accent-primary)] hover:underline"
                {...props}
              >
                {children}
              </a>
            );
          },
        }}
      >
        {prepared}
      </ReactMarkdown>
    </Tag>
  );
}
