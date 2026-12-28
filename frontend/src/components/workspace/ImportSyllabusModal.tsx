import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  FileText,
  FileUp,
  Loader2,
  Plus,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Input, Label, Select, Textarea } from "@/components/ui/FormControls";
import { Modal } from "@/components/ui/Overlay";
import { Badge } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type {
  Semester,
  Subject,
  SyllabusCommitResult,
  SyllabusDraftOut,
  SyllabusUnitDraft,
} from "@/types/api";
import { cn } from "@/utils/cn";

const ACCEPT_SYLLABUS = ".pdf,.docx,.pptx,.txt,.md,.png,.jpg,.jpeg,.webp";

interface ImportSyllabusModalProps {
  open: boolean;
  onClose: () => void;
  semesters: Semester[];
  subjects?: Subject[];
  defaultSubjectId?: string;
  defaultSubjectName?: string;
  defaultSemesterId?: string;
  onSuccess?: (result: SyllabusCommitResult) => void;
}

export function ImportSyllabusModal({
  open,
  onClose,
  semesters,
  subjects = [],
  defaultSubjectId,
  defaultSubjectName,
  defaultSemesterId,
  onSuccess,
}: ImportSyllabusModalProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [step, setStep] = useState<"source" | "preview">("source");
  const [dragging, setDragging] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [imagePreviewUrl, setImagePreviewUrl] = useState<string | null>(null);
  const [pastedText, setPastedText] = useState("");
  const [targetSubjectId, setTargetSubjectId] = useState<string>(defaultSubjectId || "");
  const [targetSemesterId, setTargetSemesterId] = useState<string>(defaultSemesterId || "");

  const [draft, setDraft] = useState<SyllabusDraftOut | null>(null);
  const [topicDraftText, setTopicDraftText] = useState<Record<number, string>>({});

  useEffect(() => {
    if (!open) return;
    setStep("source");
    setFile(null);
    setPastedText("");
    setDraft(null);
    setTopicDraftText({});
    setTargetSubjectId(defaultSubjectId || "");
    setTargetSemesterId(defaultSemesterId || "");
  }, [open, defaultSubjectId, defaultSemesterId]);

  useEffect(() => {
    if (!file || !file.type.startsWith("image/")) {
      setImagePreviewUrl(null);
      return;
    }
    const url = URL.createObjectURL(file);
    setImagePreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  useEffect(() => {
    if (!open || step !== "source") return;
    const onGlobalPaste = (e: ClipboardEvent) => {
      const items = Array.from(e.clipboardData?.items || []);
      const imgItem = items.find((it) => it.type.startsWith("image/"));
      if (!imgItem) return;
      const blob = imgItem.getAsFile();
      if (!blob) return;
      e.preventDefault();
      const rawExt = (blob.type.split("/")[1] || "png").toLowerCase().replace("jpeg", "jpg");
      const ext = ["png", "jpg", "webp"].includes(rawExt) ? rawExt : "png";
      const named = new File([blob], `pasted-syllabus-${Date.now()}.${ext}`, {
        type: blob.type || "image/png",
      });
      setFile(named);
      pushToast({
        title: "Syllabus image pasted",
        description: "Click Parse Syllabus to extract units and topics.",
        variant: "success",
      });
    };
    window.addEventListener("paste", onGlobalPaste);
    return () => window.removeEventListener("paste", onGlobalPaste);
  }, [open, step, pushToast]);

  const parseMut = useMutation({
    mutationFn: async () => {
      const fd = new FormData();
      if (file) fd.append("file", file);
      if (pastedText.trim()) fd.append("text", pastedText.trim());
      if (targetSubjectId) fd.append("subject_id", targetSubjectId);
      if (!targetSubjectId && targetSemesterId) fd.append("semester_id", targetSemesterId);
      return api.post<SyllabusDraftOut>("/subjects/import-syllabus/parse", fd);
    },
    onSuccess: (res) => {
      setDraft({
        ...res,
        subject_name:
          res.subject_name || defaultSubjectName || (file ? file.name.replace(/\.[^.]+$/, "") : "New Subject"),
        units:
          res.units && res.units.length > 0
            ? res.units
            : [{ unit_number: 1, title: "Unit 1", topics: [] }],
      });
      const textMap: Record<number, string> = {};
      (res.units || []).forEach((u, i) => {
        textMap[i] = (u.topics || []).join("\n");
      });
      if ((res.units || []).length === 0) textMap[0] = "";
      setTopicDraftText(textMap);
      setStep("preview");
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not parse syllabus", description: err.message, variant: "error" });
    },
  });

  const commitMut = useMutation({
    mutationFn: async () => {
      if (!draft) throw new Error("No syllabus draft ready.");
      const normalizedUnits: SyllabusUnitDraft[] = draft.units
        .map((u, idx) => ({
          unit_number: Number(u.unit_number) || idx + 1,
          title: u.title.trim() || `Unit ${idx + 1}`,
          description: u.description?.trim() || null,
          weightage: u.weightage != null && String(u.weightage) !== "" ? Number(u.weightage) : null,
          topics: (topicDraftText[idx] ?? u.topics.join("\n"))
            .split("\n")
            .map((line) => line.replace(/^\s*(?:[-*•]+|\d+[.)])\s*/, "").trim())
            .filter(Boolean),
        }))
        .filter((u) => u.title.length > 0);

      return api.post<SyllabusCommitResult>("/subjects/import-syllabus/commit", {
        subject_id: draft.subject_id || null,
        subject_name: draft.subject_name.trim() || defaultSubjectName || "Imported Subject",
        code: draft.code?.trim() || null,
        semester_id: draft.semester_id || null,
        credits: draft.credits != null && String(draft.credits) !== "" ? Number(draft.credits) : null,
        max_marks: draft.max_marks != null && String(draft.max_marks) !== "" ? Number(draft.max_marks) : null,
        internal_marks_max:
          draft.internal_marks_max != null && String(draft.internal_marks_max) !== ""
            ? Number(draft.internal_marks_max)
            : null,
        external_marks_max:
          draft.external_marks_max != null && String(draft.external_marks_max) !== ""
            ? Number(draft.external_marks_max)
            : null,
        exam_info: draft.exam_info?.trim() || null,
        description: draft.description?.trim() || null,
        document_id: draft.document_id || null,
        units: normalizedUnits,
      });
    },
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["subjects"] });
      queryClient.invalidateQueries({ queryKey: ["subject", res.subject_id] });
      queryClient.invalidateQueries({ queryKey: ["semesters"] });
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      pushToast({
        title: "Syllabus organized",
        description: `${res.subject_name}: ${res.units_added} unit(s) and ${res.topics_added} topic(s) saved.`,
        variant: "success",
      });
      onClose();
      if (onSuccess) {
        onSuccess(res);
      } else {
        navigate(`/workspace/${res.subject_id}?tab=syllabus`);
      }
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not save syllabus", description: err.message, variant: "error" });
    },
  });

  const handleFilePick = (picked: File | null | undefined) => {
    if (!picked) return;
    setFile(picked);
  };

  const addUnit = () => {
    if (!draft) return;
    const nextIdx = draft.units.length;
    const nextNum =
      draft.units.length > 0 ? Math.max(...draft.units.map((u) => Number(u.unit_number) || 0)) + 1 : 1;
    setDraft({
      ...draft,
      units: [...draft.units, { unit_number: nextNum, title: "", topics: [] }],
    });
    setTopicDraftText((prev) => ({ ...prev, [nextIdx]: "" }));
  };

  const removeUnit = (idx: number) => {
    if (!draft) return;
    const nextUnits = draft.units.filter((_, i) => i !== idx);
    const nextMap: Record<number, string> = {};
    let newI = 0;
    draft.units.forEach((_, i) => {
      if (i === idx) return;
      nextMap[newI] = topicDraftText[i] ?? "";
      newI += 1;
    });
    setDraft({ ...draft, units: nextUnits });
    setTopicDraftText(nextMap);
  };

  const totalTopicsPreview = Object.keys(topicDraftText).reduce((sum, key) => {
    const val = topicDraftText[Number(key)] || "";
    return sum + val.split("\n").filter((l) => l.trim().length > 0).length;
  }, 0);

  const canParse = !!file || pastedText.trim().length > 10;

  return (
    <Modal
      open={open}
      onClose={parseMut.isPending || commitMut.isPending ? () => undefined : onClose}
      spring
      maxWidth={step === "preview" ? "max-w-3xl" : "max-w-xl"}
      title={step === "source" ? "Import Syllabus" : "Review & Organize Syllabus"}
      description={
        step === "source"
          ? "Upload a syllabus file or paste text. ScoreOS will extract units and topics into an editable preview before saving."
          : "Verify subject details, edit unit titles or topics (one per line), then save directly into your Workspace."
      }
      footer={
        step === "source" ? (
          <>
            <Button variant="ghost" disabled={parseMut.isPending} onClick={onClose}>
              Cancel
            </Button>
            <Button
              variant="primary"
              disabled={!canParse || parseMut.isPending}
              onClick={() => parseMut.mutate()}
            >
              {parseMut.isPending ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" /> Parsing syllabus…
                </>
              ) : (
                <>
                  <FileUp className="h-3.5 w-3.5" /> Parse Syllabus
                </>
              )}
            </Button>
          </>
        ) : (
          <div className="flex w-full items-center justify-between gap-2">
            <Button variant="ghost" disabled={commitMut.isPending} onClick={() => setStep("source")}>
              <ArrowLeft className="h-3.5 w-3.5" /> Back
            </Button>
            <div className="flex items-center gap-2">
              <Button variant="ghost" disabled={commitMut.isPending} onClick={onClose}>
                Cancel
              </Button>
              <Button
                variant="primary"
                disabled={!draft?.subject_name.trim() || commitMut.isPending}
                onClick={() => commitMut.mutate()}
              >
                {commitMut.isPending ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" /> Saving…
                  </>
                ) : (
                  <>
                    <CheckCircle2 className="h-3.5 w-3.5" /> Save & Organize
                  </>
                )}
              </Button>
            </div>
          </div>
        )
      }
    >
      {step === "source" ? (
        <div className="space-y-4">
          {/* Drop zone */}
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              handleFilePick(e.dataTransfer.files?.[0]);
            }}
            onClick={() => fileInputRef.current?.click()}
            className={cn(
              "rounded-[var(--radius-md)] border-2 border-dashed px-5 py-6 text-center cursor-pointer transition-colors",
              dragging
                ? "border-[var(--accent-primary)] bg-[var(--accent-soft)]/50"
                : "border-[var(--border-default)] hover:border-[var(--accent-primary)]/60 hover:bg-[var(--surface-subtle)]/60"
            )}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept={ACCEPT_SYLLABUS}
              className="hidden"
              onChange={(e) => handleFilePick(e.target.files?.[0])}
            />
            {file ? (
              <div className="flex items-center justify-center gap-3">
                {imagePreviewUrl ? (
                  <img
                    src={imagePreviewUrl}
                    alt="Pasted syllabus preview"
                    className="h-16 w-16 rounded-[8px] border border-[var(--border-default)] object-cover shrink-0 bg-[var(--surface-panel)]"
                  />
                ) : (
                  <FileText className="h-5 w-5 text-[var(--accent-primary)] shrink-0" />
                )}
                <div className="min-w-0 text-left">
                  <p className="truncate text-[13px] font-semibold text-[var(--text-primary)]">{file.name}</p>
                  <p className="text-[11px] text-[var(--text-tertiary)]">
                    {(file.size / 1024).toFixed(file.size > 1024 * 1024 ? 0 : 1)} KB · Saved in Library under Syllabus
                    {imagePreviewUrl ? " · Read via Vision AI" : ""}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setFile(null);
                  }}
                  className="rounded-md p-1 text-[var(--text-tertiary)] hover:bg-[var(--surface-hover)] hover:text-[var(--text-primary)] cursor-pointer"
                  aria-label="Remove selected file"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            ) : (
              <div className="space-y-1.5">
                <Upload className="mx-auto h-6 w-6 text-[var(--accent-primary)]" />
                <p className="text-[13px] font-medium text-[var(--text-primary)]">
                  Click to browse, drag a file, or press <kbd className="keycap text-[10px]">Ctrl+V</kbd> to paste an image
                </p>
                <p className="text-[11px] text-[var(--text-tertiary)]">
                  PDF, DOCX, PPTX, TXT, MD, PNG, JPG, WEBP
                </p>
              </div>
            )}
          </div>

          <div className="flex items-center gap-3">
            <span className="h-px flex-1 bg-[var(--border-subtle)]" />
            <span className="font-mono text-[10px] uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
              or paste text
            </span>
            <span className="h-px flex-1 bg-[var(--border-subtle)]" />
          </div>

          <div>
            <Label htmlFor="syllabus-paste">Syllabus Text</Label>
            <Textarea
              id="syllabus-paste"
              rows={5}
              value={pastedText}
              onChange={(e) => setPastedText(e.target.value)}
              placeholder={"Unit 1: Sets and Relations\n- Equivalence relations, Partial orders\nUnit 2: Graph Theory\n- Trees, Spanning trees, Eulerian graphs"}
            />
          </div>

          <div className="grid sm:grid-cols-2 gap-3 pt-1">
            {!defaultSubjectId && (
              <div>
                <Label htmlFor="syllabus-target-subject">Target Subject</Label>
                <Select
                  id="syllabus-target-subject"
                  value={targetSubjectId}
                  onChange={(e) => setTargetSubjectId(e.target.value)}
                >
                  <option value="">Auto-create new subject</option>
                  {subjects.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.code ? `${s.code} · ${s.name}` : s.name}
                    </option>
                  ))}
                </Select>
              </div>
            )}
            {!targetSubjectId && (
              <div>
                <Label htmlFor="syllabus-target-semester">Semester</Label>
                <Select
                  id="syllabus-target-semester"
                  value={targetSemesterId}
                  onChange={(e) => setTargetSemesterId(e.target.value)}
                >
                  <option value="">No semester</option>
                  {semesters.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </Select>
              </div>
            )}
          </div>

          {parseMut.isPending && (
            <div className="rounded-[var(--radius-sm)] border border-[var(--accent-primary)]/25 bg-[var(--accent-soft)]/40 px-3.5 py-2.5 flex items-center gap-2.5 text-[12px] text-[var(--text-primary)]">
              <Loader2 className="h-4 w-4 text-[var(--accent-primary)] animate-spin shrink-0" />
              <span>
                Extracting syllabus text and organizing units & topics (uses your AI model if configured, or built-in offline parser)…
              </span>
            </div>
          )}
        </div>
      ) : (
        draft && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={draft.parser_used.startsWith("ai:") ? "accent" : "neutral"}>
                  {draft.parser_used.startsWith("ai:")
                    ? `Parsed with ${draft.parser_used.slice(3)}`
                    : "Parsed offline (local parser)"}
                </Badge>
                {draft.document_name && (
                  <Badge tone="teal">Linked file: {draft.document_name}</Badge>
                )}
                <Badge tone="neutral">
                  {draft.units.length} unit{draft.units.length === 1 ? "" : "s"} · {totalTopicsPreview} topic
                  {totalTopicsPreview === 1 ? "" : "s"}
                </Badge>
              </div>
            </div>

            {draft.warnings.length > 0 && (
              <div className="rounded-[var(--radius-sm)] border border-[var(--status-warning)]/35 bg-[var(--status-warning-soft)]/45 px-3.5 py-2.5 text-[11.5px] text-[var(--text-secondary)] space-y-1">
                {draft.warnings.map((w, i) => (
                  <p key={i} className="flex items-start gap-2">
                    <AlertTriangle className="h-3.5 w-3.5 text-[var(--status-warning)] shrink-0 mt-0.5" />
                    <span>{w}</span>
                  </p>
                ))}
              </div>
            )}

            {/* Subject metadata */}
            <div className="surface-subtle rounded-[var(--radius-md)] border border-[var(--border-subtle)] p-4 space-y-3">
              <div className="grid sm:grid-cols-3 gap-3">
                <div className="sm:col-span-2">
                  <Label>Subject Name *</Label>
                  <Input
                    value={draft.subject_name}
                    disabled={!!draft.subject_id}
                    onChange={(e) => setDraft({ ...draft, subject_name: e.target.value })}
                  />
                </div>
                <div>
                  <Label>Code</Label>
                  <Input
                    value={draft.code || ""}
                    onChange={(e) => setDraft({ ...draft, code: e.target.value })}
                    placeholder="e.g. CS301"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                {!draft.subject_id && (
                  <div className="col-span-2 sm:col-span-2">
                    <Label htmlFor="syllabus-preview-semester">Semester</Label>
                    <Select
                      id="syllabus-preview-semester"
                      value={draft.semester_id || ""}
                      onChange={(e) => setDraft({ ...draft, semester_id: e.target.value || null })}
                    >
                      <option value="">No semester</option>
                      {semesters.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.name}
                        </option>
                      ))}
                    </Select>
                  </div>
                )}
                <div>
                  <Label>Credits</Label>
                  <Input
                    type="number"
                    step="0.5"
                    value={draft.credits ?? ""}
                    onChange={(e) =>
                      setDraft({ ...draft, credits: e.target.value === "" ? null : Number(e.target.value) })
                    }
                  />
                </div>
                <div>
                  <Label>Max Marks</Label>
                  <Input
                    type="number"
                    value={draft.max_marks ?? ""}
                    onChange={(e) =>
                      setDraft({ ...draft, max_marks: e.target.value === "" ? null : Number(e.target.value) })
                    }
                  />
                </div>
              </div>
            </div>

            {/* Editable units & topics */}
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h4 className="text-[13px] font-semibold text-[var(--text-primary)]">
                  Units & Topics
                </h4>
                <Button variant="secondary" size="sm" onClick={addUnit}>
                  <Plus className="h-3.5 w-3.5" /> Add Unit
                </Button>
              </div>

              {draft.units.map((u, idx) => (
                <div
                  key={idx}
                  className="surface-panel rounded-[var(--radius-md)] border border-[var(--border-subtle)] p-4 space-y-2.5"
                >
                  <div className="grid grid-cols-12 gap-2 items-end">
                    <div className="col-span-2">
                      <Label>Unit #</Label>
                      <Input
                        type="number"
                        min="1"
                        value={u.unit_number}
                        onChange={(e) => {
                          const next = [...draft.units];
                          next[idx] = { ...next[idx], unit_number: Number(e.target.value) || 1 };
                          setDraft({ ...draft, units: next });
                        }}
                      />
                    </div>
                    <div className="col-span-7">
                      <Label>Unit Title</Label>
                      <Input
                        value={u.title}
                        onChange={(e) => {
                          const next = [...draft.units];
                          next[idx] = { ...next[idx], title: e.target.value };
                          setDraft({ ...draft, units: next });
                        }}
                        placeholder="e.g. Core Foundations & Key Concepts"
                      />
                    </div>
                    <div className="col-span-2">
                      <Label>Weight %</Label>
                      <Input
                        type="number"
                        min="0"
                        max="100"
                        value={u.weightage ?? ""}
                        onChange={(e) => {
                          const next = [...draft.units];
                          next[idx] = {
                            ...next[idx],
                            weightage: e.target.value === "" ? null : Number(e.target.value),
                          };
                          setDraft({ ...draft, units: next });
                        }}
                        placeholder="—"
                      />
                    </div>
                    <div className="col-span-1 flex justify-end pb-1">
                      <button
                        type="button"
                        onClick={() => removeUnit(idx)}
                        title="Remove unit"
                        className="rounded-md p-1.5 text-[var(--text-tertiary)] hover:text-[var(--status-error)] hover:bg-[var(--status-error-soft)] transition-colors cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                  <div>
                    <Label>Topics (one per line)</Label>
                    <Textarea
                      rows={Math.max(2, Math.min(8, (topicDraftText[idx] || "").split("\n").length + 1))}
                      value={topicDraftText[idx] ?? ""}
                      onChange={(e) =>
                        setTopicDraftText((prev) => ({ ...prev, [idx]: e.target.value }))
                      }
                      placeholder="Enter one topic per line…"
                    />
                  </div>
                </div>
              ))}
            </div>
          </div>
        )
      )}
    </Modal>
  );
}
