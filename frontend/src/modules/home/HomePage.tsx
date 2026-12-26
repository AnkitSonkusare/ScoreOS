import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Check,
  Database,
  FileSearch,
  FileUp,
  FolderKanban,
  Layers,
  Lock,
  MessageSquareText,
  Plus,
  Search,
  Settings,
  ShieldCheck,
  Sliders,
  Sparkles,
  Upload,
} from "lucide-react";
import { OSDeskStage3D } from "@/components/common/OSDeskStage3D";
import { Button } from "@/components/ui/Button";
import { Badge, Skeleton } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type { DashboardSummary, ModuleManifestItem, SettingsResponse } from "@/types/api";

export function HomePage() {
  const navigate = useNavigate();
  const setSearchOpen = useAppStore((s) => s.setSearchOpen);

  const { data: dash, isLoading } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api.get<DashboardSummary>("/dashboard/summary"),
    staleTime: 15_000,
  });

  const { data: settings } = useQuery({
    queryKey: ["settings"],
    queryFn: () => api.get<SettingsResponse>("/settings"),
    staleTime: 60_000,
  });

  const { data: modules = [] } = useQuery({
    queryKey: ["modules"],
    queryFn: () => api.get<ModuleManifestItem[]>("/modules"),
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
      <div className="mx-auto max-w-[1200px] px-6 sm:px-10 py-10 space-y-8">
        <Skeleton className="h-[340px] w-full rounded-[20px]" />
        <Skeleton className="h-28 w-full rounded-[18px]" />
        <Skeleton className="h-52 w-full rounded-[18px]" />
      </div>
    );
  }

  const isEmpty = dash.subjects_count === 0 && dash.documents_count === 0;
  const upcomingModules = modules.filter((m) => !m.is_implemented);

  const setupSteps = [
    {
      num: "01",
      title: "Create subjects & syllabus",
      desc: "Organize semesters, exam dates, units, and topics — or paste a syllabus screenshot.",
      to: "/workspace",
      icon: BookOpen,
      done: dash.subjects_count > 0,
    },
    {
      num: "02",
      title: "Import study materials",
      desc: "Drop PDFs, DOCX, slides, spreadsheets, Markdown, or handwritten images.",
      to: "/library?upload=1",
      icon: FolderKanban,
      done: dash.documents_count > 0,
    },
    {
      num: "03",
      title: "Connect an AI provider",
      desc: "Optional OpenRouter, NVIDIA NIM, Gemini, OpenAI, Ollama, or LM Studio.",
      to: "/settings?tab=providers",
      icon: Settings,
      done: dash.ai_chat_configured,
    },
  ];

  const capabilities = [
    {
      icon: BookOpen,
      title: "Workspace & Syllabus Organizer",
      desc: "Keep semesters, subjects, units, credits, exam dates, and topic mastery in one clean hierarchy. Import any syllabus file or pasted image directly into an editable preview.",
      to: "/workspace",
      cta: "Open Workspace",
    },
    {
      icon: FolderKanban,
      title: "Vision-First Document Library",
      desc: "Upload PDFs, DOCX, PPTX, XLSX, CSV, TXT, MD, and images. ScoreOS renders pages, guards against repetition loops, sanitizes output, and falls back to embedded text automatically.",
      to: "/library",
      cta: "Open Library",
    },
    {
      icon: FileSearch,
      title: "Local Hybrid RAG Search",
      desc: "Combine SQLite FTS5 keyword precision with Qdrant semantic vectors (including optional offline Multilingual-E5-small). Press Ctrl+K anytime to jump across everything in ScoreOS.",
      onClick: () => setSearchOpen(true),
      cta: "Try Omni-Search",
    },
    {
      icon: MessageSquareText,
      title: "Grounded AI Study Chat",
      desc: "Ask questions scoped to your library, subject, unit, or @-mentioned notes. Streaming Markdown + LaTeX, rolling chat memory, hover citations, and clean PDF export.",
      to: "/chat",
      cta: "Start Chat",
    },
    {
      icon: Sliders,
      title: "Flexible AI Routing & Fallbacks",
      desc: "Assign independent Text, Image/Vision, and Embedding providers with user-configurable automatic failover. Verify image capability before sending screenshots or scanned pages.",
      to: "/settings?tab=providers",
      cta: "Configure AI",
    },
    {
      icon: ShieldCheck,
      title: "100% Local-First Privacy",
      desc: "All notes, SQLite databases, vector indexes, and encrypted API keys stay on your device. Only the top retrieved excerpts leave your machine when you query a cloud model.",
      to: "/settings?tab=storage",
      cta: "Vault & Backups",
    },
  ];

  const pipelineStages = [
    {
      num: "01",
      title: "Upload or Paste",
      detail: "Drop lecture PDFs, slides, notes, or paste a syllabus screenshot into your local vault.",
      icon: FileUp,
    },
    {
      num: "02",
      title: "Read & Sanitize",
      detail: "Vision AI reads diagrams, tables & equations — with clean text fallback and loop protection.",
      icon: Sparkles,
    },
    {
      num: "03",
      title: "Chunk & Index Locally",
      detail: "Deduplicated, LaTeX-safe chunks indexed in SQLite FTS5 and Qdrant vector storage.",
      icon: Layers,
    },
    {
      num: "04",
      title: "Study with Citations",
      detail: "Grounded answers point back to exact pages and snippets right beside your conversation.",
      icon: Search,
    },
  ];

  return (
    <div className="relative min-h-full">
      {/* Subtle Architectural Grid Canvas Backdrop (matches reference style) */}
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[540px] studio-grid-bg opacity-70" />

      <div className="relative mx-auto max-w-[1200px] px-6 sm:px-10 py-10 sm:py-12 space-y-12">
        {/* Split Asymmetric OS Hero Stage */}
        <section className="flex flex-col lg:flex-row items-start lg:items-center justify-between gap-10 pt-2">
          <div className="max-w-lg space-y-5">
            <div className="inline-flex items-center gap-2 rounded-full border border-[var(--border-default)] bg-[var(--surface-panel)]/90 px-3 py-1 shadow-[var(--shadow-xs)]">
              <span className="status-led status-led-online" />
              <span className="font-mono text-[10.5px] font-medium tracking-[0.04em] text-[var(--text-secondary)]">
                LOCAL-FIRST · SQLITE + FTS5 READY
              </span>
            </div>

            <div className="space-y-3">
              <h1 className="font-editorial text-[46px] sm:text-[58px] leading-[1.02] text-[var(--text-primary)]">
                {greeting}, {greetingName}.
                <span className="block italic text-[var(--accent-primary)] mt-1">
                  Your study desk is ready.
                </span>
              </h1>
              <p className="text-[14.5px] leading-[1.65] text-[var(--text-secondary)] max-w-md">
                Learn Smarter. Understand Deeper. Score Higher. Keep every syllabus, lecture PDF,
                and local search index privately on your machine.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              {isEmpty ? (
                <Button variant="primary" size="lg" onClick={() => navigate("/workspace?new=1")}>
                  <Plus className="h-4 w-4" /> Create First Subject
                </Button>
              ) : (
                <Button variant="primary" size="lg" onClick={() => navigate("/dashboard")}>
                  Open Dashboard <ArrowRight className="h-4 w-4" />
                </Button>
              )}
              <Button variant="secondary" size="lg" onClick={() => navigate("/library?upload=1")}>
                <Upload className="h-4 w-4" /> Upload Documents
              </Button>
            </div>

            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 pt-2 text-[12px] text-[var(--text-tertiary)]">
              {isEmpty && (
                <>
                  <button
                    onClick={() => navigate("/dashboard")}
                    className="inline-flex items-center gap-1 hover:text-[var(--text-primary)] transition-colors cursor-pointer"
                  >
                    Dashboard
                  </button>
                  <span className="opacity-30">/</span>
                </>
              )}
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

          <OSDeskStage3D dash={dash} />
        </section>

        {/* 3-Step Setup Rail (same architectural style, live completion checks) */}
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
                    <h2 className="text-[13.5px] font-semibold tracking-[-0.015em] text-[var(--text-primary)]">
                      {step.title}
                    </h2>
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

        {/* Detailed Overview: Core Capabilities (Phase 0 & 1) */}
        <section className="space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2">
            <div>
              <p className="font-mono text-[10.5px] uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
                Academic Operating System · Base Edition
              </p>
              <h2 className="mt-1 font-editorial text-[32px] leading-[1.08] text-[var(--text-primary)]">
                Everything built into your local desk.
              </h2>
            </div>
            <Link
              to="/dashboard"
              className="inline-flex items-center gap-1 text-[12.5px] font-medium text-[var(--accent-primary)] hover:underline"
            >
              Go to Student Dashboard <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>

          <div className="surface-panel rounded-[var(--radius-lg)] overflow-hidden grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 divide-y md:divide-y-0 border border-[var(--border-subtle)]">
            {capabilities.map((cap, idx) => {
              const Icon = cap.icon;
              const borderClasses =
                "border-[var(--border-subtle)] md:border-r lg:[&:nth-child(3n)]:border-r-0 md:[&:nth-child(2n)]:border-r-0 lg:[&:nth-child(2n)]:border-r md:border-b lg:[&:nth-child(n+4)]:border-b-0 md:[&:nth-child(n+5)]:border-b-0";
              const inner = (
                <div className="flex h-full flex-col justify-between gap-4 p-5">
                  <div className="space-y-2.5">
                    <span className="flex h-8 w-8 items-center justify-center rounded-[9px] border border-[var(--border-default)] bg-[var(--surface-elevated)] text-[var(--accent-primary)] shadow-[var(--shadow-xs)]">
                      <Icon className="h-4 w-4" />
                    </span>
                    <h3 className="text-[14px] font-semibold tracking-[-0.015em] text-[var(--text-primary)]">
                      {cap.title}
                    </h3>
                    <p className="text-[12.5px] leading-[1.6] text-[var(--text-secondary)]">
                      {cap.desc}
                    </p>
                  </div>
                  <span className="inline-flex items-center gap-1 text-[12px] font-medium text-[var(--text-secondary)] group-hover:text-[var(--accent-primary)] transition-colors">
                    {cap.cta} <ArrowUpRight className="h-3.5 w-3.5" />
                  </span>
                </div>
              );
              if (cap.onClick) {
                return (
                  <button
                    key={idx}
                    type="button"
                    onClick={cap.onClick}
                    className={`group text-left hover:bg-[var(--surface-subtle)]/55 transition-colors cursor-pointer ${borderClasses}`}
                  >
                    {inner}
                  </button>
                );
              }
              return (
                <Link
                  key={idx}
                  to={cap.to || "/"}
                  className={`group hover:bg-[var(--surface-subtle)]/55 transition-colors ${borderClasses}`}
                >
                  {inner}
                </Link>
              );
            })}
          </div>
        </section>

        {/* How ScoreOS Works Pipeline Strip */}
        <section className="space-y-4">
          <div className="flex items-end justify-between gap-2">
            <div>
              <p className="font-mono text-[10.5px] uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
                Local Knowledge Pipeline
              </p>
              <h2 className="mt-1 text-[20px] font-semibold tracking-[-0.025em] text-[var(--text-primary)]">
                How your notes become verified answers
              </h2>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
            {pipelineStages.map((stage) => {
              const Icon = stage.icon;
              return (
                <div
                  key={stage.num}
                  className="surface-panel rounded-[var(--radius-md)] p-4 flex flex-col gap-3"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[10.5px] font-medium text-[var(--accent-primary)]">
                      {stage.num}
                    </span>
                    <Icon className="h-4 w-4 text-[var(--text-tertiary)]" />
                  </div>
                  <div>
                    <h3 className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                      {stage.title}
                    </h3>
                    <p className="mt-1 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                      {stage.detail}
                    </p>
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Live Vault Snapshot & Module Roadmap */}
        <section className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
          <div className="lg:col-span-5 surface-panel rounded-[var(--radius-lg)] p-5 flex flex-col justify-between gap-4">
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10.5px] font-medium uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
                  Your Local Vault
                </span>
                <span className="inline-flex items-center gap-1 font-mono text-[10.5px] text-[var(--status-success)]">
                  <Lock className="h-3 w-3" /> Private
                </span>
              </div>

              <div className="grid grid-cols-2 gap-2.5">
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-subtle)]/55 px-3 py-2.5">
                  <p className="font-mono text-[9.5px] uppercase text-[var(--text-tertiary)]">Subjects</p>
                  <p className="mt-0.5 text-[20px] font-semibold leading-none tabular-nums text-[var(--text-primary)]">
                    {dash.subjects_count}
                  </p>
                </div>
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-subtle)]/55 px-3 py-2.5">
                  <p className="font-mono text-[9.5px] uppercase text-[var(--text-tertiary)]">Documents</p>
                  <p className="mt-0.5 text-[20px] font-semibold leading-none tabular-nums text-[var(--text-primary)]">
                    {dash.documents_count}
                  </p>
                </div>
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-subtle)]/55 px-3 py-2.5">
                  <p className="font-mono text-[9.5px] uppercase text-[var(--text-tertiary)]">Topics</p>
                  <p className="mt-0.5 text-[20px] font-semibold leading-none tabular-nums text-[var(--text-primary)]">
                    {dash.completed_topics_count}/{dash.topics_count}
                  </p>
                </div>
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-subtle)]/55 px-3 py-2.5">
                  <p className="font-mono text-[9.5px] uppercase text-[var(--text-tertiary)]">Indexed Chunks</p>
                  <p className="mt-0.5 text-[20px] font-semibold leading-none tabular-nums text-[var(--text-primary)]">
                    {dash.chunks_count}
                  </p>
                </div>
              </div>
            </div>

            <div className="flex items-center justify-between pt-3 border-t border-[var(--border-subtle)] text-[12px]">
              <span className="text-[var(--text-secondary)]">
                SQLite WAL + FTS5 · {dash.embedding_configured ? "Qdrant vectors active" : "Keyword index active"}
              </span>
              <Link to="/settings?tab=storage" className="font-medium text-[var(--accent-primary)] hover:underline shrink-0">
                Manage
              </Link>
            </div>
          </div>

          <div className="lg:col-span-7 surface-panel rounded-[var(--radius-lg)] p-5 flex flex-col justify-between gap-4">
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <span className="font-mono text-[10.5px] font-medium uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
                    Modular Roadmap
                  </span>
                  <h3 className="mt-0.5 text-[14.5px] font-semibold text-[var(--text-primary)]">
                    Upcoming ScoreOS Modules
                  </h3>
                </div>
                <Link
                  to="/modules"
                  className="inline-flex items-center gap-1 text-[12px] font-medium text-[var(--accent-primary)] hover:underline shrink-0"
                >
                  Module Registry <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
              <p className="text-[12px] text-[var(--text-secondary)]">
                ScoreOS is architected so future assessment and analytics modules plug directly into the same local vault without rewriting your study library.
              </p>

              <div className="flex flex-wrap gap-2 pt-1">
                {upcomingModules.length > 0 ? (
                  upcomingModules.map((mod) => (
                    <Badge key={mod.id} tone="neutral">
                      {mod.name}
                    </Badge>
                  ))
                ) : (
                  <p className="text-[12px] text-[var(--text-tertiary)]">
                    View all core and planned modules inside the Module Registry.
                  </p>
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-[var(--border-subtle)] text-[11.5px] text-[var(--text-tertiary)]">
              <span>{modules.filter((m) => m.is_implemented).length} core module(s) active now</span>
              <span>{upcomingModules.length} planned module slot(s) registered</span>
            </div>
          </div>
        </section>

        {/* Bottom Hardware Telemetry Strip (matches screenshot footer) */}
        <footer className="flex flex-wrap items-center justify-between gap-4 pt-2 border-t border-[var(--border-subtle)] text-[11.5px] text-[var(--text-tertiary)] font-mono">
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
