import React from "react";
import { cn } from "@/utils/cn";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "accent" | "secondary" | "ghost" | "danger" | "outline";
  size?: "sm" | "md" | "lg" | "icon";
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "secondary", size = "md", type = "button", ...props }, ref) => {
    const variants: Record<string, string> = {
      primary:
        "bg-[var(--cta-bg)] text-[var(--cta-fg)] hover:bg-[var(--cta-hover)] shadow-[var(--cta-shadow)] active:translate-y-[0.5px]",
      accent:
        "bg-[var(--accent-primary)] text-[var(--accent-primary-fg)] hover:bg-[var(--accent-primary-hover)] shadow-[0_1px_2px_rgba(10,12,18,0.2),inset_0_1px_0_rgba(255,255,255,0.24)] active:translate-y-[0.5px]",
      secondary:
        "bg-[var(--surface-elevated)] text-[var(--text-primary)] border border-[var(--border-default)] hover:bg-[var(--surface-hover)] hover:border-[var(--border-strong)] shadow-[var(--shadow-xs)] active:translate-y-[0.5px]",
      outline:
        "bg-transparent text-[var(--text-primary)] border border-[var(--border-default)] hover:bg-[var(--surface-subtle)]",
      ghost:
        "bg-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-subtle)]",
      danger:
        "bg-[var(--status-error)] text-white hover:opacity-90 shadow-[0_1px_2px_rgba(0,0,0,0.22)]",
    };

    const sizes: Record<string, string> = {
      sm: "h-8 px-3 text-[12px] gap-1.5 rounded-[var(--radius-xs)]",
      md: "h-9 px-3.5 text-[12.5px] gap-2 rounded-[var(--radius-sm)]",
      lg: "h-10 px-4.5 text-[13px] gap-2 rounded-[var(--radius-sm)]",
      icon: "h-9 w-9 p-0 rounded-[var(--radius-sm)]",
    };

    return (
      <button
        ref={ref}
        type={type}
        className={cn(
          "inline-flex items-center justify-center font-medium tracking-[-0.01em] transition-all duration-150 cursor-pointer disabled:opacity-45 disabled:pointer-events-none select-none whitespace-nowrap",
          variants[variant],
          sizes[size],
          className
        )}
        {...props}
      />
    );
  }
);
Button.displayName = "Button";
