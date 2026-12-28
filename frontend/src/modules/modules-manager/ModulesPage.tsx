import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { ArrowUpRight, Blocks, Lock } from "lucide-react";
import { Badge, Skeleton } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type { ModuleManifestItem } from "@/types/api";

const CATEGORIES = [
  { id: "all", label: "All" },
  { id: "core", label: "Core" },
  { id: "intelligence", label: "Intelligence" },
  { id: "assessment", label: "Assessment" },
  { id: "analytics", label: "Analytics" },
  { id: "productivity", label: "Productivity" },
] as const;

export function ModulesPage() {
  const [category, setCategory] = useState<string>("all");
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);
  const { data: modules = [], isLoading } = useQuery({
    queryKey: ["modules"],
    queryFn: () => api.get<ModuleManifestItem[]>("/modules"),
  });

  const toggleMut = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      api.patch<ModuleManifestItem>(`/modules/${id}`, { enabled }),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["modules"] });
      queryClient.invalidateQueries({ queryKey: ["adaptive-overview"] });
      pushToast({
        title: `${updated.name} ${updated.enabled ? "enabled" : "disabled"}`,
        description:
          updated.id === "pyq_intelligence"
            ? updated.enabled
              ? "PYQ embeddings and hot-topic hints are now active in AI Chat."
              : "PYQ embeddings are paused in AI Chat."
            : undefined,
        variant: "info",
      });
    },
  });

  if (isLoading) {
    return (
      <div className="mx-auto max-w-[1280px] px-6 sm:px-8 py-7 space-y-5">
        <Skeleton className="h-12 w-64" />
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          <Skeleton className="h-44" />
          <Skeleton className="h-44" />
          <Skeleton className="h-44" />
        </div>
      </div>
    );
  }

  const filtered =
    category === "all" ? modules : modules.filter((m) => m.category === category);
  const activeCount = modules.filter((m) => m.is_core || m.enabled).length;

  return (
    <div className="mx-auto max-w-[1280px] px-6 sm:px-8 py-7 space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
            System Registry · {activeCount} Active / {modules.length - activeCount} Planned
          </p>
          <h2 className="mt-1 font-[var(--font-display)] text-[26px] font-semibold tracking-[-0.03em] text-[var(--text-primary)]">
            Modules
          </h2>
          <p className="mt-1 text-[13px] text-[var(--text-secondary)] max-w-2xl">
            Extensible architecture separating Core Phase 0–3 systems from upcoming optional capabilities.
          </p>
        </div>
      </div>

      {/* Category Filter Segmented Rail */}
      <div className="inline-flex flex-wrap items-center gap-0.5 rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--surface-inset)] p-0.5">
        {CATEGORIES.map((cat) => {
          const active = category === cat.id;
          return (
            <button
              key={cat.id}
              onClick={() => setCategory(cat.id)}
              className={`relative rounded-[7px] px-3 py-1.5 text-[12px] font-medium transition-colors cursor-pointer whitespace-nowrap ${
                active
                  ? "text-[var(--text-primary)]"
                  : "text-[var(--text-tertiary)] hover:text-[var(--text-primary)]"
              }`}
            >
              {active && (
                <motion.span
                  layoutId="module-cat-pill"
                  transition={{ type: "spring", stiffness: 420, damping: 34 }}
                  className="absolute inset-0 rounded-[7px] bg-[var(--surface-elevated)] border border-[var(--border-subtle)] shadow-[var(--shadow-xs)]"
                />
              )}
              <span className="relative z-10">{cat.label}</span>
            </button>
          );
        })}
      </div>

      {/* Balanced 3-Column OS Registry Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {filtered.map((m) => (
          <div
            key={m.id}
            className={`rounded-[var(--radius-md)] p-5 flex flex-col justify-between gap-4 transition-all ${
              m.is_core
                ? "surface-panel"
                : "border border-[var(--border-subtle)] bg-[var(--surface-panel)]/70 hover:border-[var(--border-default)] hover:bg-[var(--surface-panel)]"
            }`}
          >
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div className="inline-flex items-center gap-2">
                  <span
                    className={`status-led ${m.is_core || m.enabled ? "status-led-online" : "status-led-off"}`}
                  />
                  <Badge tone={m.is_core || m.enabled ? "success" : "neutral"}>{m.status_label}</Badge>
                </div>
                <div className="flex items-center gap-2">
                  {m.is_implemented && !m.is_core && (
                    <button
                      type="button"
                      disabled={toggleMut.isPending}
                      onClick={() => toggleMut.mutate({ id: m.id, enabled: !m.enabled })}
                      className={`h-6 rounded-full border px-2 text-[10.5px] font-medium cursor-pointer transition-colors ${
                        m.enabled
                          ? "border-[var(--status-success)]/40 bg-[var(--status-success-soft)]/50 text-[var(--status-success)]"
                          : "border-[var(--border-default)] bg-[var(--surface-panel)] text-[var(--text-tertiary)]"
                      }`}
                    >
                      {m.enabled ? "On" : "Off"}
                    </button>
                  )}
                  <span className="font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--text-tertiary)]">
                    {m.category}
                  </span>
                </div>
              </div>

              <div>
                <h3 className="text-[14.5px] font-semibold tracking-[-0.015em] text-[var(--text-primary)] flex items-center gap-2">
                  {!m.is_core && <Blocks className="h-3.5 w-3.5 text-[var(--text-tertiary)] shrink-0" />}
                  {m.name}
                </h3>
                <p className="mt-1.5 text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
                  {m.description}
                </p>
              </div>
            </div>

            <div className="pt-3 border-t border-[var(--border-subtle)] space-y-2">
              {m.capabilities.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {m.capabilities.slice(0, 3).map((cap) => (
                    <span
                      key={cap}
                      className="rounded-[5px] bg-[var(--surface-subtle)] border border-[var(--border-subtle)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--text-tertiary)]"
                    >
                      {cap}
                    </span>
                  ))}
                </div>
              )}
              <div className="flex items-center justify-between text-[11px] font-mono text-[var(--text-tertiary)]">
                {m.is_core ? (
                  <span className="inline-flex items-center gap-1 font-sans">
                    <Lock className="h-3 w-3" /> Required
                  </span>
                ) : m.is_implemented && m.routes[0] ? (
                  <Link
                    to={m.routes[0]}
                    className="inline-flex items-center gap-1 font-sans font-semibold text-[var(--accent-primary)] hover:underline"
                  >
                    Open module <ArrowUpRight className="h-3.5 w-3.5" />
                  </Link>
                ) : (
                  <span className="truncate">
                    {m.dependencies.length > 0 ? `req: ${m.dependencies[0]}` : "standalone"}
                  </span>
                )}
                <span>v{m.version}</span>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
