import React from "react";
import { cn } from "@/utils/cn";

export function Badge({
  children,
  tone = "neutral",
  className,
}: {
  children: React.ReactNode;
  tone?: "neutral" | "accent" | "teal" | "success" | "warning" | "error";
  className?: string;
}) {
  const tones: Record<string, string> = {
    neutral: "bg-[var(--surface-subtle)] text-[var(--text-secondary)] border-[var(--border-subtle)]",
    accent: "bg-[var(--accent-primary-soft)] text-[var(--accent-primary)] border-transparent",
    teal: "bg-[var(--accent-secondary-soft)] text-[var(--accent-secondary)] border-transparent",
    success: "bg-[var(--status-success-soft)] text-[var(--status-success)] border-transparent",
    warning: "bg-[var(--status-warning-soft)] text-[var(--status-warning)] border-transparent",
    error: "bg-[var(--status-error-soft)] text-[var(--status-error)] border-transparent",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-[var(--radius-full)] border px-2 py-0.5 text-[11px] font-medium leading-tight whitespace-nowrap",
        tones[tone],
        className
      )}
    >
      {children}
    </span>
  );
}

export function ProgressBar({
  value,
  tone = "primary",
  className,
}: {
  value: number;
  tone?: "primary" | "teal" | "success" | "error";
  className?: string;
}) {
  const clamped = Math.max(0, Math.min(100, value));
  const colors: Record<string, string> = {
    primary: "bg-[var(--accent-primary)]",
    teal: "bg-[var(--accent-secondary)]",
    success: "bg-[var(--status-success)]",
    error: "bg-[var(--status-error)]",
  };
  return (
    <div
      className={cn(
        "h-1.5 w-full overflow-hidden rounded-full bg-[var(--surface-inset)]",
        className
      )}
    >
      <div
        className={cn("h-full rounded-full transition-all duration-300 ease-out", colors[tone])}
        style={{ width: `${clamped}%` }}
      />
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        "animate-pulse rounded-[var(--radius-sm)] bg-[var(--surface-hover)]",
        className
      )}
    />
  );
}

export function Divider({ className }: { className?: string }) {
  return <div className={cn("h-px w-full bg-[var(--border-subtle)]", className)} />;
}
