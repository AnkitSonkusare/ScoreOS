import { AnimatePresence, motion } from "framer-motion";
import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";
import { useAppStore } from "@/stores/useAppStore";
import { cn } from "@/utils/cn";

export function ToastViewport() {
  const { toasts, dismissToast } = useAppStore();

  return (
    <div className="fixed bottom-4 right-4 z-[60] flex w-full max-w-sm flex-col gap-2 pointer-events-none px-4 sm:px-0">
      <AnimatePresence initial={false}>
        {toasts.map((t) => {
          const Icon =
            t.variant === "success"
              ? CheckCircle2
              : t.variant === "error" || t.variant === "warning"
              ? AlertCircle
              : Info;
          const color =
            t.variant === "success"
              ? "text-[var(--status-success)]"
              : t.variant === "error"
              ? "text-[var(--status-error)]"
              : t.variant === "warning"
              ? "text-[var(--status-warning)]"
              : "text-[var(--accent-primary)]";
          return (
            <motion.div
              key={t.id}
              initial={{ opacity: 0, y: 12, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, x: 24, scale: 0.95 }}
              transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
              className="pointer-events-auto surface-elevated rounded-[var(--radius-md)] p-3.5 flex items-start gap-3"
            >
              <Icon className={cn("h-4 w-4 mt-0.5 shrink-0", color)} />
              <div className="min-w-0 flex-1">
                <p className="text-[13px] font-medium text-[var(--text-primary)]">{t.title}</p>
                {t.description && (
                  <p className="mt-0.5 text-xs text-[var(--text-secondary)]">{t.description}</p>
                )}
              </div>
              <button
                onClick={() => dismissToast(t.id)}
                className="text-[var(--text-tertiary)] hover:text-[var(--text-primary)] cursor-pointer p-0.5"
                aria-label="Dismiss notification"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </motion.div>
          );
        })}
      </AnimatePresence>
    </div>
  );
}
