import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowRight,
  BookOpen,
  CalendarClock,
  CheckCircle2,
  Clock,
  FileText,
  FileUp,
  Loader2,
  MessageSquareText,
  Plus,
  Sparkles,
  Upload,
} from "lucide-react";
import { FileTypeIcon } from "@/components/common/StatusIndicators";
import { ImportSyllabusModal } from "@/components/workspace/ImportSyllabusModal";
import { Button } from "@/components/ui/Button";
import { Badge, ProgressBar, Skeleton } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import type {
  Conversation,
  DashboardSummary,
  Semester,
  SettingsResponse,
  Subject,
} from "@/types/api";
import { formatDurationMs, formatRelativeDate, formatShortDate, SUBJECT_COLOR_VARS } from "@/utils/format";

function daysUntilExam(examDate: string | null | undefined): number | null {
  if (!examDate) return null;
  const parsed = new Date(`${examDate}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((parsed.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));
}

function examCountdownLabel(days: number): string {
  if (days === 0) return "Today";
  if (days === 1) return "Tomorrow";
  if (days > 1) return `In ${days} days`;
  if (days === -1) return "Yesterday";
  return `${Math.abs(days)}d ago`;
}

function StudentDocStatus({ status }: { status: string }) {
  if (status === "completed") {
    return <Badge tone="success">Ready</Badge>;
  }
  if (status === "failed") {
    return <Badge tone="error">Needs retry</Badge>;
  }
  return (
    <Badge tone="accent">
      <Loader2 className="h-2.5 w-2.5 animate-spin" /> Reading…
    </Badge>
  );
}

export function DashboardPage() {
  const navigate = useNavigate();
  const [importOpen, setImportOpen] = useState(false);

  const { data: dash, isLoading } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api.get<DashboardSummary>("/dashboard/summary"),
    refetchInterval: 10_000,
  });

  const { data: subjects = [] } = useQuery({
    queryKey: ["subjects", "all", ""],
    queryFn: () => api.get<Subject[]>("/subjects"),
  });

  const { data: semesters = [] } = useQuery({
    queryKey: ["semesters"],
    queryFn: () => api.get<Semester[]>("/semesters"),
    staleTime: 60_000,
  });

  const { data: chats = [] } = useQuery({
    queryKey: ["conversations"],
    queryFn: () => api.get<Conversation[]>("/chat/conversations"),
    staleTime: 15_000,
  });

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

  const upcomingExams = useMemo(() => {
    return subjects
      .map((s) => ({ subject: s, days: daysUntilExam(s.exam_date) }))
      .filter((item): item is { subject: Subject; days: number } => item.days !== null && item.days >= 0)
      .sort((a, b) => a.days - b.days);
  }, [subjects]);

  const activeUploads = useMemo(
    () =>
      (dash?.active_jobs || []).filter((j) =>
        ["queued", "processing", "extracting", "chunking", "indexing", "failed"].includes(j.status)
      ),
    [dash?.active_jobs]
  );

  if (isLoading || !dash) {
    return (
      <div className="mx-auto max-w-[1240px] px-6 sm:px-8 py-8 space-y-6">
        <Skeleton className="h-16 w-72" />
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
          <Skeleton className="h-28" />
          <Skeleton className="h-28" />
          <Skeleton className="h-28" />
          <Skeleton className="h-28" />
        </div>
        <div className="grid lg:grid-cols-12 gap-6">
          <Skeleton className="lg:col-span-8 h-72" />
          <Skeleton className="lg:col-span-4 h-72" />
        </div>
      </div>
    );
  }

  const isEmpty = dash.subjects_count === 0 && dash.documents_count === 0;
  const syllabusPct =
    dash.topics_count > 0 ? Math.round((dash.completed_topics_count / dash.topics_count) * 100) : 0;
  const nextExam = upcomingExams[0] || null;
  const studyChats = chats.filter((c) => c.message_count > 0).slice(0, 4);

  if (isEmpty) {
    return (
      <div className="mx-auto max-w-[960px] px-6 sm:px-8 py-12 space-y-6">
        <div className="space-y-1">
          <p className="font-mono text-[10.5px] uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
            Student Dashboard
          </p>
          <h1 className="font-[var(--font-display)] text-[28px] font-semibold tracking-[-0.03em] text-[var(--text-primary)]">
            {greeting}, {greetingName}
          </h1>
          <p className="text-[13.5px] text-[var(--text-secondary)]">
            Add your first subject or import a syllabus to start tracking progress, exams, and notes here.
          </p>
        </div>

        <div className="surface-panel rounded-[var(--radius-lg)] p-8 text-center space-y-5">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-[14px] border border-[var(--border-default)] bg-[var(--surface-elevated)] text-[var(--accent-primary)] shadow-[var(--shadow-sm)]">
            <BookOpen className="h-5 w-5" />
          </div>
          <div className="space-y-1.5 max-w-md mx-auto">
            <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">
              Your semester desk is clean and ready
            </h2>
            <p className="text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
              Once you add subjects, upload notes, or set exam dates, this dashboard automatically highlights what to study next.
            </p>
          </div>
          <div className="flex flex-wrap items-center justify-center gap-2.5">
            <Button variant="primary" size="md" onClick={() => setImportOpen(true)}>
              <FileUp className="h-4 w-4" /> Import Syllabus
            </Button>
            <Button variant="secondary" size="md" onClick={() => navigate("/workspace?new=1")}>
              <Plus className="h-4 w-4" /> Create Subject
            </Button>
            <Button variant="secondary" size="md" onClick={() => navigate("/library?upload=1")}>
              <Upload className="h-4 w-4" /> Upload Notes
            </Button>
          </div>
          <div className="pt-2">
            <Link to="/" className="text-[12px] font-medium text-[var(--accent-primary)] hover:underline">
              Explore how ScoreOS works →
            </Link>
          </div>
        </div>

        <ImportSyllabusModal
          open={importOpen}
          onClose={() => setImportOpen(false)}
          semesters={semesters}
          subjects={subjects}
        />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[1240px] px-6 sm:px-8 py-7 space-y-6">
      {/* Clean Student Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-[11px] font-mono uppercase tracking-[0.06em] text-[var(--text-tertiary)]">
            <span className="status-led status-led-online" />
            <span>
              {dash.current_semester
                ? `${dash.current_semester.name}${dash.current_semester.academic_year ? ` · ${dash.current_semester.academic_year}` : ""}`
                : "Personal Study Desk"}
            </span>
          </div>
          <h1 className="mt-1.5 font-[var(--font-display)] text-[26px] font-semibold tracking-[-0.03em] text-[var(--text-primary)]">
            {greeting}, {greetingName}
          </h1>
          <p className="mt-0.5 text-[13px] text-[var(--text-secondary)]">
            {nextExam
              ? `Next exam: ${nextExam.subject.name} (${examCountdownLabel(nextExam.days).toLowerCase()}).`
              : dash.topics_count > 0
              ? `${dash.completed_topics_count} of ${dash.topics_count} syllabus topics completed so far.`
              : "Keep your subjects, notes, and revision sessions moving forward."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" size="sm" onClick={() => setImportOpen(true)}>
            <FileUp className="h-3.5 w-3.5" /> Import Syllabus
          </Button>
          <Button variant="secondary" size="sm" onClick={() => navigate("/library?upload=1")}>
            <Upload className="h-3.5 w-3.5" /> Upload Notes
          </Button>
          <Button variant="primary" size="sm" onClick={() => navigate("/chat")}>
            <MessageSquareText className="h-3.5 w-3.5" /> Ask AI
          </Button>
        </div>
      </div>

      {/* 4 Student-Focused KPI Cards (Zero backend/database jargon) */}
      <section className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
        <Link
          to="/workspace"
          className="card-interactive rounded-[var(--radius-md)] p-4 flex flex-col justify-between gap-3"
        >
          <div className="flex items-center justify-between">
            <span className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
              Syllabus Progress
            </span>
            <CheckCircle2 className="h-3.5 w-3.5 text-[var(--accent-secondary)]" />
          </div>
          <div className="space-y-2">
            <p className="font-[var(--font-display)] text-[28px] font-semibold leading-none tracking-[-0.035em] text-[var(--text-primary)] tabular-nums">
              {syllabusPct}%
            </p>
            <ProgressBar value={syllabusPct} tone="teal" />
            <p className="text-[11.5px] text-[var(--text-secondary)]">
              {dash.topics_count > 0
                ? `${dash.completed_topics_count} of ${dash.topics_count} topics done`
                : "Add units in Workspace"}
            </p>
          </div>
        </Link>

        <Link
          to="/workspace"
          className="card-interactive rounded-[var(--radius-md)] p-4 flex flex-col justify-between gap-3"
        >
          <div className="flex items-center justify-between">
            <span className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
              Subjects
            </span>
            <BookOpen className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
          </div>
          <div>
            <p className="font-[var(--font-display)] text-[28px] font-semibold leading-none tracking-[-0.035em] text-[var(--text-primary)] tabular-nums">
              {dash.subjects_count}
            </p>
            <p className="mt-1.5 text-[11.5px] text-[var(--text-secondary)] truncate">
              {dash.current_semester?.name ?? "Across all semesters"}
            </p>
          </div>
        </Link>

        <Link
          to="/library"
          className="card-interactive rounded-[var(--radius-md)] p-4 flex flex-col justify-between gap-3"
        >
          <div className="flex items-center justify-between">
            <span className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
              Study Materials
            </span>
            <FileText className="h-3.5 w-3.5 text-[var(--text-tertiary)]" />
          </div>
          <div>
            <p className="font-[var(--font-display)] text-[28px] font-semibold leading-none tracking-[-0.035em] text-[var(--text-primary)] tabular-nums">
              {dash.documents_count}
            </p>
            <p className="mt-1.5 text-[11.5px] text-[var(--text-secondary)] truncate">
              {dash.processing_documents_count > 0
                ? `${dash.processing_documents_count} reading right now`
                : dash.failed_documents_count > 0
                ? `${dash.failed_documents_count} need attention`
                : `${dash.indexed_documents_count} ready to study`}
            </p>
          </div>
        </Link>

        <Link
          to={nextExam ? `/workspace/${nextExam.subject.id}` : "/workspace"}
          className="card-interactive rounded-[var(--radius-md)] p-4 flex flex-col justify-between gap-3"
        >
          <div className="flex items-center justify-between">
            <span className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
              Next Exam
            </span>
            <CalendarClock className="h-3.5 w-3.5 text-[var(--status-warning)]" />
          </div>
          <div>
            <p className="font-[var(--font-display)] text-[22px] font-semibold leading-tight tracking-[-0.025em] text-[var(--text-primary)] truncate">
              {nextExam ? examCountdownLabel(nextExam.days) : "No dates set"}
            </p>
            <p className="mt-1.5 text-[11.5px] text-[var(--text-secondary)] truncate">
              {nextExam
                ? `${nextExam.subject.name} · ${formatShortDate(nextExam.subject.exam_date)}`
                : "Set exam dates inside subjects"}
            </p>
          </div>
        </Link>
      </section>

      {/* Live Upload/Processing Alert Bar — shown ONLY while something is actively running or failed */}
      {activeUploads.length > 0 && (
        <section className="surface-panel rounded-[var(--radius-md)] border border-[var(--accent-primary)]/25 divide-y divide-[var(--border-subtle)] overflow-hidden">
          {activeUploads.slice(0, 3).map((job) => {
            const running = ["queued", "processing", "extracting", "chunking", "indexing"].includes(job.status);
            return (
              <div key={job.id} className="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="min-w-0 flex-1 space-y-1.5">
                  <div className="flex items-center gap-2">
                    {running && <Loader2 className="h-3.5 w-3.5 text-[var(--accent-primary)] animate-spin shrink-0" />}
                    <p className="truncate text-[12.5px] font-semibold text-[var(--text-primary)]">
                      {job.document_name || "Document"}
                    </p>
                    <StudentDocStatus status={job.status} />
                  </div>
                  {running && <ProgressBar value={job.progress} tone="primary" />}
                  <p className="text-[11.5px] text-[var(--text-secondary)] truncate">
                    {job.error_message || job.stage_message || "Preparing your study file…"}
                  </p>
                </div>
                <Button variant="ghost" size="sm" onClick={() => navigate(`/library?doc=${job.document_id}`)}>
                  View in Library
                </Button>
              </div>
            );
          })}
        </section>
      )}

      {/* Main Content Split */}
      <div className="grid lg:grid-cols-12 gap-6 items-start">
        <div className="lg:col-span-8 space-y-6">
          {/* Continue Studying */}
          <section className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">Continue Studying</h2>
              <Link
                to="/workspace"
                className="inline-flex items-center gap-1 text-[12px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              >
                All subjects <ArrowRight className="h-3 w-3" />
              </Link>
            </div>

            {dash.recent_subjects.length === 0 ? (
              <div className="surface-panel rounded-[var(--radius-md)] p-6 text-center space-y-2">
                <p className="text-[13px] text-[var(--text-secondary)]">No subjects created yet.</p>
                <Button variant="secondary" size="sm" onClick={() => navigate("/workspace?new=1")}>
                  <Plus className="h-3.5 w-3.5" /> Add Subject
                </Button>
              </div>
            ) : (
              <div className="grid sm:grid-cols-2 gap-3.5">
                {dash.recent_subjects.slice(0, 4).map((subj) => {
                  const pct =
                    subj.topic_count > 0
                      ? Math.round((subj.completed_topic_count / subj.topic_count) * 100)
                      : 0;
                  const spineColor = SUBJECT_COLOR_VARS[subj.color_token] || "var(--accent-primary)";
                  const days = daysUntilExam(subj.exam_date);
                  return (
                    <div
                      key={subj.id}
                      className="card-interactive relative overflow-hidden rounded-[var(--radius-md)] pl-5 pr-4 py-4 flex flex-col justify-between gap-3.5"
                    >
                      <span
                        className="absolute left-0 top-0 bottom-0 w-1"
                        style={{ backgroundColor: spineColor }}
                      />
                      <div className="flex items-start justify-between gap-2">
                        <Link to={`/workspace/${subj.id}`} className="min-w-0 flex-1">
                          <div className="flex items-center gap-2 flex-wrap">
                            {subj.code && (
                              <span className="font-mono text-[10px] uppercase text-[var(--text-tertiary)]">
                                {subj.code}
                              </span>
                            )}
                            {days !== null && days >= 0 && (
                              <Badge tone={days <= 7 ? "warning" : "teal"}>
                                Exam {examCountdownLabel(days).toLowerCase()}
                              </Badge>
                            )}
                          </div>
                          <h3 className="mt-1 truncate text-[15px] font-semibold tracking-[-0.015em] text-[var(--text-primary)]">
                            {subj.name}
                          </h3>
                        </Link>
                        <button
                          type="button"
                          onClick={() => navigate(`/chat?subject=${subj.id}`)}
                          title={`Study ${subj.name} with AI`}
                          className="rounded-full border border-[var(--border-subtle)] bg-[var(--surface-elevated)] p-1.5 text-[var(--text-secondary)] hover:border-[var(--accent-primary)] hover:text-[var(--accent-primary)] transition-colors cursor-pointer shrink-0"
                        >
                          <Sparkles className="h-3.5 w-3.5" />
                        </button>
                      </div>

                      <Link to={`/workspace/${subj.id}`} className="space-y-1.5">
                        <div className="flex items-center justify-between text-[11.5px] text-[var(--text-secondary)]">
                          <span>
                            {subj.topic_count > 0
                              ? `${subj.completed_topic_count}/${subj.topic_count} topics done`
                              : "No syllabus topics yet"}
                          </span>
                          <span className="font-mono text-[11px] tabular-nums text-[var(--text-tertiary)]">
                            {subj.document_count} file{subj.document_count === 1 ? "" : "s"}
                          </span>
                        </div>
                        <ProgressBar value={pct} tone="teal" />
                      </Link>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* Recent Study Notes */}
          <section className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">Recent Notes & Materials</h2>
              <Link
                to="/library"
                className="inline-flex items-center gap-1 text-[12px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              >
                Open Library <ArrowRight className="h-3 w-3" />
              </Link>
            </div>

            <div className="surface-panel rounded-[var(--radius-md)] overflow-hidden">
              {dash.recent_documents.length === 0 ? (
                <div className="p-8 text-center space-y-2.5">
                  <p className="text-[12.5px] text-[var(--text-secondary)]">
                    No study materials uploaded yet.
                  </p>
                  <Button variant="secondary" size="sm" onClick={() => navigate("/library?upload=1")}>
                    <Upload className="h-3.5 w-3.5" /> Upload Your First Note
                  </Button>
                </div>
              ) : (
                <div className="divide-y divide-[var(--border-subtle)]">
                  {dash.recent_documents.slice(0, 6).map((doc) => (
                    <button
                      key={doc.id}
                      type="button"
                      onClick={() => navigate(`/library?doc=${doc.id}`)}
                      className="w-full px-4 py-3 flex items-center justify-between gap-3 text-left hover:bg-[var(--surface-subtle)]/55 transition-colors cursor-pointer"
                    >
                      <div className="flex items-center gap-3 min-w-0">
                        <FileTypeIcon ext={doc.file_ext} className="h-8 w-8 rounded-[8px] shrink-0" />
                        <div className="min-w-0">
                          <p className="truncate text-[13px] font-medium text-[var(--text-primary)] max-w-[340px]">
                            {doc.original_filename}
                          </p>
                          <p className="truncate text-[11.5px] text-[var(--text-tertiary)]">
                            {doc.subject_name || "General Library"}
                            {doc.page_count > 0 ? ` · ${doc.page_count} page${doc.page_count === 1 ? "" : "s"}` : ""}
                            {doc.processing_ms != null ? ` · ${formatDurationMs(doc.processing_ms)}` : ""}
                          </p>
                        </div>
                      </div>
                      <div className="flex items-center gap-3 shrink-0">
                        <StudentDocStatus status={doc.status} />
                        <span className="hidden sm:inline font-mono text-[11px] text-[var(--text-tertiary)]">
                          {formatRelativeDate(doc.uploaded_at)}
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </section>
        </div>

        {/* Right Student Focus Rail */}
        <div className="lg:col-span-4 space-y-5">
          {/* Upcoming Exams */}
          <section className="surface-panel rounded-[var(--radius-md)] overflow-hidden">
            <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/45">
              <h2 className="text-[13px] font-semibold text-[var(--text-primary)] flex items-center gap-1.5">
                <CalendarClock className="h-3.5 w-3.5 text-[var(--status-warning)]" />
                Upcoming Exams
              </h2>
              <Link to="/workspace" className="text-[11px] font-medium text-[var(--accent-primary)] hover:underline">
                Edit dates
              </Link>
            </div>
            {upcomingExams.length === 0 ? (
              <div className="p-4 text-[12px] text-[var(--text-tertiary)]">
                No upcoming exam dates set yet. Add exam dates inside any subject to see countdowns here.
              </div>
            ) : (
              <div className="divide-y divide-[var(--border-subtle)]">
                {upcomingExams.slice(0, 5).map(({ subject, days }) => (
                  <Link
                    key={subject.id}
                    to={`/workspace/${subject.id}`}
                    className="px-4 py-3 flex items-center justify-between gap-3 hover:bg-[var(--surface-subtle)]/50 transition-colors"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-[12.5px] font-medium text-[var(--text-primary)]">
                        {subject.name}
                      </p>
                      <p className="text-[11px] text-[var(--text-tertiary)]">
                        {formatShortDate(subject.exam_date)}
                      </p>
                    </div>
                    <Badge tone={days <= 7 ? "warning" : "neutral"}>
                      {examCountdownLabel(days)}
                    </Badge>
                  </Link>
                ))}
              </div>
            )}
          </section>

          {/* Recent Study Chats */}
          <section className="surface-panel rounded-[var(--radius-md)] overflow-hidden">
            <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/45">
              <h2 className="text-[13px] font-semibold text-[var(--text-primary)] flex items-center gap-1.5">
                <MessageSquareText className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
                Recent Study Chats
              </h2>
              <Link to="/chat" className="text-[11px] font-medium text-[var(--accent-primary)] hover:underline">
                New chat
              </Link>
            </div>
            {studyChats.length === 0 ? (
              <div className="p-4 space-y-2.5 text-[12px] text-[var(--text-tertiary)]">
                <p>No study conversations yet. Ask a question from your uploaded notes anytime.</p>
                <Button variant="secondary" size="sm" onClick={() => navigate("/chat")}>
                  Start Study Chat
                </Button>
              </div>
            ) : (
              <div className="divide-y divide-[var(--border-subtle)]">
                {studyChats.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => navigate(`/chat/${c.id}`)}
                    className="w-full px-4 py-3 flex items-start justify-between gap-3 text-left hover:bg-[var(--surface-subtle)]/50 transition-colors cursor-pointer"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-[12.5px] font-medium text-[var(--text-primary)]">
                        {c.title}
                      </p>
                      <p className="truncate text-[11px] text-[var(--text-tertiary)]">
                        {c.subject_name || "Entire Library"} · {c.message_count} msg{c.message_count === 1 ? "" : "s"}
                      </p>
                    </div>
                    <span className="inline-flex items-center gap-1 font-mono text-[10.5px] text-[var(--text-tertiary)] shrink-0">
                      <Clock className="h-2.5 w-2.5" />
                      {formatRelativeDate(c.updated_at)}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>

      <ImportSyllabusModal
        open={importOpen}
        onClose={() => setImportOpen(false)}
        semesters={semesters}
        subjects={subjects}
      />
    </div>
  );
}
