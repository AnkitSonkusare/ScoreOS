import type { ChatMessage, Citation } from "@/types/api";
import { formatDurationMs } from "@/utils/format";

export interface ExportChatPdfOptions {
  title: string;
  scopeLabel: string;
  modelName?: string | null;
  messages: ChatMessage[];
  containerEl: HTMLElement | null;
}

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function safeFileTitle(title: string): string {
  const clean = (title || "Study Session")
    .replace(/[\\/:*?"<>|]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 72);
  return `ScoreOS - ${clean || "Study Session"}`;
}

function collectHeadStyles(): string {
  const chunks: string[] = [];
  const nodes = document.head.querySelectorAll('link[rel="stylesheet"], style');
  nodes.forEach((node) => {
    if (node instanceof HTMLLinkElement && node.href) {
      chunks.push(`<link rel="stylesheet" href="${escapeHtml(node.href)}" />`);
    } else if (node instanceof HTMLStyleElement) {
      const safeCss = (node.textContent || "").replace(/<\/style/gi, "<\\/style");
      chunks.push(`<style>${safeCss}</style>`);
    }
  });
  return chunks.join("\n");
}

function sanitizeClonedProse(sourceEl: Element): string {
  const clone = sourceEl.cloneNode(true) as HTMLElement;
  clone.classList.remove("scoreos-streaming");

  // Strip interactive copy buttons / "code" bar chrome from fenced code blocks
  clone.querySelectorAll("div.group.relative").forEach((block) => {
    const pre = block.querySelector("pre");
    if (!pre) return;
    const wrapper = document.createElement("div");
    wrapper.className = "pdf-code-block";
    const clonedPre = pre.cloneNode(true) as HTMLElement;
    clonedPre.removeAttribute("style");
    wrapper.appendChild(clonedPre);
    block.replaceWith(wrapper);
  });

  // Replace hoverable citation buttons with crisp superscript editorial badges
  clone.querySelectorAll("button[aria-label^='Source ']").forEach((btn) => {
    const label = (btn.textContent || "").trim();
    const sup = document.createElement("sup");
    sup.className = "pdf-cite";
    sup.textContent = label;
    btn.replaceWith(sup);
  });

  // Remove any remaining buttons or interactive noise
  clone.querySelectorAll("button").forEach((btn) => btn.remove());

  return clone.innerHTML;
}

function buildUniqueSources(messages: ChatMessage[]): Citation[] {
  const seen = new Set<string>();
  const unique: Citation[] = [];
  for (const m of messages) {
    if (m.role !== "assistant") continue;
    for (const c of m.citations || []) {
      const key = `${c.document_id || c.filename}::${c.page_number ?? ""}::${c.chunk_id || c.excerpt.slice(0, 80)}`;
      if (seen.has(key)) continue;
      seen.add(key);
      unique.push(c);
    }
  }
  return unique;
}

function renderMessageBlock(m: ChatMessage, containerEl: HTMLElement | null): string {
  if (m.role === "user") {
    const attachmentsHtml = (m.attachments || [])
      .map((att) =>
        att.is_image
          ? `<img src="${escapeHtml(new URL(att.url, window.location.origin).href)}" alt="${escapeHtml(att.filename)}" class="pdf-att-img" />`
          : `<span class="pdf-att-pill">${escapeHtml(att.filename)}</span>`
      )
      .join("");

    return `
      <section class="pdf-msg pdf-msg-user">
        <div class="pdf-msg-label">You</div>
        ${attachmentsHtml ? `<div class="pdf-att-row">${attachmentsHtml}</div>` : ""}
        <div class="pdf-user-body">${escapeHtml(m.content)}</div>
      </section>
    `;
  }

  // Assistant turn: reuse live rendered .scoreos-prose DOM so KaTeX, tables, and code stay vector-crisp
  const proseNode = containerEl?.querySelector(
    `[data-message-id="${CSS.escape(m.id)}"] .scoreos-prose`
  );
  const bodyHtml = proseNode
    ? sanitizeClonedProse(proseNode)
    : `<p class="pdf-fallback-text">${escapeHtml(m.content).replace(/\n/g, "<br />")}</p>`;

  const metaParts: string[] = [];
  if (m.model_used) metaParts.push(escapeHtml(m.model_used));
  if (m.duration_ms != null) metaParts.push(escapeHtml(formatDurationMs(m.duration_ms)));
  if (m.retrieval_mode === "ai_knowledge") metaParts.push("AI Knowledge");
  else if (m.citations && m.citations.length > 0) {
    metaParts.push(`${m.citations.length} source${m.citations.length === 1 ? "" : "s"}`);
  }

  const citeRowHtml =
    m.citations && m.citations.length > 0
      ? `<div class="pdf-inline-refs">${m.citations
          .map(
            (c) =>
              `<span class="pdf-ref-chip"><b>[${c.citation_index}]</b> ${escapeHtml(c.filename)}${
                c.page_number != null ? ` · p.${c.page_number}` : ""
              }</span>`
          )
          .join("")}</div>`
      : "";

  return `
    <article class="pdf-msg pdf-msg-assistant">
      <div class="pdf-assistant-header">
        <span class="pdf-assistant-name">ScoreOS</span>
        ${metaParts.length ? `<span class="pdf-assistant-meta">${metaParts.join(" · ")}</span>` : ""}
      </div>
      <div class="scoreos-prose pdf-prose">${bodyHtml}</div>
      ${citeRowHtml}
    </article>
  `;
}

function buildPrintHtml(opts: ExportChatPdfOptions): string {
  const origin = window.location.origin;
  const docTitle = safeFileTitle(opts.title);
  const exportedAt = new Date().toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });

  const visibleMessages = opts.messages.filter(
    (m) => m.error_message !== "syllabus_gap_pending" && (m.content || m.attachments.length > 0)
  );
  const bodySections = visibleMessages
    .map((m) => renderMessageBlock(m, opts.containerEl))
    .join("\n");

  const sources = buildUniqueSources(visibleMessages);
  const sourcesHtml =
    sources.length > 0
      ? `
        <section class="pdf-appendix">
          <h2 class="pdf-appendix-title">Sources &amp; References</h2>
          <p class="pdf-appendix-sub">Retrieved excerpts cited across this study session.</p>
          <ol class="pdf-source-list">
            ${sources
              .map((c) => {
                const details = [
                  c.page_number != null ? `Page ${c.page_number}` : null,
                  c.subject_name ? escapeHtml(c.subject_name) : null,
                  c.section_title ? escapeHtml(c.section_title) : null,
                ]
                  .filter(Boolean)
                  .join(" · ");
                const excerpt = (c.excerpt || "").replace(/\s+/g, " ").trim().slice(0, 320);
                return `
                  <li class="pdf-source-item">
                    <div class="pdf-source-head">
                      <strong>${escapeHtml(c.filename)}</strong>
                      ${details ? `<span class="pdf-source-meta">${details}</span>` : ""}
                    </div>
                    ${excerpt ? `<p class="pdf-source-excerpt">${escapeHtml(excerpt)}${c.excerpt.length > 320 ? "…" : ""}</p>` : ""}
                  </li>
                `;
              })
              .join("")}
          </ol>
        </section>
      `
      : "";

  const headStyles = collectHeadStyles();

  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <base href="${escapeHtml(origin)}/" />
  <title>${escapeHtml(docTitle)}</title>
  ${headStyles}
  <style>
    @page {
      size: A4;
      margin: 15mm 14mm 17mm 14mm;
    }

    *, *::before, *::after {
      box-sizing: border-box;
    }

    html, body {
      margin: 0 !important;
      padding: 0 !important;
      background: #ffffff !important;
      color: #111827 !important;
      font-family: "Inter", "Segoe UI", system-ui, -apple-system, sans-serif !important;
      font-size: 10.5pt !important;
      line-height: 1.58 !important;
      -webkit-print-color-adjust: exact !important;
      print-color-adjust: exact !important;
      height: auto !important;
      overflow: visible !important;
    }

    .pdf-page {
      width: 100%;
      max-width: 182mm;
      margin: 0 auto;
    }

    .pdf-header {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 16px;
      padding-bottom: 14px;
      margin-bottom: 18px;
      border-bottom: 1.5px solid #e2e8f0;
    }

    .pdf-brand {
      display: flex;
      align-items: center;
      gap: 10px;
      margin-bottom: 8px;
    }

    .pdf-logo {
      width: 28px;
      height: 28px;
      border-radius: 999px;
      border: 1px solid #cbd5e1;
      object-fit: cover;
    }

    .pdf-brand-name {
      font-size: 12pt;
      font-weight: 700;
      letter-spacing: -0.02em;
      color: #0f172a;
    }

    .pdf-brand-tag {
      font-size: 7.5pt;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: #64748b;
    }

    .pdf-title {
      margin: 0;
      font-size: 17pt;
      line-height: 1.22;
      font-weight: 700;
      letter-spacing: -0.025em;
      color: #0f172a;
    }

    .pdf-meta-strip {
      display: flex;
      flex-wrap: wrap;
      gap: 6px 12px;
      margin-top: 8px;
      font-size: 8.5pt;
      color: #475569;
    }

    .pdf-pill {
      display: inline-flex;
      align-items: center;
      padding: 2px 8px;
      border-radius: 999px;
      border: 1px solid #cbd5e1;
      background: #f8fafc;
      color: #1e293b;
      font-weight: 500;
      font-size: 8pt;
    }

    .pdf-msg {
      margin-bottom: 14px;
    }

    .pdf-msg-user {
      padding: 10px 13px;
      border-radius: 10px;
      background: #f1f5f9;
      border: 1px solid #e2e8f0;
      border-left: 3px solid #2563eb;
      break-inside: avoid;
      page-break-inside: avoid;
    }

    .pdf-msg-label {
      font-size: 7.5pt;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: #2563eb;
      margin-bottom: 3px;
    }

    .pdf-user-body {
      font-size: 10pt;
      line-height: 1.5;
      color: #0f172a;
      white-space: pre-wrap;
      word-break: break-word;
    }

    .pdf-att-row {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin: 6px 0;
    }

    .pdf-att-img {
      max-height: 180px;
      max-width: 100%;
      border-radius: 8px;
      border: 1px solid #cbd5e1;
      object-fit: contain;
    }

    .pdf-att-pill {
      font-size: 8pt;
      padding: 2px 8px;
      border-radius: 999px;
      border: 1px solid #cbd5e1;
      background: #ffffff;
      color: #334155;
    }

    .pdf-msg-assistant {
      padding: 8px 2px 14px 2px;
      border-bottom: 1px solid #f1f5f9;
    }

    .pdf-assistant-header {
      display: flex;
      align-items: baseline;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 6px;
      break-after: avoid;
      page-break-after: avoid;
    }

    .pdf-assistant-name {
      font-size: 9pt;
      font-weight: 700;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      color: #0f172a;
    }

    .pdf-assistant-meta {
      font-size: 8pt;
      color: #64748b;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }

    /* Override ScoreOS prose tokens for crisp light-paper typography */
    .pdf-prose {
      color: #1e293b !important;
      font-size: 10pt !important;
      line-height: 1.6 !important;
    }

    .pdf-prose h1, .pdf-prose h2, .pdf-prose h3, .pdf-prose h4 {
      color: #0f172a !important;
      font-weight: 700 !important;
      margin: 12px 0 5px !important;
      break-after: avoid;
      page-break-after: avoid;
    }

    .pdf-prose h1 { font-size: 14pt !important; }
    .pdf-prose h2 { font-size: 12.2pt !important; }
    .pdf-prose h3 { font-size: 10.8pt !important; }

    .pdf-prose p, .pdf-prose ul, .pdf-prose ol, .pdf-prose blockquote {
      margin: 0 0 8px !important;
      color: #1e293b !important;
    }

    .pdf-prose blockquote {
      border-left: 3px solid #94a3b8 !important;
      padding: 4px 10px !important;
      background: #f8fafc !important;
      color: #334155 !important;
      break-inside: avoid;
    }

    .pdf-prose .scoreos-table-wrap {
      margin: 10px 0 !important;
      border: 1px solid #cbd5e1 !important;
      border-radius: 8px !important;
      overflow: visible !important;
      box-shadow: none !important;
      background: #ffffff !important;
      break-inside: avoid;
      page-break-inside: avoid;
    }

    .pdf-prose table {
      width: 100% !important;
      border-collapse: collapse !important;
      margin: 0 !important;
      font-size: 9pt !important;
    }

    .pdf-prose th, .pdf-prose td {
      border: 1px solid #cbd5e1 !important;
      padding: 6px 8px !important;
      text-align: left !important;
      color: #0f172a !important;
      background: #ffffff !important;
      vertical-align: top;
    }

    .pdf-prose th {
      background: #f1f5f9 !important;
      font-weight: 600 !important;
    }

    .pdf-prose a {
      color: #1d4ed8 !important;
      text-decoration: underline;
    }

    .pdf-prose code:not(pre code) {
      background: #f1f5f9 !important;
      color: #0f172a !important;
      border: 1px solid #e2e8f0 !important;
      border-radius: 4px !important;
      padding: 1px 4px !important;
      font-size: 8.8pt !important;
    }

    /* Crisp light-paper code blocks (never dark ink blocks wasting toner) */
    .pdf-code-block {
      margin: 10px 0 !important;
      border: 1px solid #cbd5e1 !important;
      border-radius: 8px !important;
      background: #f8fafc !important;
      overflow: hidden !important;
      break-inside: avoid;
      page-break-inside: avoid;
    }

    .pdf-code-block pre {
      margin: 0 !important;
      padding: 10px 12px !important;
      background: #f8fafc !important;
      color: #0f172a !important;
      font-size: 8.4pt !important;
      line-height: 1.48 !important;
      white-space: pre-wrap !important;
      word-break: break-word !important;
      border: 0 !important;
    }

    .pdf-code-block pre code {
      background: transparent !important;
      border: 0 !important;
      padding: 0 !important;
      color: #0f172a !important;
    }

    /* Readable light highlight.js overrides */
    .pdf-code-block .hljs-comment,
    .pdf-code-block .hljs-quote { color: #64748b !important; font-style: italic; }
    .pdf-code-block .hljs-keyword,
    .pdf-code-block .hljs-selector-tag { color: #1d4ed8 !important; font-weight: 600; }
    .pdf-code-block .hljs-string,
    .pdf-code-block .hljs-attr { color: #047857 !important; }
    .pdf-code-block .hljs-number,
    .pdf-code-block .hljs-literal { color: #b45309 !important; }
    .pdf-code-block .hljs-title,
    .pdf-code-block .hljs-function { color: #0f766e !important; font-weight: 600; }
    .pdf-code-block .hljs-built_in,
    .pdf-code-block .hljs-type { color: #4338ca !important; }

    /* KaTeX math sharpness */
    .pdf-prose .katex {
      color: #0f172a !important;
      font-size: 1.04em !important;
    }

    .pdf-prose .katex-display {
      margin: 9px 0 !important;
      overflow: visible !important;
      break-inside: avoid;
      page-break-inside: avoid;
    }

    .pdf-cite {
      display: inline-block;
      margin: 0 1px;
      padding: 0 4px;
      border-radius: 999px;
      border: 1px solid #93c5fd;
      background: #eff6ff;
      color: #1d4ed8;
      font-size: 7pt;
      font-weight: 700;
      line-height: 1.35;
      vertical-align: super;
    }

    .pdf-inline-refs {
      display: flex;
      flex-wrap: wrap;
      gap: 4px 6px;
      margin-top: 8px;
      break-inside: avoid;
    }

    .pdf-ref-chip {
      display: inline-flex;
      gap: 3px;
      padding: 2px 7px;
      border-radius: 999px;
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      font-size: 7.5pt;
      color: #475569;
    }

    .pdf-ref-chip b { color: #1d4ed8; }

    .pdf-appendix {
      margin-top: 22px;
      padding-top: 14px;
      border-top: 1.5px solid #cbd5e1;
      break-inside: auto;
    }

    .pdf-appendix-title {
      margin: 0;
      font-size: 12.5pt;
      font-weight: 700;
      color: #0f172a;
      break-after: avoid;
    }

    .pdf-appendix-sub {
      margin: 2px 0 10px;
      font-size: 8.5pt;
      color: #64748b;
      break-after: avoid;
    }

    .pdf-source-list {
      margin: 0;
      padding-left: 18px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }

    .pdf-source-item {
      padding: 7px 10px;
      border-radius: 8px;
      border: 1px solid #e2e8f0;
      background: #f8fafc;
      break-inside: avoid;
      page-break-inside: avoid;
    }

    .pdf-source-head {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 6px;
      font-size: 8.8pt;
      color: #0f172a;
    }

    .pdf-source-meta {
      font-size: 8pt;
      color: #475569;
    }

    .pdf-source-excerpt {
      margin: 4px 0 0;
      font-size: 8.2pt;
      line-height: 1.45;
      color: #475569;
    }

    .pdf-footer {
      margin-top: 20px;
      padding-top: 8px;
      border-top: 1px solid #e2e8f0;
      display: flex;
      justify-content: space-between;
      font-size: 7.5pt;
      color: #94a3b8;
    }
  </style>
</head>
<body>
  <div class="pdf-page">
    <header class="pdf-header">
      <div>
        <div class="pdf-brand">
          <img src="${escapeHtml(origin)}/brand/scoreos-logo-light.png" alt="ScoreOS" class="pdf-logo" />
          <div>
            <div class="pdf-brand-name">ScoreOS</div>
            <div class="pdf-brand-tag">Local-First Academic Study Notes</div>
          </div>
        </div>
        <h1 class="pdf-title">${escapeHtml(opts.title || "Study Session")}</h1>
        <div class="pdf-meta-strip">
          <span class="pdf-pill">${escapeHtml(opts.scopeLabel || "Entire Library")}</span>
          ${opts.modelName ? `<span class="pdf-pill">${escapeHtml(opts.modelName)}</span>` : ""}
          <span>Exported ${escapeHtml(exportedAt)}</span>
          <span>${visibleMessages.length} message${visibleMessages.length === 1 ? "" : "s"}</span>
        </div>
      </div>
    </header>

    <main>
      ${bodySections}
    </main>

    ${sourcesHtml}

    <footer class="pdf-footer">
      <span>ScoreOS · Learn Smarter. Understand Deeper. Score Higher.</span>
      <span>${sources.length} unique source${sources.length === 1 ? "" : "s"} cited</span>
    </footer>
  </div>
</body>
</html>`;
}

export async function exportChatToPdf(opts: ExportChatPdfOptions): Promise<void> {
  const html = buildPrintHtml(opts);
  const iframe = document.createElement("iframe");
  iframe.setAttribute("aria-hidden", "true");
  iframe.setAttribute("sandbox", "allow-same-origin allow-modals");
  iframe.style.position = "fixed";
  iframe.style.right = "0";
  iframe.style.bottom = "0";
  iframe.style.width = "0";
  iframe.style.height = "0";
  iframe.style.border = "0";
  document.body.appendChild(iframe);

  const cleanup = () => {
    try {
      iframe.remove();
    } catch {
      // ignore already removed iframe
    }
  };

  await new Promise<void>((resolve) => {
    const win = iframe.contentWindow;
    const doc = win?.document;
    if (!win || !doc) {
      cleanup();
      resolve();
      return;
    }

    doc.open();
    doc.write(html);
    doc.close();

    const triggerPrint = async () => {
      try {
        // Wait for KaTeX webfonts and embedded attachment images (bounded so print never hangs)
        const waitFonts = doc.fonts?.ready?.catch(() => undefined) ?? Promise.resolve();
        const imgs = Array.from(doc.querySelectorAll("img"));
        const waitImgs = Promise.all(
          imgs.map((img) =>
            img.complete
              ? Promise.resolve()
              : new Promise<void>((res) => {
                  img.addEventListener("load", () => res(), { once: true });
                  img.addEventListener("error", () => res(), { once: true });
                })
          )
        );
        await Promise.race([
          Promise.all([waitFonts, waitImgs]),
          new Promise<void>((res) => window.setTimeout(res, 1400)),
        ]);

        win.addEventListener("afterprint", cleanup, { once: true });
        win.focus();
        win.print();
        window.setTimeout(cleanup, 60_000);
      } finally {
        resolve();
      }
    };

    window.setTimeout(() => {
      void triggerPrint();
    }, 120);
  });
}
