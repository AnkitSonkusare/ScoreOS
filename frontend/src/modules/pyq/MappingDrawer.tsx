import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { History, Lock, Plus, Sparkles, Star, Trash2 } from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { Button } from "@/components/ui/Button";
import { Input, Label, Select } from "@/components/ui/FormControls";
import { Drawer } from "@/components/ui/Overlay";
import { Badge } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type { SubjectDetail } from "@/types/api";
import type { PyqQuestionItem } from "@/types/pyq";
import type { PyqMappingHistoryItem, PyqTopicMapping } from "@/types/pyqIntelligence";
import { formatRelativeDate } from "@/utils/format";

interface DraftRow {
  key: string;
  unit_id: string;
  topic_id: string;
  subtopic_id: string;
  is_primary: boolean;
}

export function MappingDrawer({
  question,
  open,
  onClose,
  onSaved,
}: {
  question: PyqQuestionItem | null;
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);
  const [tab, setTab] = useState<"edit" | "history">("edit");
  const [rows, setRows] = useState<DraftRow[]>([]);
  const [note, setNote] = useState("");

  const { data: subj } = useQuery({
    queryKey: ["subject", question?.subject_id],
    queryFn: () => api.get<SubjectDetail>(`/subjects/${question!.subject_id}`),
    enabled: open && !!question?.subject_id,
  });

  const { data: currentMaps = [] } = useQuery({
    queryKey: ["pyq-q-maps", question?.id],
    queryFn: () => api.get<PyqTopicMapping[]>(`/pyq/questions/${question!.id}/mappings`),
    enabled: open && !!question?.id,
  });

  const { data: history = [] } = useQuery({
    queryKey: ["pyq-q-map-hist", question?.id],
    queryFn: () => api.get<PyqMappingHistoryItem[]>(`/pyq/questions/${question!.id}/mapping-history`),
    enabled: open && !!question?.id && tab === "history",
  });

  useEffect(() => {
    if (!open) return;
    setTab("edit");
    setNote("");
  }, [open, question?.id]);

  useEffect(() => {
    if (!open) return;
    if (currentMaps.length > 0) {
      setRows(
        currentMaps.map((m, idx) => ({
          key: m.id || String(idx),
          unit_id: m.unit_id || "",
          topic_id: m.topic_id || "",
          subtopic_id: m.subtopic_id || "",
          is_primary: m.is_primary,
        }))
      );
    } else if (question?.unit_id || question?.topic_id) {
      setRows([
        {
          key: "initial",
          unit_id: question.unit_id || "",
          topic_id: question.topic_id || "",
          subtopic_id: "",
          is_primary: true,
        },
      ]);
    } else {
      setRows([]);
    }
  }, [open, currentMaps, question]);

  const saveMut = useMutation({
    mutationFn: () =>
      api.put<PyqTopicMapping[]>(`/pyq/questions/${question!.id}/mappings`, {
        mappings: rows
          .filter((r) => r.unit_id || r.topic_id || r.subtopic_id)
          .map((r) => ({
            unit_id: r.unit_id || null,
            topic_id: r.topic_id || null,
            subtopic_id: r.subtopic_id || null,
            is_primary: r.is_primary,
          })),
        note: note.trim() || null,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["pyq-q-maps", question?.id] });
      queryClient.invalidateQueries({ queryKey: ["pyq-q-map-hist", question?.id] });
      onSaved();
      pushToast({
        title: "Mappings saved & locked",
        description: "Manual mappings will survive future auto-map re-runs.",
        variant: "success",
      });
      onClose();
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not save mappings", description: err.message, variant: "error" });
    },
  });

  const allTopics = subj?.units.flatMap((u) => u.topics.map((t) => ({ ...t, unit_id: u.id }))) || [];
  const topTopicsForUnit = (uid: string) =>
    allTopics.filter((t) => (!uid || t.unit_id === uid) && !t.parent_topic_id);
  const subtopicsForTopic = (tid: string) =>
    tid ? allTopics.filter((t) => t.parent_topic_id === tid) : [];

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="Syllabus Topic Mapping"
      subtitle={
        question
          ? `${question.paper_label || "PYQ"} · ${question.question_number}${question.sub_label || ""}`
          : undefined
      }
    >
      {question && (
        <div className="p-5 space-y-4">
          <div className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3.5">
            <AcademicMarkdown content={question.question_text} className="text-[13px]" />
          </div>

          <div className="inline-flex rounded-[8px] border border-[var(--border-subtle)] bg-[var(--surface-inset)] p-0.5 text-[11.5px]">
            <button
              type="button"
              onClick={() => setTab("edit")}
              className={`inline-flex items-center gap-1 rounded-[6px] px-3 py-1 font-medium cursor-pointer ${
                tab === "edit"
                  ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-xs)]"
                  : "text-[var(--text-tertiary)]"
              }`}
            >
              <Lock className="h-3 w-3" /> Topics ({rows.length})
            </button>
            <button
              type="button"
              onClick={() => setTab("history")}
              className={`inline-flex items-center gap-1 rounded-[6px] px-3 py-1 font-medium cursor-pointer ${
                tab === "history"
                  ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-xs)]"
                  : "text-[var(--text-tertiary)]"
              }`}
            >
              <History className="h-3 w-3" /> History
            </button>
          </div>

          {tab === "edit" ? (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <p className="text-[11.5px] text-[var(--text-secondary)]">
                  Assign one or more syllabus topics/subtopics for compound questions. Saving locks them as{" "}
                  <span className="font-mono text-[10.5px]">manual</span>.
                </p>
                {currentMaps.some((m) => m.mapping_source === "auto") && (
                  <Badge tone="neutral">
                    <Sparkles className="h-3 w-3 mr-0.5 inline" /> auto
                  </Badge>
                )}
              </div>

              {rows.map((r, idx) => {
                const subOpts = subtopicsForTopic(r.topic_id);
                return (
                  <div
                    key={r.key}
                    className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-subtle)] p-3 space-y-2"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          setRows((prev) =>
                            prev.map((x) => ({ ...x, is_primary: x.key === r.key }))
                          )
                        }
                        className={`inline-flex items-center gap-1 text-[11px] font-medium cursor-pointer ${
                          r.is_primary ? "text-[var(--accent-primary)]" : "text-[var(--text-tertiary)]"
                        }`}
                      >
                        <Star className={`h-3 w-3 ${r.is_primary ? "fill-current" : ""}`} />
                        {r.is_primary ? "Primary topic" : "Make primary"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setRows((prev) => prev.filter((x) => x.key !== r.key))}
                        className="p-1 text-[var(--text-tertiary)] hover:text-[var(--status-error)] cursor-pointer"
                        aria-label={`Remove mapping ${idx + 1}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    <div className="grid gap-2">
                      <Select
                        aria-label="Unit"
                        value={r.unit_id}
                        onChange={(e) =>
                          setRows((prev) =>
                            prev.map((x) =>
                              x.key === r.key
                                ? { ...x, unit_id: e.target.value, topic_id: "", subtopic_id: "" }
                                : x
                            )
                          )
                        }
                        className="h-8 text-[12px]"
                      >
                        <option value="">Select unit…</option>
                        {subj?.units.map((u) => (
                          <option key={u.id} value={u.id}>
                            Unit {u.unit_number}: {u.title}
                          </option>
                        ))}
                      </Select>
                      <Select
                        aria-label="Topic"
                        value={r.topic_id}
                        onChange={(e) =>
                          setRows((prev) =>
                            prev.map((x) =>
                              x.key === r.key
                                ? { ...x, topic_id: e.target.value, subtopic_id: "" }
                                : x
                            )
                          )
                        }
                        className="h-8 text-[12px]"
                      >
                        <option value="">Select topic…</option>
                        {topTopicsForUnit(r.unit_id).map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.title}
                          </option>
                        ))}
                      </Select>
                      {subOpts.length > 0 && (
                        <Select
                          aria-label="Subtopic"
                          value={r.subtopic_id}
                          onChange={(e) =>
                            setRows((prev) =>
                              prev.map((x) =>
                                x.key === r.key ? { ...x, subtopic_id: e.target.value } : x
                              )
                            )
                          }
                          className="h-8 text-[12px]"
                        >
                          <option value="">Optional subtopic…</option>
                          {subOpts.map((st) => (
                            <option key={st.id} value={st.id}>
                              {st.title}
                            </option>
                          ))}
                        </Select>
                      )}
                    </div>
                  </div>
                );
              })}

              <Button
                variant="secondary"
                size="sm"
                onClick={() =>
                  setRows((prev) => [
                    ...prev,
                    {
                      key: `new-${Date.now()}-${prev.length}`,
                      unit_id: question.unit_id || "",
                      topic_id: "",
                      subtopic_id: "",
                      is_primary: prev.length === 0,
                    },
                  ])
                }
              >
                <Plus className="h-3.5 w-3.5" /> Add topic mapping
              </Button>

              <div>
                <Label>Correction note (optional)</Label>
                <Input
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="Why was this mapping added or corrected?"
                  className="h-8 text-[12px]"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border-subtle)]">
                <Button variant="ghost" size="sm" onClick={onClose}>
                  Cancel
                </Button>
                <Button variant="primary" size="sm" disabled={saveMut.isPending} onClick={() => saveMut.mutate()}>
                  <Lock className="h-3.5 w-3.5" /> Save &amp; Lock Mappings
                </Button>
              </div>
            </div>
          ) : (
            <div className="divide-y divide-[var(--border-subtle)] text-[12px]">
              {history.length === 0 ? (
                <p className="py-6 text-center text-[var(--text-tertiary)]">
                  No mapping changes recorded yet.
                </p>
              ) : (
                history.map((h) => (
                  <div key={h.id} className="py-2.5 space-y-0.5">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <Badge tone={h.source === "manual" ? "accent" : "neutral"}>{h.source}</Badge>
                        <span className="font-mono text-[10.5px] text-[var(--text-secondary)]">
                          {h.action.replace("_", " ")}
                        </span>
                      </div>
                      <span className="text-[10.5px] text-[var(--text-tertiary)]">
                        {formatRelativeDate(h.created_at)}
                      </span>
                    </div>
                    <p className="font-medium text-[var(--text-primary)]">
                      {h.topic_title || "Unmapped"}
                      {h.subtopic_title ? ` › ${h.subtopic_title}` : ""}
                    </p>
                    {h.note && <p className="text-[11px] text-[var(--text-tertiary)]">{h.note}</p>}
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
}
