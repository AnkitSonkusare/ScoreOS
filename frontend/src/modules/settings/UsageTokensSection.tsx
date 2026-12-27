import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BarChart3,
  Cpu,
  FileText,
  History,
  RotateCcw,
  Zap,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/Overlay";
import { Badge, Skeleton } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type { UsageStatsResponse } from "@/types/api";
import { formatDurationMs, formatRelativeDate } from "@/utils/format";

function fmtTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return String(n);
}

export function UsageTokensSection() {
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);

  const [days, setDays] = useState<7 | 30 | 0>(30);
  const [chartMetric, setChartMetric] = useState<"tokens" | "ai_calls">("tokens");
  const [resetOpen, setResetOpen] = useState(false);

  const { data: stats, isLoading } = useQuery({
    queryKey: ["usage-stats", days],
    queryFn: () => api.get<UsageStatsResponse>(`/stats/usage?days=${days}`),
  });

  const resetMut = useMutation({
    mutationFn: () => api.post<{ deleted_events: number }>("/stats/reset"),
    onSuccess: (res) => {
      setResetOpen(false);
      queryClient.invalidateQueries({ queryKey: ["usage-stats"] });
      pushToast({
        title: "Usage history cleared",
        description: `Removed ${res.deleted_events} recorded event(s). Chats and notes were kept safe.`,
        variant: "success",
      });
    },
  });

  if (isLoading || !stats) {
    return (
      <div className="pt-4 border-t border-[var(--border-subtle)] space-y-3">
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-44 w-full" />
      </div>
    );
  }

  const totalTokenCalls = stats.exact_token_calls + stats.estimated_token_calls;
  const chartData = stats.daily_series.map((d) => ({
    ...d,
    shortDate: d.date.slice(5),
  }));

  return (
    <section className="pt-6 mt-6 border-t border-[var(--border-subtle)] space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-[14.5px] font-semibold text-[var(--text-primary)]">
            Usage &amp; Tokens History
          </h3>
          <p className="text-[12px] text-[var(--text-secondary)]">
            Tracked locally in SQLite. Exact provider counts are shown verbatim; others are marked as est. (~chars/4).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-[var(--radius-xs)] border border-[var(--border-default)] bg-[var(--surface-panel)] p-0.5">
            {(
              [
                { value: 7, label: "7d" },
                { value: 30, label: "30d" },
                { value: 0, label: "All" },
              ] as const
            ).map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => setDays(opt.value)}
                className={`h-7 rounded-[6px] px-2.5 text-[11.5px] font-medium cursor-pointer transition-colors ${
                  days === opt.value
                    ? "bg-[var(--accent-primary)] text-white"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
          <Button variant="ghost" size="sm" onClick={() => setResetOpen(true)}>
            <RotateCcw className="h-3.5 w-3.5" /> Reset
          </Button>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div className="surface-panel rounded-[var(--radius-md)] p-3.5 space-y-1">
          <div className="flex items-center justify-between text-[var(--text-tertiary)]">
            <span className="font-mono text-[10px] uppercase tracking-wider">Total Tokens</span>
            <Zap className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
          </div>
          <p className="text-[22px] font-semibold tracking-tight tabular-nums text-[var(--text-primary)]">
            {fmtTokens(stats.total_tokens)}
          </p>
          <p className="text-[11px] text-[var(--text-tertiary)]">
            {fmtTokens(stats.input_tokens)} in · {fmtTokens(stats.output_tokens)} out
            {totalTokenCalls > 0 && ` (${stats.exact_token_calls} exact / ${stats.estimated_token_calls} est.)`}
          </p>
        </div>

        <div className="surface-panel rounded-[var(--radius-md)] p-3.5 space-y-1">
          <div className="flex items-center justify-between text-[var(--text-tertiary)]">
            <span className="font-mono text-[10px] uppercase tracking-wider">AI Calls &amp; Latency</span>
            <Cpu className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
          </div>
          <p className="text-[22px] font-semibold tracking-tight tabular-nums text-[var(--text-primary)]">
            {stats.total_ai_calls}
          </p>
          <p className="text-[11px] text-[var(--text-tertiary)]">
            Avg chat {stats.avg_chat_latency_ms > 0 ? formatDurationMs(stats.avg_chat_latency_ms) : "—"} · Docs{" "}
            {stats.total_doc_processing_ms > 0 ? formatDurationMs(stats.total_doc_processing_ms) : "—"}
          </p>
        </div>

        <div className="surface-panel rounded-[var(--radius-md)] p-3.5 space-y-1">
          <div className="flex items-center justify-between text-[var(--text-tertiary)]">
            <span className="font-mono text-[10px] uppercase tracking-wider">Chats &amp; Library</span>
            <FileText className="h-3.5 w-3.5 text-[var(--accent-secondary)]" />
          </div>
          <p className="text-[22px] font-semibold tracking-tight tabular-nums text-[var(--text-primary)]">
            {stats.assistant_messages_count}
          </p>
          <p className="text-[11px] text-[var(--text-tertiary)]">
            replies · {stats.conversations_count} chat(s) · {stats.documents_count} doc(s) ({stats.pages_parsed_count}p)
          </p>
        </div>
      </div>

      {/* Daily Trend Chart */}
      <div className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <BarChart3 className="h-4 w-4 text-[var(--accent-primary)]" />
            <h4 className="text-[13px] font-semibold">Daily Activity</h4>
          </div>
          <div className="inline-flex rounded-[var(--radius-xs)] border border-[var(--border-subtle)] bg-[var(--surface-subtle)] p-0.5 text-[11px]">
            {(
              [
                { id: "tokens", label: "Tokens" },
                { id: "ai_calls", label: "AI Calls" },
              ] as const
            ).map((m) => (
              <button
                key={m.id}
                type="button"
                onClick={() => setChartMetric(m.id)}
                className={`rounded-[5px] px-2.5 py-1 font-medium cursor-pointer transition-colors ${
                  chartMetric === m.id
                    ? "bg-[var(--surface-panel)] text-[var(--text-primary)] shadow-[var(--shadow-xs)]"
                    : "text-[var(--text-tertiary)] hover:text-[var(--text-primary)]"
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>
        </div>
        {chartData.length === 0 ? (
          <p className="py-8 text-center text-[12px] text-[var(--text-tertiary)]">
            No activity recorded yet in this window.
          </p>
        ) : (
          <div className="h-[190px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} margin={{ top: 6, right: 6, bottom: 0, left: -12 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" vertical={false} />
                <XAxis
                  dataKey="shortDate"
                  tick={{ fontSize: 10, fill: "var(--text-tertiary)" }}
                  tickLine={false}
                  axisLine={false}
                />
                <YAxis
                  tick={{ fontSize: 10, fill: "var(--text-tertiary)" }}
                  tickLine={false}
                  axisLine={false}
                  tickFormatter={(v) => (chartMetric === "tokens" ? fmtTokens(Number(v)) : String(v))}
                />
                <Tooltip
                  contentStyle={{
                    background: "var(--surface-elevated)",
                    border: "1px solid var(--border-default)",
                    borderRadius: 10,
                    fontSize: 12,
                  }}
                />
                <Bar
                  dataKey={chartMetric}
                  fill={chartMetric === "ai_calls" ? "var(--accent-secondary)" : "var(--accent-primary)"}
                  radius={[4, 4, 0, 0]}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      {/* Breakdown by Feature & Model */}
      <div className="grid lg:grid-cols-2 gap-3.5">
        <div className="surface-panel rounded-[var(--radius-md)] p-4 space-y-2.5">
          <h4 className="text-[13px] font-semibold">By Feature</h4>
          {stats.by_purpose.length === 0 ? (
            <p className="text-[12px] text-[var(--text-tertiary)]">No AI calls yet.</p>
          ) : (
            <div className="divide-y divide-[var(--border-subtle)] text-[12px]">
              {stats.by_purpose.map((p) => (
                <div key={p.purpose} className="flex items-center justify-between gap-3 py-2">
                  <div className="min-w-0">
                    <p className="font-medium text-[var(--text-primary)]">{p.label}</p>
                    <p className="text-[11px] text-[var(--text-tertiary)]">
                      {p.calls} call(s)
                      {p.duration_ms > 0 ? ` · ${formatDurationMs(p.duration_ms)}` : ""}
                      {p.estimated_calls > 0 ? ` · ${p.estimated_calls} est.` : ""}
                    </p>
                  </div>
                  <div className="text-right font-mono tabular-nums shrink-0">
                    <p className="font-semibold text-[var(--text-primary)]">{fmtTokens(p.total_tokens)}</p>
                    <p className="text-[10.5px] text-[var(--text-tertiary)]">
                      {fmtTokens(p.input_tokens)}↑ / {fmtTokens(p.output_tokens)}↓
                    </p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="surface-panel rounded-[var(--radius-md)] p-4 space-y-2.5">
          <h4 className="text-[13px] font-semibold">By Provider &amp; Model</h4>
          {stats.by_model.length === 0 ? (
            <p className="text-[12px] text-[var(--text-tertiary)]">No model usage yet.</p>
          ) : (
            <div className="divide-y divide-[var(--border-subtle)] text-[12px]">
              {stats.by_model.map((m) => (
                <div key={`${m.provider_name}-${m.model}`} className="flex items-center justify-between gap-3 py-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <p className="font-mono text-[11.5px] font-medium text-[var(--text-primary)] truncate">
                        {m.model}
                      </p>
                      {m.is_local && <Badge tone="success">Local</Badge>}
                    </div>
                    <p className="text-[11px] text-[var(--text-tertiary)]">
                      {m.provider_name} · {m.calls} call(s)
                      {m.avg_duration_ms > 0 ? ` · avg ${formatDurationMs(m.avg_duration_ms)}` : ""}
                    </p>
                  </div>
                  <div className="text-right font-mono tabular-nums shrink-0">
                    <p className="font-semibold text-[var(--text-primary)]">{fmtTokens(m.total_tokens)}</p>
                    <p className="text-[10.5px] text-[var(--text-tertiary)]">
                      {m.estimated_calls === 0 ? "exact" : `${m.estimated_calls} est.`}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Recent Token Usage History Table */}
      <div className="surface-panel rounded-[var(--radius-md)] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-[var(--accent-primary)]" />
            <h4 className="text-[13px] font-semibold">Recent Token History</h4>
          </div>
          <span className="font-mono text-[10.5px] text-[var(--text-tertiary)]">
            {stats.documents_count} doc(s) · {stats.pages_parsed_count} page(s) · {stats.assistant_messages_count} replies
          </span>
        </div>

        {stats.recent_history.length === 0 ? (
          <p className="text-[12px] text-[var(--text-tertiary)]">No AI requests recorded yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-[11.5px] border-collapse">
              <thead>
                <tr className="border-b border-[var(--border-subtle)] text-left font-mono text-[9.5px] uppercase tracking-wider text-[var(--text-tertiary)]">
                  <th className="py-2 pr-3">When</th>
                  <th className="py-2 px-2">Feature</th>
                  <th className="py-2 px-2">Model</th>
                  <th className="py-2 px-2">Subject</th>
                  <th className="py-2 px-2 text-right">In / Out</th>
                  <th className="py-2 px-2 text-right">Total</th>
                  <th className="py-2 pl-2 text-right">Time</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {stats.recent_history.map((h) => (
                  <tr key={h.id}>
                    <td className="py-2 pr-3 whitespace-nowrap text-[var(--text-tertiary)]">
                      {formatRelativeDate(h.created_at)}
                    </td>
                    <td className="py-2 px-2 whitespace-nowrap font-medium text-[var(--text-primary)]">
                      {h.label}
                    </td>
                    <td className="py-2 px-2 max-w-[160px] truncate font-mono text-[10.5px] text-[var(--text-secondary)]">
                      {h.model}
                    </td>
                    <td className="py-2 px-2 max-w-[160px] truncate text-[var(--text-secondary)]">
                      {h.subject_name || "General"}
                    </td>
                    <td className="py-2 px-2 text-right whitespace-nowrap font-mono tabular-nums text-[var(--text-secondary)]">
                      {fmtTokens(h.input_tokens)} / {fmtTokens(h.output_tokens)}
                    </td>
                    <td className="py-2 px-2 text-right whitespace-nowrap font-mono tabular-nums font-semibold text-[var(--text-primary)]">
                      {fmtTokens(h.total_tokens)}
                      {h.tokens_estimated ? <span className="ml-1 font-normal text-[9.5px] text-[var(--text-tertiary)]">est</span> : null}
                    </td>
                    <td className="py-2 pl-2 text-right whitespace-nowrap font-mono tabular-nums text-[var(--text-tertiary)]">
                      {h.duration_ms > 0 ? formatDurationMs(h.duration_ms) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* By Subject */}
      {stats.by_subject.length > 0 && (
        <div className="surface-panel rounded-[var(--radius-md)] p-4 space-y-2.5">
          <h4 className="text-[13px] font-semibold">By Subject</h4>
          <div className="overflow-x-auto">
            <table className="w-full text-[12px] border-collapse">
              <thead>
                <tr className="border-b border-[var(--border-subtle)] text-left font-mono text-[9.5px] uppercase tracking-wider text-[var(--text-tertiary)]">
                  <th className="py-1.5 pr-3">Subject</th>
                  <th className="py-1.5 px-3 text-right">Tokens</th>
                  <th className="py-1.5 px-3 text-right">Messages</th>
                  <th className="py-1.5 pl-3 text-right">Open Gaps</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {stats.by_subject.map((s) => (
                  <tr key={s.subject_id || "library"}>
                    <td className="py-2 pr-3 font-medium text-[var(--text-primary)]">{s.subject_name}</td>
                    <td className="py-2 px-3 text-right font-mono tabular-nums text-[var(--text-primary)]">
                      {fmtTokens(s.total_tokens)}
                    </td>
                    <td className="py-2 px-3 text-right font-mono tabular-nums text-[var(--text-secondary)]">
                      {s.messages_count}
                    </td>
                    <td className="py-2 pl-3 text-right font-mono tabular-nums">
                      {s.open_gaps_count > 0 ? (
                        <Badge tone="warning">{s.open_gaps_count}</Badge>
                      ) : (
                        <span className="text-[var(--text-tertiary)]">0</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={resetOpen}
        onClose={() => setResetOpen(false)}
        onConfirm={() => resetMut.mutate()}
        title="Reset usage & token history?"
        description="Clears recorded token and AI call latency history. Your subjects, documents, chats, and Adaptive Learning preferences are untouched."
        loading={resetMut.isPending}
      />
    </section>
  );
}
