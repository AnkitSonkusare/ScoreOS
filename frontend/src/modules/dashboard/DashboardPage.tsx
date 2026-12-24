import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Check,
  Clock,
  Database,
  FileText,
  FolderKanban,
  Layers,
  MessageSquareText,
  Plus,
  Settings,
  Upload,
} from "lucide-react";
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { OSDeskStage3D } from "@/components/common/OSDeskStage3D";
import { FileTypeIcon, ProcessingStatusBadge } from "@/components/common/StatusIndicators";
import { Button } from "@/components/ui/Button";
import { Badge, ProgressBar, Skeleton } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import type { DashboardSummary, SettingsResponse } from "@/types/api";
import { formatDurationMs, formatRelativeDate, SUBJECT_COLOR_VARS } from "@/utils/format";

const CHART_COLORS = [
  "var(--accent-primary)",
  "var(--accent-secondary)",
  "var(--subj-indigo)",
  "var(--subj-emerald)",
  "var(--subj-amber)",
  "var(--subj-slate)",
];

export function DashboardPage() {
  const navigate = useNavigate();
  const { data: dash, isLoading } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api.get<DashboardSummary>("/dashboard/summary"),
    refetchInterval: 10_000,
  });

  const hasActiveJobs = Boolean(
    dash?.active_jobs?.some((j) =>
      ["queued", "processing", "extracting", "chunking", "indexing"].includes(j.status)
    )
  );
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    if (!hasActiveJobs) return;
    const id = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [hasActiveJobs]);

  const { data: settings } = useQuery({
    queryKey: ["settings"],
    queryFn: () => api.get<SettingsResponse>("/settings"),
    staleTime: 60_000,
  });

  const greetingName = settings?.learner_profile.display_name || "Student";
  const hour = new Date().getHours();
  const greeting =
    hour >= 5 && hour < 12
      ? "Good morning"
      : hour >= 12 && hour < 17
      ? "Good afternoon"
      : hour >= 17 && hour < 22
      ? "Good evening"
      : "Welcome back";

  if (isLoading || !dash) {
    return (
      <div className="mx-auto max-w-[1280px] px-6 sm:px-8 py-8 space-y-6">
        <Skeleton className="h-56 w-full rounded-[18px]" />
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <Skeleton className="h-24" />
          <Skeleton className="h-24" />
          <Skeleton className="h-24" />
        </div>
      </div>
    );
  }

  const isEmpty = dash.subjects_count === 0 && dash.documents_count === 0;

  if (isEmpty) {
    const setupSteps = [
      {
        num: "01",
        title: "Create subjects & syllabus",
        desc: "Organize semesters, exam dates, units, and topics.",
        to: "/workspace?new=1",
        cta: "Workspace",
        icon: BookOpen,
        done: dash.subjects_count > 0,
      },
      {
        num: "02",
        title: "Import study materials",
        desc: "Drop PDFs, DOCX, slides, spreadsheets, or images.",
        to: "/library?upload=1",
        cta: "Library",
        icon: FolderKanban,
        done: dash.documents_count > 0,
      },
      {
        num: "03",
        title: "Connect an AI provider",
        desc: "Optional OpenRouter, NIM, Ollama, or LM Studio.",
        to: "/settings?tab=providers",
        cta: "Providers",
        icon: Settings,
        done: dash.ai_chat_configured,
      },
    ];

    return (
      <div className="relative min-h-full">
        {/* Subtle Architectural Grid Canvas Backdrop */}
        <div className="pointer-events-none absolute inset-x-0 top-0 h-[430px] studio-grid-bg opacity-70" />

        <div className="relative mx-auto max-w-[1200px] px-6 sm:px-10 py-10 sm:py-12 space-y-10">
          {/* Split Asymmetric OS Welcome Stage */}
          <section className="flex flex-col lg:flex-row items-start lg:items-center justify-between gap-10 pt-2">
            <div className="max-w-lg space-y-5">
              {/* System status pill */}
              <div className="inline-flex items-center gap-2 rounded-full border border-[var(--border-default)] bg-[var(--surface-panel)]/90 px-3 py-1 shadow-[var(--shadow-xs)]">
                <span className="status-led status-led-online" />
                <span className="font-mono text-[10.5px] font-medium tracking-[0.04em] text-[var(--text-secondary)]">
                  LOCAL-FIRST · SQLITE + FTS5 READY
                </span>
              </div>

              <div className="space-y-3">
                <h2 className="font-editorial text-[46px] sm:text-[58px] leading-[1.02] text-[var(--text-primary)]">
                  {greeting}, {greetingName}.
                  <span className="block italic text-[var(--accent-primary)] mt-1">
                    Your study desk is ready.
                  </span>
                </h2>
                <p className="text-[14.5px] leading-[1.65] text-[var(--text-secondary)] max-w-md">
                  Learn Smarter. Understand Deeper. Score Higher. Keep every syllabus, lecture
                  PDF, and local search index privately on your machine.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2.5 pt-1">
                <Button variant="primary" size="lg" onClick={() => navigate("/workspace?new=1")}>
                  <Plus className="h-4 w-4" /> Create First Subject
                </Button>
                <Button variant="secondary" size="lg" onClick={() => navigate("/library?upload=1")}>
                  <Upload className="h-4 w-4" /> Upload Documents
                </Button>
              </div>

              {/* Compact Quick Launch Strip */}
              <div className="flex flex-wrap items-center gap-4 pt-2 text-[12px] text-[var(--text-tertiary)]">
                <button
                  onClick={() => navigate("/chat")}
                  className="inline-flex items-center gap-1 hover:text-[var(--text-primary)] transition-colors cursor-pointer"
                >
                  <MessageSquareText className="h-3.5 w-3.5" /> Open AI Chat
                </button>
                <span className="opacity-30">/</span>
                <button
                  onClick={() => navigate("/modules")}
                  className="inline-flex items-center gap-1 hover:text-[var(--text-primary)] transition-colors cursor-pointer"
                >
                  Module Registry
                </button>
                <span className="opacity-30">/</span>
                <button
                  onClick={() => navigate("/settings?tab=providers")}
                  className="inline-flex items-center gap-1 hover:text-[var(--text-primary)] transition-colors cursor-pointer"
                >
                  AI Setup
                </button>
              </div>
            </div>

            {/* Interactive Cursor-Tracked 3D OS Desk Stack */}
            <OSDeskStage3D dash={dash} />
          </section>

          {/* Compact OS Setup Rail (replaces generic tall empty boxes) */}
          <section className="surface-panel rounded-[var(--radius-lg)] overflow-hidden divide-y lg:divide-y-0 lg:divide-x divide-[var(--border-subtle)] grid grid-cols-1 lg:grid-cols-3">
            {setupSteps.map((step) => {
              const Icon = step.icon;
              return (
                <Link
                  key={step.num}
                  to={step.to}
                  aria-label={step.title}
                  className="group p-5 flex items-start justify-between gap-4 hover:bg-[var(--surface-subtle)]/55 transition-colors"
                >
                  <div className="space-y-2.5 min-w-0">
                    <div className="flex items-center gap-2.5">
                      <span
                        className={`flex h-7 w-7 items-center justify-center rounded-[8px] border transition-colors ${
                          step.done
                            ? "border-[var(--status-success)]/30 bg-[var(--status-success-soft)] text-[var(--status-success)]"
                            : "border-[var(--border-default)] bg-[var(--surface-elevated)] text-[var(--text-secondary)] group-hover:text-[var(--text-primary)]"
                        }`}
                      >
                        {step.done ? <Check className="h-3.5 w-3.5" /> : <Icon className="h-3.5 w-3.5" />}
                      </span>
                      <span className="font-mono text-[10.5px] text-[var(--text-tertiary)]">
                        STEP {step.num}
                      </span>
                    </div>
                    <div>
                      <h3 className="text-[13.5px] font-semibold tracking-[-0.015em] text-[var(--text-primary)]">
                        {step.title}
                      </h3>
                      <p className="mt-0.5 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                        {step.desc}
                      </p>
                    </div>
                  </div>
                  <ArrowUpRight className="h-4 w-4 shrink-0 text-[var(--text-tertiary)] group-hover:text-[var(--text-primary)] group-hover:translate-x-0.5 group-hover:-translate-y-0.5 transition-all" />
                </Link>
              );
            })}
          </section>

          {/* Bottom Hardware Telemetry Strip */}
          <footer className="flex flex-wrap items-center justify-between gap-4 pt-1 text-[11.5px] text-[var(--text-tertiary)] font-mono">
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
              <span className="inline-flex items-center gap-1.5">
                <Database className="h-3.5 w-3.5 text-[var(--status-success)]" />
                SQLite + FTS5
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className={`status-led ${dash.embedding_configured ? "status-led-online" : "status-led-idle"}`} />
                {dash.embedding_configured
                  ? `Qdrant active · ${dash.embedding_model}`
                  : "Embeddings: unconfigured"}
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className={`status-led ${dash.ai_chat_configured ? "status-led-online" : "status-led-off"}`} />
                {dash.ai_chat_configured
                  ? `Chat: ${dash.ai_chat_provider_name}`
                  : "Chat AI: awaiting key"}
              </span>
            </div>
            <span>100% Local Vault</span>
          </footer>
        </div>
      </div>
    );
  }

  /* ================= POPULATED OS BENTO DASHBOARD ================= */
  const metrics = [
    {
      label: "SUBJECTS",
      value: dash.subjects_count,
      sub: dash.current_semester?.name ?? "All semesters",
      icon: BookOpen,
      to: "/workspace",
    },
    {
      label: "DOCUMENTS",
      value: dash.documents_count,
      sub: `${dash.chunks_count} searchable chunks`,
      icon: FileText,
      to: "/library",
    },
    {
      label: "INDEXED",
      value: dash.indexed_documents_count,
      sub:
        dash.processing_documents_count > 0
          ? `${dash.processing_documents_count} processing`
          : dash.failed_documents_count > 0
          ? `${dash.failed_documents_count} failed`
          : "Queue clear",
      icon: Layers,
      to: "/library",
    },
    {
      label: "TOPICS",
      value: dash.topics_count,
      sub: `${dash.completed_topics_count} completed`,
      icon: Check,
      to: "/workspace",
    },
  ];

  return (
    <div className="mx-auto max-w-[1280px] px-6 sm:px-8 py-7 space-y-7">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-[11px] font-mono uppercase tracking-[0.06em] text-[var(--text-tertiary)]">
            <span className="status-led status-led-online" />
            <span>
              {dash.current_semester
                ? `${dash.current_semester.name}${dash.current_semester.academic_year ? ` · ${dash.current_semester.academic_year}` : ""}`
                : "Personal Workspace"}
            </span>
          </div>
          <h2 className="mt-1.5 font-[var(--font-display)] text-[26px] font-semibold tracking-[-0.03em] text-[var(--text-primary)]">
            {greeting}, {greetingName}
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" size="sm" onClick={() => navigate("/workspace?new=1")}>
            <Plus className="h-3.5 w-3.5" /> Subject
          </Button>
          <Button variant="secondary" size="sm" onClick={() => navigate("/library?upload=1")}>
            <Upload className="h-3.5 w-3.5" /> Upload
          </Button>
          <Button variant="primary" size="sm" onClick={() => navigate("/chat")}>
            <MessageSquareText className="h-3.5 w-3.5" /> AI Chat
          </Button>
        </div>
      </div>

      {/* Bento KPI Strip */}
      <section className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
        {metrics.map((m) => {
          const Icon = m.icon;
          return (
            <Link
              key={m.label}
              to={m.to}
              className="card-interactive rounded-[var(--radius-md)] p-4 flex flex-col justify-between gap-3"
            >
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10px] font-medium tracking-[0.08em] text-[var(--text-tertiary)]">
                  {m.label}
                </span>
                <Icon className="h-3.5 w-3.5 text-[var(--text-tertiary)]" />
              </div>
              <div>
                <p className="font-[var(--font-display)] text-[28px] font-semibold leading-none tracking-[-0.035em] text-[var(--text-primary)] tabular-nums">
                  {m.value}
                </p>
                <p className="mt-1.5 text-[11.5px] text-[var(--text-secondary)] truncate">{m.sub}</p>
              </div>
            </Link>
          );
        })}
      </section>

      {/* Main Split */}
      <div className="grid lg:grid-cols-12 gap-6 items-start">
        <div className="lg:col-span-8 space-y-6">
          {/* Subjects with Physical Binder Spines */}
          <section className="space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-[13px] font-semibold text-[var(--text-primary)]">Continue Learning</h3>
              <Link
                to="/workspace"
                className="inline-flex items-center gap-1 text-[12px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              >
                All subjects <ArrowRight className="h-3 w-3" />
              </Link>
            </div>
            <div className="grid sm:grid-cols-2 gap-3">
              {dash.recent_subjects.slice(0, 4).map((subj) => {
                const pct =
                  subj.topic_count > 0
                    ? Math.round((subj.completed_topic_count / subj.topic_count) * 100)
                    : 0;
                const spineColor = SUBJECT_COLOR_VARS[subj.color_token] || "var(--accent-primary)";
                return (
                  <Link
                    key={subj.id}
                    to={`/workspace/${subj.id}`}
                    className="card-interactive relative overflow-hidden rounded-[var(--radius-md)] pl-4 pr-4 py-4 flex flex-col gap-3"
                  >
                    <span
                      className="absolute left-0 top-0 bottom-0 w-[3.5px]"
                      style={{ backgroundColor: spineColor }}
                    />
                    <div className="flex items-start justify-between gap-2 pl-1">
                      <div className="min-w-0">
                        {subj.code && (
                          <span className="font-mono text-[10px] text-[var(--text-tertiary)] uppercase">
                            {subj.code}
                          </span>
                        )}
                        <h4 className="truncate text-[14px] font-semibold text-[var(--text-primary)]">
                          {subj.name}
                        </h4>
                      </div>
                      <span className="font-mono text-[10.5px] text-[var(--text-tertiary)] shrink-0">
                        {subj.document_count}d
                      </span>
                    </div>
                    <div className="space-y-1.5 pl-1">
                      <div className="flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
                        <span>
                          {subj.topic_count > 0
                            ? `${subj.completed_topic_count}/${subj.topic_count} topics`
                            : "No topics yet"}
                        </span>
                        {subj.topic_count > 0 && <span className="font-mono tabular-nums">{pct}%</span>}
                      </div>
                      <ProgressBar value={pct} tone="teal" />
                    </div>
                  </Link>
                );
              })}
            </div>
          </section>

          {/* Recent Resources */}
          <section className="space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-[13px] font-semibold text-[var(--text-primary)]">Recent Resources</h3>
              <Link
                to="/library"
                className="inline-flex items-center gap-1 text-[12px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              >
                Library <ArrowRight className="h-3 w-3" />
              </Link>
            </div>
            <div className="surface-panel rounded-[var(--radius-md)] overflow-hidden">
              {dash.recent_documents.length === 0 ? (
                <div className="p-8 text-center">
                  <p className="text-[12.5px] text-[var(--text-secondary)]">No documents uploaded yet.</p>
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/55 font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--text-tertiary)]">
                        <th className="py-2.5 pl-4 pr-3 font-medium">Document</th>
                        <th className="py-2.5 px-3 font-medium hidden sm:table-cell">Type</th>
                        <th className="py-2.5 px-3 font-medium">Status</th>
                        <th className="py-2.5 pl-3 pr-4 text-right font-medium hidden md:table-cell">Added</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)] text-[12.5px]">
                      {dash.recent_documents.map((doc) => (
                        <tr
                          key={doc.id}
                          onClick={() => navigate(`/library?doc=${doc.id}`)}
                          className="hover:bg-[var(--surface-subtle)]/60 cursor-pointer transition-colors"
                        >
                          <td className="py-2.5 pl-4 pr-3">
                            <div className="flex items-center gap-2.5 min-w-0">
                              <FileTypeIcon ext={doc.file_ext} className="h-7 w-7 rounded-[7px]" />
                              <div className="min-w-0">
                                <p className="truncate font-medium text-[var(--text-primary)] max-w-[260px]">
                                  {doc.original_filename}
                                </p>
                                <p className="truncate text-[11px] text-[var(--text-tertiary)]">
                                  {doc.subject_name || "Unassigned"}
                                </p>
                              </div>
                            </div>
                          </td>
                          <td className="py-2.5 px-3 hidden sm:table-cell font-mono text-[11px] uppercase text-[var(--text-tertiary)]">
                            {doc.file_ext}
                          </td>
                          <td className="py-2.5 px-3">
                            <ProcessingStatusBadge status={doc.status} />
                          </td>
                          <td className="py-2.5 pl-3 pr-4 text-right font-mono text-[11px] text-[var(--text-tertiary)] hidden md:table-cell whitespace-nowrap">
                            <div>{formatRelativeDate(doc.uploaded_at)}</div>
                            {doc.processing_ms != null && (
                              <div className="inline-flex items-center gap-1 text-[10px] text-[var(--text-tertiary)] tabular-nums">
                                <Clock className="h-2.5 w-2.5" />
                                {formatDurationMs(doc.processing_ms)}
                              </div>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>
        </div>

        {/* Right Telemetry Rail */}
        <div className="lg:col-span-4 space-y-5">
          <section className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
                System Readiness
              </span>
              <Link to="/settings?tab=providers" className="text-[11px] font-medium text-[var(--accent-primary)] hover:underline">
                Configure
              </Link>
            </div>
            <div className="space-y-2.5 text-[12px]">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[var(--text-secondary)] shrink-0">Chat model</span>
                <span
                  title={dash.ai_chat_model || undefined}
                  className="font-mono text-[11px] text-[var(--text-primary)] truncate max-w-[195px] text-right"
                >
                  {dash.ai_chat_configured ? dash.ai_chat_model : "—"}
                </span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-[var(--text-secondary)]">FTS5 keyword</span>
                <Badge tone="success">Active</Badge>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-[var(--text-secondary)]">Qdrant vectors</span>
                {dash.embedding_configured ? (
                  <span className="font-mono text-[11px] text-[var(--accent-secondary)] tabular-nums">
                    {dash.embedded_chunks_count}/{dash.chunks_count}
                  </span>
                ) : (
                  <Badge tone="neutral">Off</Badge>
                )}
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-[var(--text-secondary)]">Extraction mode</span>
                <span className="font-mono text-[11px] text-[var(--text-tertiary)]">
                  Vision AI (all pages)
                </span>
              </div>
            </div>
          </section>

          <section className="space-y-2.5">
            <h3 className="text-[13px] font-semibold text-[var(--text-primary)]">Processing Queue</h3>
            <div className="surface-panel rounded-[var(--radius-md)] divide-y divide-[var(--border-subtle)]">
              {dash.active_jobs.length === 0 ? (
                <p className="p-4 text-[12px] text-[var(--text-tertiary)]">Idle — no active jobs.</p>
              ) : (
                dash.active_jobs.map((job) => {
                  const isRunning = ["queued", "processing", "extracting", "chunking", "indexing"].includes(job.status);
                  const jobDurationMs =
                    job.duration_ms ??
                    (isRunning && job.started_at
                      ? Math.max(0, nowMs - new Date(job.started_at).getTime())
                      : null);
                  return (
                    <div key={job.id} className="p-3.5 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <p className="truncate text-[12px] font-medium text-[var(--text-primary)]">
                          {job.document_name || "Document"}
                        </p>
                        <ProcessingStatusBadge status={job.status} />
                      </div>
                      {isRunning && <ProgressBar value={job.progress} tone="primary" />}
                      <div className="flex items-center justify-between gap-2 font-mono text-[10.5px] text-[var(--text-tertiary)]">
                        <span className="truncate">
                          {job.error_message || job.stage_message || formatRelativeDate(job.updated_at)}
                        </span>
                        {jobDurationMs != null && (
                          <span className="inline-flex items-center gap-1 shrink-0 tabular-nums">
                            <Clock className="h-2.5 w-2.5" />
                            {formatDurationMs(jobDurationMs)}
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </section>

          {dash.doc_type_breakdown.length > 0 && (
            <section className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
                  File Composition
                </span>
                <span className="font-mono text-[10.5px] text-[var(--text-tertiary)] tabular-nums">
                  {dash.documents_count} total
                </span>
              </div>
              <div className="h-32 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={dash.doc_type_breakdown.map((d) => ({
                      ext: d.file_ext.toUpperCase(),
                      count: d.count,
                    }))}
                    margin={{ top: 8, right: 8, left: -24, bottom: 0 }}
                  >
                    <XAxis
                      dataKey="ext"
                      tick={{ fontSize: 10.5, fill: "var(--text-secondary)", fontWeight: 500 }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis
                      allowDecimals={false}
                      domain={[0, Math.max(2, ...dash.doc_type_breakdown.map((d) => d.count))]}
                      tick={{ fontSize: 10, fill: "var(--text-tertiary)" }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip
                      cursor={{ fill: "var(--surface-hover)", opacity: 0.45 }}
                      contentStyle={{
                        backgroundColor: "var(--surface-elevated)",
                        border: "1px solid var(--border-default)",
                        borderRadius: "10px",
                        fontSize: "12px",
                        color: "var(--text-primary)",
                      }}
                    />
                    <Bar dataKey="count" radius={[8, 8, 2, 2]} maxBarSize={42}>
                      {dash.doc_type_breakdown.map((entry, idx) => (
                        <Cell key={entry.file_ext} fill={CHART_COLORS[idx % CHART_COLORS.length]} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div className="flex flex-wrap gap-2 pt-1 border-t border-[var(--border-subtle)]">
                {dash.doc_type_breakdown.map((entry, idx) => (
                  <span
                    key={entry.file_ext}
                    className="inline-flex items-center gap-1.5 rounded-full bg-[var(--surface-subtle)] px-2.5 py-0.5 font-mono text-[10.5px] text-[var(--text-secondary)]"
                  >
                    <span
                      className="h-2 w-2 rounded-full"
                      style={{ backgroundColor: CHART_COLORS[idx % CHART_COLORS.length] }}
                    />
                    {entry.file_ext.toUpperCase()}: {entry.count}
                  </span>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
