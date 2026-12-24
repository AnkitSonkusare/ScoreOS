export function formatBytes(bytes: number): string {
  if (bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / Math.pow(1024, i);
  return `${value >= 10 || i === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[i]}`;
}

export function formatRelativeDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const diffSec = Math.floor((Date.now() - date.getTime()) / 1000);
  if (diffSec < 45) return "Just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 7) return `${diffDay}d ago`;
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: diffDay > 300 ? "numeric" : undefined });
}

export function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export function formatDurationMs(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return "—";
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const totalSec = ms / 1000;
  if (totalSec < 60) return `${totalSec.toFixed(totalSec < 10 ? 1 : 1)}s`;
  const mins = Math.floor(totalSec / 60);
  const secs = Math.round(totalSec % 60);
  if (mins < 60) return secs > 0 ? `${mins}m ${secs}s` : `${mins}m`;
  const hrs = Math.floor(mins / 60);
  const remMins = mins % 60;
  return remMins > 0 ? `${hrs}h ${remMins}m` : `${hrs}h`;
}

export function formatElapsedSince(isoOrEpoch: string | number | null | undefined, nowMs: number = Date.now()): string {
  if (isoOrEpoch == null) return "—";
  const startMs = typeof isoOrEpoch === "number" ? isoOrEpoch : new Date(isoOrEpoch).getTime();
  if (Number.isNaN(startMs)) return "—";
  return formatDurationMs(Math.max(0, nowMs - startMs));
}

export const SUBJECT_COLOR_VARS: Record<string, string> = {
  cobalt: "var(--subj-cobalt)",
  teal: "var(--subj-teal)",
  slate: "var(--subj-slate)",
  emerald: "var(--subj-emerald)",
  amber: "var(--subj-amber)",
  rose: "var(--subj-rose)",
  indigo: "var(--subj-indigo)",
};

export const DOCUMENT_CATEGORIES = [
  { value: "lecture_notes", label: "Lecture Notes" },
  { value: "syllabus", label: "Official Syllabus" },
  { value: "textbook", label: "Textbook" },
  { value: "reference_book", label: "Reference Book" },
  { value: "pyq", label: "Previous Year Paper" },
  { value: "assignment", label: "Assignment" },
  { value: "question_bank", label: "Question Bank" },
  { value: "handwritten_notes", label: "Handwritten Notes" },
  { value: "presentation", label: "Presentation" },
  { value: "other", label: "Other" },
] as const;

export const SUPPORTED_EXTENSIONS = [
  "pdf",
  "docx",
  "pptx",
  "txt",
  "md",
  "png",
  "jpg",
  "jpeg",
  "webp",
  "csv",
  "xlsx",
];
