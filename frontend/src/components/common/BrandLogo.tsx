import { cn } from "@/utils/cn";

/**
 * Theme-aware circular ScoreOS emblem.
 * Uses CSS dark-mode switching so light/dark logos swap instantaneously with zero flicker.
 */
export function ScoreOSLogoMark({
  className,
  alt = "ScoreOS",
}: {
  className?: string;
  alt?: string;
}) {
  return (
    <span className={cn("relative inline-flex shrink-0 items-center justify-center rounded-full overflow-hidden", className)}>
      <img
        src="/brand/scoreos-logo-light.png"
        alt={alt}
        className="h-full w-full object-cover dark:hidden"
      />
      <img
        src="/brand/scoreos-logo-dark.png"
        alt={alt}
        className="hidden h-full w-full object-cover dark:block"
      />
    </span>
  );
}

export function BrandLogo({
  collapsed = false,
  className,
}: {
  collapsed?: boolean;
  className?: string;
}) {
  return (
    <div className={cn("flex items-center gap-2.5 select-none", className)}>
      <ScoreOSLogoMark className="h-8 w-8 ring-1 ring-[var(--border-default)] shadow-[0_2px_8px_rgba(10,12,18,0.18)]" />
      {!collapsed && (
        <div className="flex flex-col leading-none">
          <div className="flex items-center gap-1.5">
            <span className="font-[var(--font-display)] text-[14.5px] font-semibold tracking-[-0.03em] text-[var(--text-primary)]">
              ScoreOS
            </span>
            <span className="rounded-[4px] border border-[var(--border-default)] bg-[var(--surface-panel)] px-1 py-[1px] font-mono text-[9px] font-medium text-[var(--text-tertiary)] leading-none">
              0.1
            </span>
          </div>
          <span className="mt-0.5 text-[10px] font-medium tracking-[0.02em] text-[var(--text-tertiary)]">
            Academic OS
          </span>
        </div>
      )}
    </div>
  );
}
