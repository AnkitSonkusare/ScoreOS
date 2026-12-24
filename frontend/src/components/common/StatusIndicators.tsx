import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileImage,
  FileSpreadsheet,
  FileText,
  FileType2,
  Loader2,
  Presentation,
} from "lucide-react";
import { Badge } from "@/components/ui/Primitives";
import { cn } from "@/utils/cn";

export function FileTypeIcon({ ext, className }: { ext: string; className?: string }) {
  const e = ext.toLowerCase();
  if (e === "pdf") {
    return (
      <div className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] bg-rose-500/10 text-rose-700 dark:text-rose-400 border border-rose-500/15", className)}>
        <FileText className="h-4 w-4" />
      </div>
    );
  }
  if (e === "docx") {
    return (
      <div className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] bg-blue-500/10 text-blue-700 dark:text-blue-400 border border-blue-500/15", className)}>
        <FileType2 className="h-4 w-4" />
      </div>
    );
  }
  if (e === "pptx") {
    return (
      <div className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] bg-amber-500/10 text-amber-700 dark:text-amber-400 border border-amber-500/15", className)}>
        <Presentation className="h-4 w-4" />
      </div>
    );
  }
  if (e === "csv" || e === "xlsx") {
    return (
      <div className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-500/15", className)}>
        <FileSpreadsheet className="h-4 w-4" />
      </div>
    );
  }
  if (["png", "jpg", "jpeg", "webp"].includes(e)) {
    return (
      <div className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] bg-teal-500/10 text-teal-700 dark:text-teal-400 border border-teal-500/15", className)}>
        <FileImage className="h-4 w-4" />
      </div>
    );
  }
  return (
    <div className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] bg-[var(--surface-subtle)] text-[var(--text-secondary)] border border-[var(--border-subtle)]", className)}>
      <FileText className="h-4 w-4" />
    </div>
  );
}

export function ProcessingStatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase();
  if (s === "completed") {
    return (
      <Badge tone="success">
        <CheckCircle2 className="h-3 w-3" /> Indexed
      </Badge>
    );
  }
  if (s === "failed") {
    return (
      <Badge tone="error">
        <AlertTriangle className="h-3 w-3" /> Failed
      </Badge>
    );
  }
  if (["processing", "extracting", "chunking", "indexing"].includes(s)) {
    const label = s.charAt(0).toUpperCase() + s.slice(1);
    return (
      <Badge tone="accent">
        <Loader2 className="h-3 w-3 animate-spin" /> {label}
      </Badge>
    );
  }
  return (
    <Badge tone="warning">
      <Clock className="h-3 w-3" /> {s === "queued" ? "Queued" : "Uploaded"}
    </Badge>
  );
}

export function TopicStatusBadge({ status }: { status: string }) {
  if (status === "completed") return <Badge tone="success">Completed</Badge>;
  if (status === "in_progress") return <Badge tone="accent">In Progress</Badge>;
  if (status === "needs_revision") return <Badge tone="warning">Needs Revision</Badge>;
  return <Badge tone="neutral">Not Started</Badge>;
}
