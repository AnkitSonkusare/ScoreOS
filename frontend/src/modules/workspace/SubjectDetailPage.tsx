import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Circle,
  Clock,
  Edit3,
  FileUp,
  MessageSquareText,
  Plus,
  Trash2,
  Upload,
} from "lucide-react";
import { FileTypeIcon, ProcessingStatusBadge, TopicStatusBadge } from "@/components/common/StatusIndicators";
import { ImportSyllabusModal } from "@/components/workspace/ImportSyllabusModal";
import { PyqIntelligenceView } from "@/modules/pyq/PyqIntelligenceView";
import { Button } from "@/components/ui/Button";
import { Input, Label, Select, Textarea } from "@/components/ui/FormControls";
import { ConfirmDialog, Modal } from "@/components/ui/Overlay";
import { Badge, ProgressBar, Skeleton } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type {
  Conversation,
  DocumentItem,
  DocumentListResponse,
  Semester,
  SubjectColorToken,
  SubjectDetail,
  SyllabusTopic,
  SyllabusUnit,
  TopicStatus,
} from "@/types/api";
import { formatBytes, formatRelativeDate, formatShortDate, SUBJECT_COLOR_VARS } from "@/utils/format";

type TabId = "overview" | "syllabus" | "resources" | "topics" | "pyqs" | "chats" | "activity";

const STATUS_CYCLE: TopicStatus[] = ["not_started", "in_progress", "completed", "needs_revision"];

export function SubjectDetailPage() {
  const { subjectId = "" } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);

  const initialTab = (searchParams.get("tab") as TabId) || "overview";
  const [tab, setTab] = useState<TabId>(initialTab);
  const [editOpen, setEditOpen] = useState(false);
  const [importSyllabusOpen, setImportSyllabusOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [unitModalOpen, setUnitModalOpen] = useState(false);
  const [editingUnit, setEditingUnit] = useState<SyllabusUnit | null>(null);
  const [newTopicByUnit, setNewTopicByUnit] = useState<Record<string, string>>({});

  const [unitForm, setUnitForm] = useState({ unit_number: "1", title: "", description: "", weightage: "" });
  const [editForm, setEditForm] = useState({
    name: "",
    code: "",
    semester_id: "",
    description: "",
    credits: "",
    max_marks: "",
    internal_marks_max: "",
    external_marks_max: "",
    exam_date: "",
    exam_info: "",
    color_token: "cobalt" as SubjectColorToken,
  });

  useEffect(() => {
    const t = searchParams.get("tab") as TabId | null;
    if (t && ["overview", "syllabus", "resources", "topics", "pyqs", "chats", "activity"].includes(t)) setTab(t);
  }, [searchParams]);

  const touchedRef = useRef<string | null>(null);
  useEffect(() => {
    if (!subjectId || touchedRef.current === subjectId) return;
    touchedRef.current = subjectId;
    api.post(`/subjects/${subjectId}/touch`).catch(() => undefined);
  }, [subjectId]);

  const { data: subject, isLoading } = useQuery({
    queryKey: ["subject", subjectId],
    queryFn: () => api.get<SubjectDetail>(`/subjects/${subjectId}`),
    enabled: !!subjectId,
  });

  const { data: semesters = [] } = useQuery({
    queryKey: ["semesters"],
    queryFn: () => api.get<Semester[]>("/semesters"),
  });

  const { data: docsData } = useQuery({
    queryKey: ["documents", { subject_id: subjectId }],
    queryFn: () => api.get<DocumentListResponse>(`/documents?subject_id=${subjectId}&limit=100`),
    enabled: !!subjectId,
  });

  const { data: subjectChats = [] } = useQuery({
    queryKey: ["conversations", { subject_id: subjectId }],
    queryFn: () => api.get<Conversation[]>(`/chat/conversations?subject_id=${subjectId}`),
    enabled: !!subjectId,
  });

  const docs: DocumentItem[] = docsData?.items ?? [];

  const switchTab = (next: TabId) => {
    setTab(next);
    setSearchParams({ tab: next }, { replace: true });
  };

  const openEdit = () => {
    if (!subject) return;
    setEditForm({
      name: subject.name,
      code: subject.code || "",
      semester_id: subject.semester_id || "",
      description: subject.description || "",
      credits: subject.credits != null ? String(subject.credits) : "",
      max_marks: subject.max_marks != null ? String(subject.max_marks) : "",
      internal_marks_max: subject.internal_marks_max != null ? String(subject.internal_marks_max) : "",
      external_marks_max: subject.external_marks_max != null ? String(subject.external_marks_max) : "",
      exam_date: subject.exam_date || "",
      exam_info: subject.exam_info || "",
      color_token: (subject.color_token as SubjectColorToken) || "cobalt",
    });
    setEditOpen(true);
  };

  const updateSubjectMut = useMutation({
    mutationFn: () =>
      api.patch(`/subjects/${subjectId}`, {
        name: editForm.name.trim(),
        code: editForm.code.trim() || null,
        semester_id: editForm.semester_id || null,
        description: editForm.description.trim() || null,
        credits: editForm.credits ? Number(editForm.credits) : null,
        max_marks: editForm.max_marks ? Number(editForm.max_marks) : null,
        internal_marks_max: editForm.internal_marks_max ? Number(editForm.internal_marks_max) : null,
        external_marks_max: editForm.external_marks_max ? Number(editForm.external_marks_max) : null,
        exam_date: editForm.exam_date || null,
        exam_info: editForm.exam_info.trim() || null,
        color_token: editForm.color_token,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["subject", subjectId] });
      queryClient.invalidateQueries({ queryKey: ["subjects"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      setEditOpen(false);
      pushToast({ title: "Subject updated", variant: "success" });
    },
  });

  const deleteSubjectMut = useMutation({
    mutationFn: () => api.delete(`/subjects/${subjectId}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["subjects"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      pushToast({ title: "Subject deleted", variant: "success" });
      navigate("/workspace");
    },
  });

  const saveUnitMut = useMutation({
    mutationFn: () => {
      const body = {
        unit_number: Number(unitForm.unit_number) || 1,
        title: unitForm.title.trim(),
        description: unitForm.description.trim() || null,
        weightage: unitForm.weightage ? Number(unitForm.weightage) : null,
      };
      return editingUnit
        ? api.patch(`/units/${editingUnit.id}`, body)
        : api.post(`/subjects/${subjectId}/units`, body);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["subject", subjectId] });
      queryClient.invalidateQueries({ queryKey: ["subjects"] });
      setUnitModalOpen(false);
      setEditingUnit(null);
      pushToast({ title: editingUnit ? "Unit updated" : "Unit added", variant: "success" });
    },
  });

  const deleteUnitMut = useMutation({
    mutationFn: (unitId: string) => api.delete(`/units/${unitId}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["subject", subjectId] });
      queryClient.invalidateQueries({ queryKey: ["subjects"] });
    },
  });

  const addTopicMut = useMutation({
    mutationFn: ({ unitId, title }: { unitId: string; title: string }) =>
      api.post(`/units/${unitId}/topics`, { title }),
    onSuccess: (_data, vars) => {
      setNewTopicByUnit((prev) => ({ ...prev, [vars.unitId]: "" }));
      queryClient.invalidateQueries({ queryKey: ["subject", subjectId] });
      queryClient.invalidateQueries({ queryKey: ["subjects"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });

  const updateTopicMut = useMutation({
    mutationFn: ({ topicId, status }: { topicId: string; status: TopicStatus }) =>
      api.patch(`/topics/${topicId}`, { status }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["subject", subjectId] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });

  const deleteTopicMut = useMutation({
    mutationFn: (topicId: string) => api.delete(`/topics/${topicId}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["subject", subjectId] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });

  if (isLoading || !subject) {
    return (
      <div className="mx-auto max-w-[1280px] px-6 sm:px-8 py-7 space-y-5">
        <Skeleton className="h-8 w-44" />
        <Skeleton className="h-28 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const allTopics: (SyllabusTopic & { unit_number: number; unit_title: string })[] =
    subject.units.flatMap((u) =>
      u.topics.map((t) => ({ ...t, unit_number: u.unit_number, unit_title: u.title }))
    );
  const progressPct =
    subject.topic_count > 0
      ? Math.round((subject.completed_topic_count / subject.topic_count) * 100)
      : 0;
  const spineColor = SUBJECT_COLOR_VARS[subject.color_token] || "var(--accent-primary)";

  // Navigate cleanly to AI Chat draft scoped to this subject/topic (creates DB row only when first message is sent)
  const startSubjectChat = (topicId?: string) => {
    const params = new URLSearchParams({ subject: subject.id });
    if (topicId) params.set("topic", topicId);
    navigate(`/chat?${params.toString()}`);
  };

  const tabs: { id: TabId; label: string; count?: number }[] = [
    { id: "overview", label: "Overview" },
    { id: "syllabus", label: "Syllabus", count: subject.unit_count },
    { id: "resources", label: "Resources", count: docs.length },
    { id: "topics", label: "Topics", count: allTopics.length },
    { id: "pyqs", label: "PYQs" },
    { id: "chats", label: "Study Chats", count: subjectChats.length },
    { id: "activity", label: "Activity" },
  ];

  const statusIcon = (status: TopicStatus) => {
    if (status === "completed") return <CheckCircle2 className="h-4 w-4 text-[var(--status-success)]" />;
    if (status === "in_progress") return <Clock className="h-4 w-4 text-[var(--accent-primary)]" />;
    if (status === "needs_revision") return <AlertCircle className="h-4 w-4 text-[var(--status-warning)]" />;
    return <Circle className="h-4 w-4 text-[var(--text-tertiary)]" />;
  };

  return (
    <div className="mx-auto max-w-[1280px] px-6 sm:px-8 py-6 space-y-6">
      {/* Harmonious Single-Row Header */}
      <div className="space-y-4">
        <Link
          to="/workspace"
          className="inline-flex items-center gap-1.5 text-[12px] font-medium text-[var(--text-tertiary)] hover:text-[var(--text-primary)] transition-colors"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> My Workspace
        </Link>

        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="flex items-start gap-3.5 min-w-0">
            <span
              className="mt-1 h-10 w-1.5 rounded-full shrink-0"
              style={{ backgroundColor: spineColor }}
            />
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                {subject.code && (
                  <span className="font-mono text-[11px] font-medium uppercase tracking-[0.05em] text-[var(--text-tertiary)]">
                    {subject.code}
                  </span>
                )}
                {subject.semester_name && <Badge tone="neutral">{subject.semester_name}</Badge>}
                {subject.exam_date && (
                  <Badge tone="teal">Exam {formatShortDate(subject.exam_date)}</Badge>
                )}
              </div>
              <h2 className="mt-0.5 font-[var(--font-display)] text-[26px] font-semibold tracking-[-0.03em] text-[var(--text-primary)] leading-tight truncate">
                {subject.name}
              </h2>
            </div>
          </div>

          <div className="flex flex-nowrap items-center gap-2 shrink-0 overflow-x-auto">
            <Button variant="secondary" size="sm" onClick={openEdit}>
              <Edit3 className="h-3.5 w-3.5" /> Edit
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => navigate(`/library?upload=1&subject=${subject.id}`)}
            >
              <Upload className="h-3.5 w-3.5" /> Upload
            </Button>
            <Button variant="primary" size="sm" onClick={() => startSubjectChat()}>
              <MessageSquareText className="h-3.5 w-3.5" /> Study with AI
            </Button>
          </div>
        </div>

        {/* Segmented Tactile Tab Rail */}
        <div className="inline-flex items-center gap-0.5 rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--surface-inset)] p-0.5 overflow-x-auto max-w-full">
          {tabs.map((t) => {
            const active = tab === t.id;
            return (
              <button
                key={t.id}
                onClick={() => switchTab(t.id)}
                className={`relative px-3.5 py-1.5 rounded-[7px] text-[12.5px] font-medium transition-colors cursor-pointer whitespace-nowrap flex items-center gap-1.5 ${
                  active ? "text-[var(--text-primary)]" : "text-[var(--text-tertiary)] hover:text-[var(--text-primary)]"
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="subject-detail-tab"
                    transition={{ type: "spring", stiffness: 420, damping: 34 }}
                    className="absolute inset-0 rounded-[7px] bg-[var(--surface-elevated)] border border-[var(--border-subtle)] shadow-[var(--shadow-xs)]"
                  />
                )}
                <span className="relative z-10">{t.label}</span>
                {t.count !== undefined && (
                  <span className="relative z-10 font-mono text-[10px] text-[var(--text-tertiary)]">
                    {t.count}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* Tab Content */}
      {tab === "overview" && (
        <div className="grid lg:grid-cols-12 gap-5">
          <div className="lg:col-span-8 space-y-5">
            {subject.description && (
              <p className="text-[13.5px] leading-relaxed text-[var(--text-secondary)]">
                {subject.description}
              </p>
            )}
            <div className="grid sm:grid-cols-3 gap-3.5">
              <div className="surface-panel rounded-[var(--radius-md)] p-4">
                <p className="font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--text-tertiary)]">Coverage</p>
                <p className="mt-1.5 font-[var(--font-display)] text-[26px] font-semibold leading-none tabular-nums">
                  {progressPct}%
                </p>
                <ProgressBar value={progressPct} tone="teal" className="mt-3" />
                <p className="mt-1.5 text-[11px] text-[var(--text-tertiary)]">
                  {subject.completed_topic_count}/{subject.topic_count} topics done
                </p>
              </div>
              <div className="surface-panel rounded-[var(--radius-md)] p-4">
                <p className="font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--text-tertiary)]">Resources</p>
                <p className="mt-1.5 font-[var(--font-display)] text-[26px] font-semibold leading-none tabular-nums">
                  {subject.document_count}
                </p>
                <p className="mt-3 text-[11px] text-[var(--text-tertiary)]">
                  {subject.indexed_document_count} indexed locally
                </p>
              </div>
              <div className="surface-panel rounded-[var(--radius-md)] p-4">
                <p className="font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--text-tertiary)]">Credits</p>
                <p className="mt-1.5 font-[var(--font-display)] text-[26px] font-semibold leading-none tabular-nums">
                  {subject.credits ?? "—"}
                </p>
                <p className="mt-3 text-[11px] text-[var(--text-tertiary)]">
                  {subject.unit_count} syllabus unit{subject.unit_count === 1 ? "" : "s"}
                </p>
              </div>
            </div>

            <div className="surface-panel rounded-[var(--radius-md)] overflow-hidden">
              <div className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/45">
                <h3 className="text-[13px] font-semibold">Syllabus Outline</h3>
                <Button variant="ghost" size="sm" onClick={() => switchTab("syllabus")}>
                  Manage
                </Button>
              </div>
              {subject.units.length === 0 ? (
                <p className="px-5 py-8 text-center text-[12.5px] text-[var(--text-tertiary)]">
                  No syllabus units added yet.
                </p>
              ) : (
                <div className="divide-y divide-[var(--border-subtle)]">
                  {subject.units.map((u) => (
                    <div key={u.id} className="px-5 py-3 flex items-center justify-between gap-4 hover:bg-[var(--surface-subtle)]/40 transition-colors">
                      <div className="min-w-0">
                        <p className="text-[13px] font-medium text-[var(--text-primary)]">
                          <span className="font-mono text-[11px] text-[var(--text-tertiary)] mr-2">
                            U{u.unit_number}
                          </span>
                          {u.title}
                        </p>
                        <p className="text-[11px] text-[var(--text-tertiary)] pl-6">
                          {u.topics.length} topic{u.topics.length === 1 ? "" : "s"}
                          {u.weightage != null ? ` · ${u.weightage}% weightage` : ""}
                        </p>
                      </div>
                      <Button variant="ghost" size="sm" onClick={() => switchTab("syllabus")}>
                        Open
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="lg:col-span-4 space-y-4">
            <div className="surface-panel rounded-[var(--radius-md)] p-5 space-y-3">
              <span className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
                Examination Spec
              </span>
              <dl className="space-y-2.5 text-[12px] pt-1">
                <div className="flex justify-between gap-2">
                  <dt className="text-[var(--text-tertiary)]">Max Marks</dt>
                  <dd className="font-mono font-medium text-[var(--text-primary)]">{subject.max_marks ?? "—"}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-[var(--text-tertiary)]">Internal / External</dt>
                  <dd className="font-mono font-medium text-[var(--text-primary)]">
                    {subject.internal_marks_max ?? "—"} / {subject.external_marks_max ?? "—"}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-[var(--text-tertiary)]">Exam Date</dt>
                  <dd className="font-medium text-[var(--text-primary)]">{formatShortDate(subject.exam_date)}</dd>
                </div>
                {subject.exam_info && (
                  <div className="pt-2.5 border-t border-[var(--border-subtle)] text-[var(--text-secondary)]">
                    {subject.exam_info}
                  </div>
                )}
              </dl>
            </div>

            <div className="surface-panel rounded-[var(--radius-md)] overflow-hidden">
              <div className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/45">
                <h3 className="text-[13px] font-semibold">Recent Study Chats</h3>
                <Button variant="ghost" size="sm" onClick={() => switchTab("chats")}>
                  All ({subjectChats.length})
                </Button>
              </div>
              {subjectChats.length === 0 ? (
                <div className="px-5 py-6 text-center space-y-2.5">
                  <p className="text-[12px] text-[var(--text-tertiary)]">
                    No AI study chats linked to {subject.name} yet.
                  </p>
                  <Button variant="secondary" size="sm" onClick={() => startSubjectChat()}>
                    <MessageSquareText className="h-3.5 w-3.5" /> Start First Chat
                  </Button>
                </div>
              ) : (
                <div className="divide-y divide-[var(--border-subtle)]">
                  {subjectChats.slice(0, 4).map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => navigate(`/chat/${c.id}`)}
                      className="w-full px-5 py-3 flex items-center justify-between gap-3 text-left hover:bg-[var(--surface-subtle)]/50 transition-colors cursor-pointer"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-[12.5px] font-medium text-[var(--text-primary)]">
                          {c.title}
                        </p>
                        <p className="text-[10.5px] text-[var(--text-tertiary)]">
                          {c.message_count} message{c.message_count === 1 ? "" : "s"}
                          {c.unit_title ? ` · ${c.unit_title}` : ""}
                          {c.topic_title ? ` · ${c.topic_title}` : ""}
                        </p>
                      </div>
                      <span className="font-mono text-[10.5px] text-[var(--text-tertiary)] shrink-0">
                        {formatRelativeDate(c.updated_at)}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="surface-panel rounded-[var(--radius-md)] px-4 py-3 flex items-center justify-between">
              <span className="text-[12px] text-[var(--text-secondary)]">Delete subject</span>
              <Button
                variant="ghost"
                size="sm"
                className="text-[var(--status-error)] hover:bg-[var(--status-error-soft)]"
                onClick={() => setDeleteOpen(true)}
              >
                <Trash2 className="h-3.5 w-3.5" /> Delete
              </Button>
            </div>
          </div>
        </div>
      )}

      {tab === "syllabus" && (
        <div className="space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h3 className="text-[14.5px] font-semibold">Syllabus Units & Topics</h3>
              <p className="text-[12px] text-[var(--text-secondary)]">
                Import a syllabus file or add units and topics manually. Click any topic status icon to cycle progress.
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setImportSyllabusOpen(true)}
              >
                <FileUp className="h-3.5 w-3.5" /> Import Syllabus
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={() => {
                  setEditingUnit(null);
                  setUnitForm({
                    unit_number: String(subject.units.length + 1),
                    title: "",
                    description: "",
                    weightage: "",
                  });
                  setUnitModalOpen(true);
                }}
              >
                <Plus className="h-3.5 w-3.5" /> Add Unit
              </Button>
            </div>
          </div>

          {subject.units.length === 0 ? (
            <div className="surface-panel rounded-[var(--radius-md)] p-10 text-center space-y-3">
              <p className="text-[13px] text-[var(--text-secondary)]">No syllabus units yet.</p>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setEditingUnit(null);
                  setUnitForm({ unit_number: "1", title: "", description: "", weightage: "" });
                  setUnitModalOpen(true);
                }}
              >
                <Plus className="h-3.5 w-3.5" /> Add Unit 1
              </Button>
            </div>
          ) : (
            <div className="space-y-4">
              {subject.units.map((unit) => (
                <div key={unit.id} className="surface-panel rounded-[var(--radius-md)] overflow-hidden">
                  <div className="flex items-center justify-between gap-4 border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/55 px-5 py-3">
                    <div className="flex items-center gap-3 min-w-0">
                      <span className="inline-flex h-6 items-center rounded-[6px] border border-[var(--border-default)] bg-[var(--surface-elevated)] px-2 font-mono text-[10.5px] font-semibold text-[var(--text-primary)] shrink-0 shadow-[var(--shadow-xs)]">
                        U{unit.unit_number}
                      </span>
                      <div className="min-w-0">
                        <h4 className="truncate text-[13.5px] font-semibold text-[var(--text-primary)]">
                          {unit.title}
                        </h4>
                        {unit.description && (
                          <p className="truncate text-[11.5px] text-[var(--text-secondary)]">{unit.description}</p>
                        )}
                      </div>
                      {unit.weightage != null && <Badge tone="neutral">{unit.weightage}%</Badge>}
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        onClick={() => {
                          setEditingUnit(unit);
                          setUnitForm({
                            unit_number: String(unit.unit_number),
                            title: unit.title,
                            description: unit.description || "",
                            weightage: unit.weightage != null ? String(unit.weightage) : "",
                          });
                          setUnitModalOpen(true);
                        }}
                        className="rounded-md p-1.5 text-[var(--text-tertiary)] hover:bg-[var(--surface-hover)] hover:text-[var(--text-primary)] cursor-pointer"
                        title="Edit unit"
                      >
                        <Edit3 className="h-3.5 w-3.5" />
                      </button>
                      <button
                        onClick={() => deleteUnitMut.mutate(unit.id)}
                        className="rounded-md p-1.5 text-[var(--text-tertiary)] hover:bg-[var(--status-error-soft)] hover:text-[var(--status-error)] cursor-pointer"
                        title="Delete unit"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  <div className="divide-y divide-[var(--border-subtle)]">
                    {unit.topics.map((topic) => (
                      <div
                        key={topic.id}
                        className="flex items-center justify-between gap-3 px-5 py-2.5 hover:bg-[var(--surface-subtle)]/40 transition-colors"
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          <button
                            onClick={() => {
                              const nextIdx = (STATUS_CYCLE.indexOf(topic.status) + 1) % STATUS_CYCLE.length;
                              updateTopicMut.mutate({ topicId: topic.id, status: STATUS_CYCLE[nextIdx] });
                            }}
                            title="Cycle topic status"
                            className="cursor-pointer shrink-0 hover:scale-110 transition-transform"
                          >
                            {statusIcon(topic.status)}
                          </button>
                          <span className="truncate text-[13px] text-[var(--text-primary)]">
                            {topic.title}
                          </span>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <TopicStatusBadge status={topic.status} />
                          <button
                            onClick={() => startSubjectChat(topic.id)}
                            title="Study this topic in AI Chat"
                            className="rounded-md p-1 text-[var(--text-tertiary)] hover:text-[var(--accent-primary)] hover:bg-[var(--accent-primary-soft)] cursor-pointer"
                          >
                            <MessageSquareText className="h-3.5 w-3.5" />
                          </button>
                          <button
                            onClick={() => deleteTopicMut.mutate(topic.id)}
                            title="Delete topic"
                            className="rounded-md p-1 text-[var(--text-tertiary)] hover:text-[var(--status-error)] cursor-pointer"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}

                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        const val = (newTopicByUnit[unit.id] || "").trim();
                        if (val) addTopicMut.mutate({ unitId: unit.id, title: val });
                      }}
                      className="flex items-center gap-2 px-5 py-2.5 bg-[var(--surface-subtle)]/25"
                    >
                      <Input
                        value={newTopicByUnit[unit.id] || ""}
                        onChange={(e) =>
                          setNewTopicByUnit((prev) => ({ ...prev, [unit.id]: e.target.value }))
                        }
                        placeholder="Add topic and press Enter…"
                        className="h-8 text-[12px]"
                      />
                      <Button
                        type="submit"
                        variant="secondary"
                        size="sm"
                        disabled={!(newTopicByUnit[unit.id] || "").trim()}
                      >
                        <Plus className="h-3.5 w-3.5" /> Add
                      </Button>
                    </form>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === "resources" && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <p className="text-[12.5px] text-[var(--text-secondary)]">
              Documents linked to {subject.name}.
            </p>
            <Button
              variant="primary"
              size="sm"
              onClick={() => navigate(`/library?upload=1&subject=${subject.id}`)}
            >
              <Upload className="h-3.5 w-3.5" /> Upload to Subject
            </Button>
          </div>
          <div className="surface-panel rounded-[var(--radius-md)] overflow-hidden">
            {docs.length === 0 ? (
              <p className="p-8 text-center text-[12.5px] text-[var(--text-tertiary)]">
                No documents linked to this subject yet.
              </p>
            ) : (
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/55 font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--text-tertiary)]">
                    <th className="py-2.5 pl-4 pr-3 font-medium">File</th>
                    <th className="py-2.5 px-3 font-medium">Size</th>
                    <th className="py-2.5 px-3 font-medium">Status</th>
                    <th className="py-2.5 pl-3 pr-4 text-right font-medium">Uploaded</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] text-[12.5px]">
                  {docs.map((doc) => (
                    <tr
                      key={doc.id}
                      onClick={() => navigate(`/library?doc=${doc.id}`)}
                      className="hover:bg-[var(--surface-subtle)]/50 cursor-pointer"
                    >
                      <td className="py-2.5 pl-4 pr-3">
                        <div className="flex items-center gap-2.5">
                          <FileTypeIcon ext={doc.file_ext} className="h-7 w-7" />
                          <span className="font-medium text-[var(--text-primary)]">{doc.original_filename}</span>
                        </div>
                      </td>
                      <td className="py-2.5 px-3 font-mono text-[11px] text-[var(--text-secondary)]">{formatBytes(doc.file_size)}</td>
                      <td className="py-2.5 px-3"><ProcessingStatusBadge status={doc.status} /></td>
                      <td className="py-2.5 pl-3 pr-4 text-right font-mono text-[11px] text-[var(--text-tertiary)]">
                        {formatRelativeDate(doc.uploaded_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {tab === "topics" && (
        <div className="surface-panel rounded-[var(--radius-md)] overflow-hidden">
          {allTopics.length === 0 ? (
            <p className="p-8 text-center text-[12.5px] text-[var(--text-tertiary)]">
              Add units and topics in the Syllabus tab to track progress here.
            </p>
          ) : (
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/55 font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--text-tertiary)]">
                  <th className="py-2.5 pl-4 pr-3 font-medium">Topic</th>
                  <th className="py-2.5 px-3 font-medium">Unit</th>
                  <th className="py-2.5 px-3 font-medium">Status</th>
                  <th className="py-2.5 pl-3 pr-4 text-right font-medium">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)] text-[12.5px]">
                {allTopics.map((t) => (
                  <tr key={t.id} className="hover:bg-[var(--surface-subtle)]/40">
                    <td className="py-2.5 pl-4 pr-3 font-medium text-[var(--text-primary)]">{t.title}</td>
                    <td className="py-2.5 px-3 font-mono text-[11px] text-[var(--text-secondary)]">U{t.unit_number}</td>
                    <td className="py-2.5 px-3">
                      <Select
                        value={t.status}
                        onChange={(e) =>
                          updateTopicMut.mutate({ topicId: t.id, status: e.target.value as TopicStatus })
                        }
                        className="h-8 w-40 text-[12px]"
                      >
                        <option value="not_started">Not Started</option>
                        <option value="in_progress">In Progress</option>
                        <option value="completed">Completed</option>
                        <option value="needs_revision">Needs Revision</option>
                      </Select>
                    </td>
                    <td className="py-2.5 pl-3 pr-4 text-right">
                      <Button variant="ghost" size="sm" onClick={() => startSubjectChat(t.id)}>
                        Ask AI
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {tab === "chats" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-[14.5px] font-semibold">Study Chats for {subject.name}</h3>
              <p className="text-[12px] text-[var(--text-secondary)]">
                Connected directly to AI Chat — continue any past session or start a new one scoped to this subject.
              </p>
            </div>
            <Button variant="primary" size="sm" onClick={() => startSubjectChat()}>
              <MessageSquareText className="h-3.5 w-3.5" /> New Subject Chat
            </Button>
          </div>
          <div className="surface-panel rounded-[var(--radius-md)] overflow-hidden">
            {subjectChats.length === 0 ? (
              <div className="p-10 text-center space-y-3">
                <p className="text-[13px] text-[var(--text-secondary)]">
                  No chats for {subject.name} yet.
                </p>
                <Button variant="secondary" size="sm" onClick={() => startSubjectChat()}>
                  <MessageSquareText className="h-3.5 w-3.5" /> Start Studying
                </Button>
              </div>
            ) : (
              <div className="divide-y divide-[var(--border-subtle)]">
                {subjectChats.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => navigate(`/chat/${c.id}`)}
                    className="w-full px-5 py-3.5 flex items-center justify-between gap-4 text-left hover:bg-[var(--surface-subtle)]/50 transition-colors cursor-pointer"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <p className="truncate text-[13px] font-medium text-[var(--text-primary)]">
                          {c.title}
                        </p>
                        {c.is_pinned && <Badge tone="accent">Pinned</Badge>}
                      </div>
                      <p className="mt-0.5 text-[11px] text-[var(--text-tertiary)]">
                        {c.message_count} message{c.message_count === 1 ? "" : "s"}
                        {c.unit_title ? ` · ${c.unit_title}` : ""}
                        {c.topic_title ? ` · ${c.topic_title}` : ""}
                      </p>
                    </div>
                    <span className="font-mono text-[11px] text-[var(--text-tertiary)] shrink-0">
                      {formatRelativeDate(c.updated_at)}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {tab === "pyqs" && <PyqIntelligenceView subjectId={subject.id} />}

      {tab === "activity" && (
        <div className="surface-panel rounded-[var(--radius-md)] p-5 space-y-2.5 text-[12.5px] text-[var(--text-secondary)]">
          <h3 className="text-[13.5px] font-semibold text-[var(--text-primary)]">Subject Activity</h3>
          <p>Created: {formatShortDate(subject.created_at)}</p>
          <p>Last accessed: {formatRelativeDate(subject.last_accessed_at)}</p>
          <p>Documents uploaded: {docs.length}</p>
          <p>Syllabus units: {subject.unit_count} · Topics: {subject.topic_count}</p>
        </div>
      )}

      {/* Edit Subject Modal */}
      <Modal
        open={editOpen}
        onClose={() => setEditOpen(false)}
        title="Edit Subject"
        footer={
          <>
            <Button variant="ghost" onClick={() => setEditOpen(false)}>Cancel</Button>
            <Button variant="primary" disabled={!editForm.name.trim() || updateSubjectMut.isPending} onClick={() => updateSubjectMut.mutate()}>
              Save Changes
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <div className="grid sm:grid-cols-3 gap-3">
            <div className="sm:col-span-2">
              <Label>Subject Name</Label>
              <Input value={editForm.name} onChange={(e) => setEditForm({ ...editForm, name: e.target.value })} />
            </div>
            <div>
              <Label>Code</Label>
              <Input value={editForm.code} onChange={(e) => setEditForm({ ...editForm, code: e.target.value })} />
            </div>
          </div>
          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <Label>Semester</Label>
              <Select value={editForm.semester_id} onChange={(e) => setEditForm({ ...editForm, semester_id: e.target.value })}>
                <option value="">Unassigned</option>
                {semesters.map((s) => (
                  <option key={s.id} value={s.id}>{s.name}</option>
                ))}
              </Select>
            </div>
            <div>
              <Label>Exam Date</Label>
              <Input type="date" value={editForm.exam_date} onChange={(e) => setEditForm({ ...editForm, exam_date: e.target.value })} />
            </div>
          </div>
          <div className="grid grid-cols-4 gap-3">
            <div>
              <Label>Credits</Label>
              <Input type="number" step="0.5" value={editForm.credits} onChange={(e) => setEditForm({ ...editForm, credits: e.target.value })} />
            </div>
            <div>
              <Label>Max Marks</Label>
              <Input type="number" value={editForm.max_marks} onChange={(e) => setEditForm({ ...editForm, max_marks: e.target.value })} />
            </div>
            <div>
              <Label>Internal</Label>
              <Input type="number" value={editForm.internal_marks_max} onChange={(e) => setEditForm({ ...editForm, internal_marks_max: e.target.value })} />
            </div>
            <div>
              <Label>External</Label>
              <Input type="number" value={editForm.external_marks_max} onChange={(e) => setEditForm({ ...editForm, external_marks_max: e.target.value })} />
            </div>
          </div>
          <div>
            <Label>Description</Label>
            <Textarea rows={2} value={editForm.description} onChange={(e) => setEditForm({ ...editForm, description: e.target.value })} />
          </div>
          <div>
            <Label>Examination Info</Label>
            <Input value={editForm.exam_info} onChange={(e) => setEditForm({ ...editForm, exam_info: e.target.value })} />
          </div>
        </div>
      </Modal>

      {/* Unit Modal */}
      <Modal
        open={unitModalOpen}
        onClose={() => setUnitModalOpen(false)}
        title={editingUnit ? "Edit Unit" : "Add Syllabus Unit"}
        maxWidth="max-w-md"
        footer={
          <>
            <Button variant="ghost" onClick={() => setUnitModalOpen(false)}>Cancel</Button>
            <Button variant="primary" disabled={!unitForm.title.trim() || saveUnitMut.isPending} onClick={() => saveUnitMut.mutate()}>
              {editingUnit ? "Save Unit" : "Add Unit"}
            </Button>
          </>
        }
      >
        <div className="space-y-3.5">
          <div className="grid grid-cols-3 gap-3">
            <div>
              <Label>Unit #</Label>
              <Input type="number" min="1" value={unitForm.unit_number} onChange={(e) => setUnitForm({ ...unitForm, unit_number: e.target.value })} />
            </div>
            <div className="col-span-2">
              <Label>Weightage (%)</Label>
              <Input type="number" min="0" max="100" value={unitForm.weightage} onChange={(e) => setUnitForm({ ...unitForm, weightage: e.target.value })} placeholder="Optional" />
            </div>
          </div>
          <div>
            <Label>Title *</Label>
            <Input value={unitForm.title} onChange={(e) => setUnitForm({ ...unitForm, title: e.target.value })} placeholder="e.g. Process Scheduling & Deadlocks" autoFocus />
          </div>
          <div>
            <Label>Description</Label>
            <Textarea rows={2} value={unitForm.description} onChange={(e) => setUnitForm({ ...unitForm, description: e.target.value })} />
          </div>
        </div>
      </Modal>

      <ImportSyllabusModal
        open={importSyllabusOpen}
        onClose={() => setImportSyllabusOpen(false)}
        semesters={semesters}
        defaultSubjectId={subject.id}
        defaultSubjectName={subject.name}
        defaultSemesterId={subject.semester_id || undefined}
        onSuccess={() => {
          queryClient.invalidateQueries({ queryKey: ["subject", subjectId] });
          queryClient.invalidateQueries({ queryKey: ["documents", { subject_id: subjectId }] });
        }}
      />

      <ConfirmDialog
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        onConfirm={() => deleteSubjectMut.mutate()}
        title="Delete subject?"
        description={`"${subject.name}" and its syllabus units/topics will be deleted. Library documents will remain intact.`}
        loading={deleteSubjectMut.isPending}
      />
    </div>
  );
}
