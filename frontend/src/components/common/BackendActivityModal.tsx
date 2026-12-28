import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  AlertTriangle,
  Archive,
  BookOpen,
  Check,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  FileText,
  FolderCheck,
  Loader2,
  Lock,
  Search,
  ShieldCheck,
  Sparkles,
  Upload,
  X,
} from "lucide-react";
import { ScoreOSLogoMark } from "@/components/common/BrandLogo";
import { Button } from "@/components/ui/Button";
import { ProgressBar } from "@/components/ui/Primitives";
import { useAppStore, type ActiveBackendTask } from "@/stores/useAppStore";
import { cn } from "@/utils/cn";
import { formatBytes, formatDurationMs } from "@/utils/format";

interface FlowNodeSpec {
  key: string;
  num: string;
  label: string;
  shortDesc: string;
  techTag: string;
  icon: React.FC<{ className?: string }>;
}

const DOC_FLOW: FlowNodeSpec[] = [
  {
    key: "uploading",
    num: "01",
    label: "Upload",
    shortDesc: "Stream file locally",
    techTag: "POST /upload",
    icon: Upload,
  },
  {
    key: "queued",
    num: "02",
    label: "Validate",
    shortDesc: "Type & duplicate check",
    techTag: "MIME · SHA-256",
    icon: ShieldCheck,
  },
  {
    key: "extracting",
    num: "03",
    label: "Vision Read",
    shortDesc: "Render pages & read",
    techTag: "Image → Vision",
    icon: FileText,
  },
  {
    key: "chunking",
    num: "04",
    label: "Chunk",
    shortDesc: "Split into study pieces",
    techTag: "Overlap Split",
    icon: BookOpen,
  },
  {
    key: "indexing",
    num: "05",
    label: "Index",
    shortDesc: "Keyword + vector store",
    techTag: "FTS5 · Qdrant",
    icon: Database,
  },
  {
    key: "completed",
    num: "06",
    label: "Ready",
    shortDesc: "Search & chat enabled",
    techTag: "SQLite WAL",
    icon: FolderCheck,
  },
];

const CHAT_FLOW: FlowNodeSpec[] = [
  {
    key: "preparing",
    num: "01",
    label: "Scope",
    shortDesc: "Parse query & filter",
    techTag: "lib/subj/unit",
    icon: Sparkles,
  },
  {
    key: "retrieving",
    num: "02",
    label: "Retrieve",
    shortDesc: "Search matching notes",
    techTag: "BM25 + RRF",
    icon: Search,
  },
  {
    key: "assembling",
    num: "03",
    label: "Context",
    shortDesc: "Rank top-k excerpts",
    techTag: "Token Budget",
    icon: BookOpen,
  },
  {
    key: "generating",
    num: "04",
    label: "Generate",
    shortDesc: "Stream cited answer",
    techTag: "SSE · OpenAI",
    icon: Cpu,
  },
  {
    key: "completed",
    num: "05",
    label: "Cited",
    shortDesc: "Render math & sources",
    techTag: "KaTeX · DB",
    icon: CheckCircle2,
  },
];

const BACKUP_FLOW: FlowNodeSpec[] = [
  {
    key: "packing",
    num: "01",
    label: "Snapshot",
    shortDesc: "Gather DB & uploads",
    techTag: "SQLite + FS",
    icon: FolderCheck,
  },
  {
    key: "zipping",
    num: "02",
    label: "Archive",
    shortDesc: "Compress without keys",
    techTag: "ZIP Deflate",
    icon: Archive,
  },
  {
    key: "completed",
    num: "03",
    label: "Stored",
    shortDesc: "Ready to download",
    techTag: "data/backups",
    icon: CheckCircle2,
  },
];

const PYQ_FLOW: FlowNodeSpec[] = [
  {
    key: "source",
    num: "01",
    label: "Source",
    shortDesc: "Library, file, or text",
    techTag: "PYQ Input",
    icon: Upload,
  },
  {
    key: "read",
    num: "02",
    label: "Read Pages",
    shortDesc: "Reuse notes or Vision",
    techTag: "0× / Vision",
    icon: FileText,
  },
  {
    key: "extract",
    num: "03",
    label: "Extract",
    shortDesc: "Split Qs, parts & marks",
    techTag: "Table / AI",
    icon: Sparkles,
  },
  {
    key: "audit",
    num: "04",
    label: "Audit",
    shortDesc: "Check marks & orphans",
    techTag: "Rule Engine",
    icon: ShieldCheck,
  },
  {
    key: "embed",
    num: "05",
    label: "Embed",
    shortDesc: "Local PYQ vectors",
    techTag: "FastEmbed",
    icon: Database,
  },
  {
    key: "cluster",
    num: "06",
    label: "Cluster",
    shortDesc: "Cross-paper repeats",
    techTag: "No 1-paper",
    icon: CheckCircle2,
  },
];

function getFlow(task: ActiveBackendTask): FlowNodeSpec[] {
  if (task.kind === "chat") return CHAT_FLOW;
  if (task.kind === "backup") return BACKUP_FLOW;
  if (task.kind === "pyq") return PYQ_FLOW;
  return DOC_FLOW;
}

function resolveActiveIndex(task: ActiveBackendTask, steps: FlowNodeSpec[]): number {
  if (task.done || task.stageKey === "completed") return steps.length - 1;
  const k = task.stageKey.toLowerCase();
  if (k === "processing" || k === "uploaded") return 1;
  const idx = steps.findIndex((s) => s.key === k);
  return idx >= 0 ? idx : 0;
}

function FlowConnector({ state }: { state: "done" | "active" | "pending" }) {
  return (
    <div className="hidden md:flex items-center justify-center w-6 lg:w-8 shrink-0 -mx-0.5">
      <div className="relative h-[2px] w-full rounded-full bg-[var(--border-default)] overflow-hidden">
        {state === "done" && (
          <div className="absolute inset-0 bg-[var(--status-success)]/70" />
        )}
        {state === "active" && (
          <motion.span
            animate={{ x: ["-100%", "220%"] }}
            transition={{ duration: 1.15, repeat: Infinity, ease: "easeInOut" }}
            className="absolute inset-y-0 w-5 rounded-full bg-gradient-to-r from-transparent via-[var(--accent-primary)] to-transparent"
          />
        )}
      </div>
      <span
        className={cn(
          "h-0 w-0 border-y-[4px] border-y-transparent border-l-[5px] -ml-[1px]",
          state === "done"
            ? "border-l-[var(--status-success)]/80"
            : state === "active"
            ? "border-l-[var(--accent-primary)]"
            : "border-l-[var(--border-strong)]"
        )}
      />
    </div>
  );
}

/**
 * Floating bottom-left mini progress pill + compact ONE-PAGE horizontal flowchart popup.
 * Zero scrolling on desktop/laptop — balances plain English with light technical tags.
 */
export function BackendActivityCenter() {
  const { activeTask, processModalOpen, setProcessModalOpen, setActiveTask } = useAppStore();
  const [nowMs, setNowMs] = useState(() => Date.now());

  const activeWorking = Boolean(activeTask && !activeTask.done && !activeTask.error);
  useEffect(() => {
    if (!activeWorking) return;
    setNowMs(Date.now());
    const id = window.setInterval(() => setNowMs(Date.now()), 250);
    return () => window.clearInterval(id);
  }, [activeWorking, activeTask?.id]);

  useEffect(() => {
    if (!processModalOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setProcessModalOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [processModalOpen, setProcessModalOpen]);

  if (!activeTask) return null;

  const steps = getFlow(activeTask);
  const currentIdx = resolveActiveIndex(activeTask, steps);
  const isWorking = !activeTask.done && !activeTask.error;
  const pct = Math.round(activeTask.done && !activeTask.error ? 100 : Math.min(100, Math.max(0, activeTask.progress)));
  const activeStep = steps[currentIdx] ?? steps[0];
  const elapsedMs =
    activeTask.durationMs ??
    (activeTask.startedAt
      ? Math.max(0, (activeTask.finishedAt ?? nowMs) - activeTask.startedAt)
      : null);
  const elapsedLabel = elapsedMs != null ? formatDurationMs(elapsedMs) : null;

  const engineSummary =
    activeTask.kind === "chat"
      ? String(activeTask.techMeta?.model || activeTask.techMeta?.mode || "Hybrid FTS5 + Qdrant")
      : activeTask.kind === "backup"
      ? "Local ZIP (keys omitted)"
      : activeTask.kind === "pyq"
      ? String(activeTask.techMeta?.engine || "Local Parser · FastEmbed")
      : String(activeTask.techMeta?.engine || "Vision AI · FTS5 · Qdrant");

  const scopeOrSizeLabel = activeTask.bytesTotal
    ? `${formatBytes(activeTask.bytesLoaded || 0)} / ${formatBytes(activeTask.bytesTotal)}`
    : activeTask.techMeta?.scope
    ? String(activeTask.techMeta.scope)
    : activeTask.techMeta?.pages
    ? `${activeTask.techMeta.pages} pages`
    : `${pct}% complete`;

  const techDetailLabel = activeTask.techMeta?.candidates !== undefined
    ? `${activeTask.techMeta.selected_chunks ?? 0} excerpts from ${activeTask.techMeta.candidates} hits`
    : activeTask.techMeta?.embedding
    ? String(activeTask.techMeta.embedding)
    : activeStep.techTag;

  return (
    <>
      {/* Bottom-left floating pill — plain fixed wrapper so .liquid-glass never overrides `fixed` */}
      <AnimatePresence>
        {!processModalOpen && (
          <div className="fixed bottom-4 left-4 z-40 w-[min(336px,calc(100vw-2rem))] pointer-events-none">
            <motion.div
              initial={{ opacity: 0, y: 14, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 10, scale: 0.96 }}
              transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
              className="pointer-events-auto rounded-[16px] liquid-glass p-3"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  {activeTask.error ? (
                    <AlertTriangle className="h-4 w-4 text-[var(--status-error)] shrink-0" />
                  ) : activeTask.done ? (
                    <CheckCircle2 className="h-4 w-4 text-[var(--status-success)] shrink-0" />
                  ) : (
                    <Loader2 className="h-4 w-4 text-[var(--accent-primary)] animate-spin shrink-0" />
                  )}
                  <div className="min-w-0">
                    <p className="truncate text-[12px] font-semibold text-[var(--text-primary)]">
                      {activeTask.title}
                    </p>
                    <p className="truncate text-[11px] text-[var(--text-secondary)]">
                      {activeTask.error || activeTask.stageMessage}
                    </p>
                  </div>
                </div>
                <button
                  onClick={() => setActiveTask(null)}
                  aria-label="Dismiss progress"
                  className="rounded-md p-1 text-[var(--text-tertiary)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-hover)] cursor-pointer shrink-0"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>

              <ProgressBar
                value={pct}
                tone={activeTask.error ? "error" : activeTask.done ? "success" : "primary"}
                className="mt-2"
              />

              <div className="mt-2 flex items-center justify-between gap-2">
                <span className="font-mono text-[10px] text-[var(--text-tertiary)] tabular-nums">
                  {activeTask.bytesTotal
                    ? `${formatBytes(activeTask.bytesLoaded || 0)} / ${formatBytes(activeTask.bytesTotal)}`
                    : `${pct}% · ${activeStep.techTag}`}
                  {elapsedLabel ? ` · ${elapsedLabel}` : ""}
                </span>
                <button
                  onClick={() => setProcessModalOpen(true)}
                  className="text-[11px] font-semibold text-[var(--accent-primary)] hover:underline cursor-pointer whitespace-nowrap"
                >
                  See what’s happening →
                </button>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>

      {/* ONE-PAGE NO-SCROLL Flowchart Modal */}
      <AnimatePresence>
        {processModalOpen && (
          <div className="fixed inset-0 z-[70] flex items-center justify-center p-3 sm:p-5">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setProcessModalOpen(false)}
              className="absolute inset-0 bg-[var(--surface-overlay)] backdrop-blur-[5px]"
            />

            <motion.div
              role="dialog"
              aria-modal="true"
              aria-label="Behind the scenes pipeline"
              initial={{ opacity: 0, scale: 0.96, y: 10 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.96, y: 8 }}
              transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
              className="relative w-full max-w-[960px] rounded-[22px] surface-elevated shadow-[var(--shadow-lg)] overflow-hidden"
            >
              {/* Compact Header */}
              <div className="flex items-center justify-between gap-4 border-b border-[var(--border-subtle)] px-5 py-3.5 bg-[var(--surface-subtle)]/35">
                <div className="flex items-center gap-3 min-w-0">
                  <div
                    className={cn(
                      "relative flex h-9 w-9 shrink-0 items-center justify-center rounded-full ring-2 shadow-[var(--shadow-sm)]",
                      activeTask.error
                        ? "ring-[var(--status-error)]/60"
                        : activeTask.done
                        ? "ring-[var(--status-success)]/60"
                        : "ring-[var(--accent-primary)]/70"
                    )}
                  >
                    <ScoreOSLogoMark className="h-9 w-9" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[9.5px] uppercase tracking-[0.09em] text-[var(--text-tertiary)]">
                        Behind the scenes · Pipeline Flowchart
                      </span>
                      <span
                        className={cn(
                          "inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-mono text-[9.5px] font-medium",
                          activeTask.error
                            ? "bg-[var(--status-error-soft)] text-[var(--status-error)]"
                            : activeTask.done
                            ? "bg-[var(--status-success-soft)] text-[var(--status-success)]"
                            : "bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]"
                        )}
                      >
                        <span
                          className={cn(
                            "h-1.5 w-1.5 rounded-full",
                            activeTask.error
                              ? "bg-[var(--status-error)]"
                              : activeTask.done
                              ? "bg-[var(--status-success)]"
                              : "bg-[var(--accent-primary)] animate-pulse"
                          )}
                        />
                        {activeTask.error ? "Interrupted" : activeTask.done ? "Complete" : "Running"}
                      </span>
                    </div>
                    <div className="flex items-baseline gap-2 min-w-0">
                      <h2 className="truncate text-[15.5px] font-semibold text-[var(--text-primary)]">
                        {activeTask.title}
                      </h2>
                      {activeTask.filename && (
                        <span className="hidden sm:inline truncate font-mono text-[11px] text-[var(--text-tertiary)]">
                          — {activeTask.filename}
                        </span>
                      )}
                    </div>
                  </div>
                </div>

                <button
                  onClick={() => setProcessModalOpen(false)}
                  aria-label="Close process viewer"
                  className="rounded-lg p-1.5 text-[var(--text-tertiary)] hover:bg-[var(--surface-hover)] hover:text-[var(--text-primary)] cursor-pointer shrink-0"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              {/* Single-View Flowchart Canvas (No Scroll!) */}
              <div className="relative px-4 sm:px-5 py-4 space-y-4">
                <div className="pointer-events-none absolute inset-0 studio-grid-bg opacity-40" />

                {/* Connected Horizontal Flowchart */}
                <div className="relative grid grid-cols-2 sm:grid-cols-3 gap-2 md:flex md:flex-row md:items-stretch md:gap-0">
                  {steps.map((step, idx) => {
                    const Icon = step.icon;
                    const completed =
                      activeTask.done && !activeTask.error ? true : idx < currentIdx;
                    const isCurrent = !activeTask.done && !activeTask.error && idx === currentIdx;
                    const isFailed = !!activeTask.error && idx === currentIdx;
                    const connectorState: "done" | "active" | "pending" = completed
                      ? "done"
                      : isCurrent
                      ? "active"
                      : "pending";

                    return (
                      <div key={step.key} className="flex items-center md:flex-1 min-w-0">
                        <div
                          className={cn(
                            "relative flex w-full h-full flex-col justify-between rounded-[14px] border p-3 transition-all",
                            isCurrent
                              ? "border-[var(--accent-primary)] bg-[var(--accent-primary-soft)]/70 shadow-[0_0_0_3px_var(--accent-primary-ring),var(--shadow-sm)]"
                              : completed
                              ? "border-[var(--status-success)]/35 bg-[var(--surface-elevated)] shadow-[var(--shadow-xs)]"
                              : isFailed
                              ? "border-[var(--status-error)]/45 bg-[var(--status-error-soft)]/50"
                              : "border-[var(--border-subtle)] bg-[var(--surface-panel)]/75 opacity-75"
                          )}
                        >
                          {/* Top row: Step number + status badge */}
                          <div className="flex items-center justify-between gap-1.5">
                            <span className="font-mono text-[9.5px] font-semibold tracking-[0.06em] text-[var(--text-tertiary)]">
                              {step.num}
                            </span>
                            <span
                              className={cn(
                                "flex h-5 w-5 items-center justify-center rounded-full border",
                                completed
                                  ? "border-[var(--status-success)]/40 bg-[var(--status-success-soft)] text-[var(--status-success)]"
                                  : isFailed
                                  ? "border-[var(--status-error)]/40 bg-[var(--status-error-soft)] text-[var(--status-error)]"
                                  : isCurrent
                                  ? "border-[var(--accent-primary)]/45 bg-[var(--surface-elevated)] text-[var(--accent-primary)]"
                                  : "border-[var(--border-default)] bg-[var(--surface-subtle)] text-[var(--text-tertiary)]"
                              )}
                            >
                              {completed ? (
                                <Check className="h-3 w-3" />
                              ) : isCurrent ? (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              ) : isFailed ? (
                                <AlertTriangle className="h-3 w-3" />
                              ) : (
                                <Icon className="h-2.5 w-2.5" />
                              )}
                            </span>
                          </div>

                          {/* Title & plain description */}
                          <div className="my-2 min-w-0">
                            <p
                              className={cn(
                                "text-[12.5px] font-semibold leading-tight truncate",
                                completed || isCurrent || isFailed
                                  ? "text-[var(--text-primary)]"
                                  : "text-[var(--text-secondary)]"
                              )}
                            >
                              {step.label}
                            </p>
                            <p className="mt-0.5 text-[10.5px] leading-snug text-[var(--text-tertiary)] line-clamp-2">
                              {step.shortDesc}
                            </p>
                          </div>

                          {/* Compact technical pill */}
                          <span
                            className={cn(
                              "inline-block self-start max-w-full truncate rounded-md px-1.5 py-0.5 font-mono text-[9px] border",
                              isCurrent
                                ? "border-[var(--accent-primary)]/30 bg-[var(--surface-elevated)] text-[var(--accent-primary)]"
                                : completed
                                ? "border-[var(--status-success)]/25 bg-[var(--status-success-soft)]/50 text-[var(--status-success)]"
                                : "border-[var(--border-subtle)] bg-[var(--surface-subtle)] text-[var(--text-tertiary)]"
                            )}
                          >
                            {step.key === "extracting" &&
                            String(activeTask.techMeta?.engine || "").includes("Vision:")
                              ? "Vision AI"
                              : step.techTag}
                          </span>
                        </div>

                        {idx < steps.length - 1 && <FlowConnector state={connectorState} />}
                      </div>
                    );
                  })}
                </div>

                {/* Live Progress Bar Strip */}
                <div className="relative rounded-[14px] border border-[var(--border-subtle)] bg-[var(--surface-panel)] p-3.5 space-y-2.5">
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.06em] text-[var(--accent-primary)] shrink-0">
                        Step {activeStep.num}/{String(steps.length).padStart(2, "0")}
                      </span>
                      <span className="truncate text-[12.5px] font-medium text-[var(--text-primary)]">
                        {activeTask.error || activeTask.stageMessage}
                      </span>
                    </div>
                    <span className="font-mono text-[12px] font-semibold text-[var(--text-primary)] tabular-nums shrink-0 inline-flex items-center gap-2">
                      {elapsedLabel && (
                        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--text-secondary)]">
                          <Clock className="h-3 w-3 text-[var(--accent-primary)]" />
                          {elapsedLabel}
                        </span>
                      )}
                      {pct}%
                    </span>
                  </div>

                  <ProgressBar
                    value={pct}
                    tone={activeTask.error ? "error" : activeTask.done ? "success" : "primary"}
                  />

                  {/* Compact 4-Cell Technical Telemetry Row */}
                  <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 pt-1">
                    <div className="rounded-[9px] bg-[var(--surface-subtle)]/75 border border-[var(--border-subtle)] px-2.5 py-1.5">
                      <p className="font-mono text-[9px] uppercase tracking-[0.07em] text-[var(--text-tertiary)]">
                        Current Stage
                      </p>
                      <p className="truncate text-[11.5px] font-semibold text-[var(--text-primary)]">
                        {activeStep.label} ({activeStep.techTag})
                      </p>
                    </div>
                    <div className="rounded-[9px] bg-[var(--surface-subtle)]/75 border border-[var(--border-subtle)] px-2.5 py-1.5">
                      <p className="font-mono text-[9px] uppercase tracking-[0.07em] text-[var(--text-tertiary)]">
                        {activeTask.bytesTotal ? "Transfer" : activeTask.kind === "chat" ? "Scope" : "Output"}
                      </p>
                      <p className="truncate font-mono text-[11px] font-medium text-[var(--text-primary)] tabular-nums">
                        {scopeOrSizeLabel}
                      </p>
                    </div>
                    <div className="rounded-[9px] bg-[var(--surface-subtle)]/75 border border-[var(--border-subtle)] px-2.5 py-1.5">
                      <p className="font-mono text-[9px] uppercase tracking-[0.07em] text-[var(--text-tertiary)]">
                        Engine / Model
                      </p>
                      <p className="truncate font-mono text-[11px] font-medium text-[var(--text-primary)]" title={engineSummary}>
                        {engineSummary}
                      </p>
                    </div>
                    <div className="rounded-[9px] bg-[var(--surface-subtle)]/75 border border-[var(--border-subtle)] px-2.5 py-1.5">
                      <p className="font-mono text-[9px] uppercase tracking-[0.07em] text-[var(--text-tertiary)]">
                        Detail
                      </p>
                      <p className="truncate font-mono text-[11px] font-medium text-[var(--accent-secondary)]" title={techDetailLabel}>
                        {techDetailLabel}
                      </p>
                    </div>
                  </div>
                </div>

                {/* Single-line Notice (only if warning/error exists) */}
                {(activeTask.error || (activeTask.warnings && activeTask.warnings.length > 0)) && (
                  <div
                    className={cn(
                      "relative flex items-center gap-2 rounded-[10px] border px-3 py-2 text-[11.5px]",
                      activeTask.error
                        ? "border-[var(--status-error)]/30 bg-[var(--status-error-soft)] text-[var(--status-error)]"
                        : "border-[var(--status-warning)]/30 bg-[var(--status-warning-soft)] text-[var(--status-warning)]"
                    )}
                  >
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">
                      {activeTask.error || activeTask.warnings?.[0]}
                    </span>
                  </div>
                )}
              </div>

              {/* Compact Footer */}
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] bg-[var(--surface-subtle)]/40 px-5 py-2.5">
                <p className="flex items-center gap-1.5 text-[11px] text-[var(--text-tertiary)]">
                  <Lock className="h-3.5 w-3.5 text-[var(--status-success)] shrink-0" />
                  100% local storage · Only top-k retrieved excerpts are ever sent when asking an external AI.
                </p>
                <div className="flex items-center gap-2">
                  {!isWorking && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setProcessModalOpen(false);
                        setActiveTask(null);
                      }}
                    >
                      Clear
                    </Button>
                  )}
                  <Button variant="primary" size="sm" onClick={() => setProcessModalOpen(false)}>
                    {isWorking ? "Run in background" : "Done"}
                  </Button>
                </div>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </>
  );
}
