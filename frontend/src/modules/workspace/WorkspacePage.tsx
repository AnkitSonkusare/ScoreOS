import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { ArrowUpRight, BookOpen, Calendar, FileUp, FolderOpen, Plus, Search, Trash2 } from "lucide-react";
import { ImportSyllabusModal } from "@/components/workspace/ImportSyllabusModal";
import { Button } from "@/components/ui/Button";
import { Input, Label, Select, Textarea } from "@/components/ui/FormControls";
import { ConfirmDialog, Modal } from "@/components/ui/Overlay";
import { Badge, ProgressBar, Skeleton } from "@/components/ui/Primitives";
import { api } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type { Semester, Subject, SubjectColorToken } from "@/types/api";
import { formatShortDate, SUBJECT_COLOR_VARS } from "@/utils/format";

const COLOR_OPTIONS: { token: SubjectColorToken; label: string }[] = [
  { token: "cobalt", label: "Cobalt" },
  { token: "teal", label: "Teal" },
  { token: "indigo", label: "Indigo" },
  { token: "emerald", label: "Emerald" },
  { token: "amber", label: "Amber" },
  { token: "rose", label: "Rose" },
  { token: "slate", label: "Slate" },
];

export function WorkspacePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);

  const [search, setSearch] = useState("");
  const [semesterFilter, setSemesterFilter] = useState<string>("all");
  const [createOpen, setCreateOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [semesterModalOpen, setSemesterModalOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Subject | null>(null);

  const [form, setForm] = useState({
    name: "",
    code: "",
    semester_id: "",
    description: "",
    credits: "",
    max_marks: "",
    exam_date: "",
    exam_info: "",
    color_token: "cobalt" as SubjectColorToken,
  });

  const [semForm, setSemForm] = useState({
    name: "",
    academic_year: "",
    is_current: true,
  });

  useEffect(() => {
    if (searchParams.get("new") === "1") {
      setCreateOpen(true);
      searchParams.delete("new");
      setSearchParams(searchParams, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  const { data: semesters = [] } = useQuery({
    queryKey: ["semesters"],
    queryFn: () => api.get<Semester[]>("/semesters"),
  });

  const { data: subjects = [], isLoading } = useQuery({
    queryKey: ["subjects", semesterFilter, search],
    queryFn: () => {
      const params = new URLSearchParams();
      if (semesterFilter !== "all") params.set("semester_id", semesterFilter);
      if (search.trim()) params.set("search", search.trim());
      const qs = params.toString();
      return api.get<Subject[]>(`/subjects${qs ? `?${qs}` : ""}`);
    },
  });

  const createSubjectMut = useMutation({
    mutationFn: () =>
      api.post<Subject>("/subjects", {
        name: form.name.trim(),
        code: form.code.trim() || null,
        semester_id: form.semester_id || null,
        description: form.description.trim() || null,
        credits: form.credits ? Number(form.credits) : null,
        max_marks: form.max_marks ? Number(form.max_marks) : null,
        exam_date: form.exam_date || null,
        exam_info: form.exam_info.trim() || null,
        color_token: form.color_token,
      }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["subjects"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      setCreateOpen(false);
      setForm({
        name: "",
        code: "",
        semester_id: "",
        description: "",
        credits: "",
        max_marks: "",
        exam_date: "",
        exam_info: "",
        color_token: "cobalt",
      });
      pushToast({ title: "Subject created", description: created.name, variant: "success" });
      navigate(`/workspace/${created.id}`);
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not create subject", description: err.message, variant: "error" });
    },
  });

  const createSemesterMut = useMutation({
    mutationFn: () =>
      api.post<Semester>("/semesters", {
        name: semForm.name.trim(),
        academic_year: semForm.academic_year.trim() || null,
        is_current: semForm.is_current,
      }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["semesters"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      setSemesterModalOpen(false);
      setSemForm({ name: "", academic_year: "", is_current: true });
      pushToast({ title: "Semester added", description: created.name, variant: "success" });
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not create semester", description: err.message, variant: "error" });
    },
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => api.delete(`/subjects/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["subjects"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      pushToast({
        title: "Subject deleted",
        description: "Uploaded library files were preserved.",
        variant: "success",
      });
      setDeleteTarget(null);
    },
  });

  return (
    <div className="mx-auto max-w-[1280px] px-6 sm:px-8 py-7 space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
            Academic Shelf
          </p>
          <h2 className="mt-1 font-[var(--font-display)] text-[26px] font-semibold tracking-[-0.03em] text-[var(--text-primary)]">
            My Workspace
          </h2>
          <p className="mt-1 text-[13px] text-[var(--text-secondary)]">
            Dedicated folios for every subject, syllabus hierarchy, and exam date.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" size="sm" onClick={() => setImportOpen(true)}>
            <FileUp className="h-3.5 w-3.5" /> Import Syllabus
          </Button>
          <Button variant="secondary" size="sm" onClick={() => setSemesterModalOpen(true)}>
            <Calendar className="h-3.5 w-3.5" /> Add Semester
          </Button>
          <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)}>
            <Plus className="h-3.5 w-3.5" /> New Subject
          </Button>
        </div>
      </div>

      {/* Filters Toolbar */}
      <div className="flex flex-col sm:flex-row sm:items-center gap-3">
        <div className="relative flex-1 max-w-xs">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-[var(--text-tertiary)]" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter subjects…"
            className="pl-8"
          />
        </div>
        <div className="inline-flex items-center gap-0.5 rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--surface-inset)] p-0.5 overflow-x-auto">
          {[{ id: "all", name: "All" }, ...semesters].map((sem) => {
            const active = semesterFilter === sem.id;
            return (
              <button
                key={sem.id}
                onClick={() => setSemesterFilter(sem.id)}
                className={`relative rounded-[7px] px-3 py-1.5 text-[12px] font-medium transition-colors cursor-pointer whitespace-nowrap ${
                  active ? "text-[var(--text-primary)]" : "text-[var(--text-tertiary)] hover:text-[var(--text-primary)]"
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="active-sem-pill"
                    transition={{ type: "spring", stiffness: 440, damping: 34 }}
                    className="absolute inset-0 rounded-[7px] bg-[var(--surface-elevated)] shadow-[var(--shadow-xs)] border border-[var(--border-subtle)]"
                  />
                )}
                <span className="relative z-10">{sem.name}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Physical Folio Subject Grid */}
      {isLoading ? (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          <Skeleton className="h-44" />
          <Skeleton className="h-44" />
          <Skeleton className="h-44" />
        </div>
      ) : subjects.length === 0 ? (
        <div className="surface-panel rounded-[var(--radius-lg)] py-16 px-6 text-center relative overflow-hidden">
          <div className="pointer-events-none absolute inset-0 studio-grid-bg opacity-50" />
          <div className="relative space-y-3">
            <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-[12px] border border-[var(--border-default)] bg-[var(--surface-elevated)] shadow-[var(--shadow-sm)] text-[var(--text-primary)]">
              <BookOpen className="h-5 w-5" />
            </div>
            <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
              No subjects on your shelf yet
            </h3>
            <p className="text-[12.5px] text-[var(--text-secondary)] max-w-sm mx-auto">
              Create your first subject folio to track syllabus units, linked lecture notes, and scoped AI sessions.
            </p>
            <Button variant="primary" size="md" className="mt-2" onClick={() => setCreateOpen(true)}>
              <Plus className="h-4 w-4" /> Create First Subject
            </Button>
          </div>
        </div>
      ) : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {subjects.map((subj) => {
            const pct =
              subj.topic_count > 0
                ? Math.round((subj.completed_topic_count / subj.topic_count) * 100)
                : 0;
            const spineColor = SUBJECT_COLOR_VARS[subj.color_token] || "var(--accent-primary)";
            return (
              <div
                key={subj.id}
                className="card-interactive relative overflow-hidden rounded-[var(--radius-md)] pl-5 pr-5 py-5 flex flex-col justify-between gap-4 group"
              >
                {/* Binder color spine */}
                <span
                  className="absolute left-0 top-0 bottom-0 w-1"
                  style={{ backgroundColor: spineColor }}
                />

                <div className="flex items-start justify-between gap-3">
                  <Link to={`/workspace/${subj.id}`} className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[10.5px] font-medium uppercase tracking-[0.04em] text-[var(--text-tertiary)]">
                        {subj.code || "SUBJECT"}
                      </span>
                      {subj.semester_name && (
                        <span className="text-[10.5px] text-[var(--text-tertiary)]">
                          · {subj.semester_name}
                        </span>
                      )}
                    </div>
                    <h3 className="mt-1 text-[16px] font-semibold tracking-[-0.02em] text-[var(--text-primary)] leading-snug flex items-center gap-1.5">
                      <span className="truncate">{subj.name}</span>
                      <ArrowUpRight className="h-3.5 w-3.5 opacity-0 -translate-x-1 group-hover:opacity-60 group-hover:translate-x-0 transition-all shrink-0" />
                    </h3>
                    {subj.description && (
                      <p className="mt-1.5 text-[12px] text-[var(--text-secondary)] line-clamp-2">
                        {subj.description}
                      </p>
                    )}
                  </Link>
                  <button
                    onClick={() => setDeleteTarget(subj)}
                    title="Delete subject"
                    className="opacity-0 group-hover:opacity-100 focus:opacity-100 rounded-md p-1.5 text-[var(--text-tertiary)] hover:text-[var(--status-error)] hover:bg-[var(--status-error-soft)] transition-all cursor-pointer"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>

                <Link to={`/workspace/${subj.id}`} className="space-y-3">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {subj.credits != null && <Badge tone="neutral">{subj.credits} Cr</Badge>}
                    {subj.max_marks != null && <Badge tone="neutral">{subj.max_marks} marks</Badge>}
                    {subj.exam_date && (
                      <Badge tone="teal">Exam {formatShortDate(subj.exam_date)}</Badge>
                    )}
                  </div>

                  <div className="space-y-1.5 pt-3 border-t border-[var(--border-subtle)]">
                    <div className="flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
                      <span>
                        {subj.unit_count} unit{subj.unit_count === 1 ? "" : "s"} · {subj.topic_count} topic{subj.topic_count === 1 ? "" : "s"}
                      </span>
                      <span className="inline-flex items-center gap-1 font-mono text-[10.5px] text-[var(--text-tertiary)]">
                        <FolderOpen className="h-3 w-3" /> {subj.document_count}
                      </span>
                    </div>
                    <ProgressBar value={pct} tone="primary" />
                  </div>
                </Link>
              </div>
            );
          })}
        </div>
      )}

      {/* Create Subject Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Create Subject"
        description="Add a subject folio to your local workspace."
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button
              variant="primary"
              disabled={!form.name.trim() || createSubjectMut.isPending}
              onClick={() => createSubjectMut.mutate()}
            >
              {createSubjectMut.isPending ? "Creating…" : "Create Subject"}
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <div className="grid sm:grid-cols-3 gap-3">
            <div className="sm:col-span-2">
              <Label htmlFor="subj-name">Subject Name *</Label>
              <Input
                id="subj-name"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="e.g. Operating Systems"
                autoFocus
              />
            </div>
            <div>
              <Label htmlFor="subj-code">Code</Label>
              <Input
                id="subj-code"
                value={form.code}
                onChange={(e) => setForm({ ...form, code: e.target.value })}
                placeholder="e.g. CS301"
              />
            </div>
          </div>

          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <Label htmlFor="subj-sem">Semester</Label>
              <Select
                id="subj-sem"
                value={form.semester_id}
                onChange={(e) => setForm({ ...form, semester_id: e.target.value })}
              >
                <option value="">No semester assigned</option>
                {semesters.map((s) => (
                  <option key={s.id} value={s.id}>{s.name}</option>
                ))}
              </Select>
            </div>
            <div>
              <Label>Binder Spine Color</Label>
              <div className="flex items-center gap-2 h-9">
                {COLOR_OPTIONS.map((opt) => (
                  <button
                    key={opt.token}
                    type="button"
                    title={opt.label}
                    onClick={() => setForm({ ...form, color_token: opt.token })}
                    className={`h-5 w-5 rounded-full cursor-pointer transition-transform ${
                      form.color_token === opt.token ? "ring-2 ring-offset-2 ring-[var(--text-primary)] scale-110" : "opacity-75 hover:opacity-100"
                    }`}
                    style={{ backgroundColor: SUBJECT_COLOR_VARS[opt.token] }}
                  />
                ))}
              </div>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-3">
            <div>
              <Label htmlFor="subj-credits">Credits</Label>
              <Input id="subj-credits" type="number" step="0.5" min="0" value={form.credits} onChange={(e) => setForm({ ...form, credits: e.target.value })} placeholder="4" />
            </div>
            <div>
              <Label htmlFor="subj-marks">Max Marks</Label>
              <Input id="subj-marks" type="number" min="0" value={form.max_marks} onChange={(e) => setForm({ ...form, max_marks: e.target.value })} placeholder="100" />
            </div>
            <div>
              <Label htmlFor="subj-exam-date">Exam Date</Label>
              <Input id="subj-exam-date" type="date" value={form.exam_date} onChange={(e) => setForm({ ...form, exam_date: e.target.value })} />
            </div>
          </div>

          <div>
            <Label htmlFor="subj-desc">Description</Label>
            <Textarea id="subj-desc" rows={2} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Core course objectives or focus areas…" />
          </div>

          <div>
            <Label htmlFor="subj-exam-info">Examination Information</Label>
            <Input id="subj-exam-info" value={form.exam_info} onChange={(e) => setForm({ ...form, exam_info: e.target.value })} placeholder="e.g. 30 internal + 70 end-sem, closed book" />
          </div>
        </div>
      </Modal>

      {/* Add Semester Modal */}
      <Modal
        open={semesterModalOpen}
        onClose={() => setSemesterModalOpen(false)}
        title="Add Semester"
        maxWidth="max-w-md"
        footer={
          <>
            <Button variant="ghost" onClick={() => setSemesterModalOpen(false)}>Cancel</Button>
            <Button
              variant="primary"
              disabled={!semForm.name.trim() || createSemesterMut.isPending}
              onClick={() => createSemesterMut.mutate()}
            >
              Add Semester
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <div>
            <Label htmlFor="sem-name">Semester Name *</Label>
            <Input id="sem-name" value={semForm.name} onChange={(e) => setSemForm({ ...semForm, name: e.target.value })} placeholder="e.g. Semester 4" autoFocus />
          </div>
          <div>
            <Label htmlFor="sem-year">Academic Year</Label>
            <Input id="sem-year" value={semForm.academic_year} onChange={(e) => setSemForm({ ...semForm, academic_year: e.target.value })} placeholder="e.g. 2026–27" />
          </div>
          <label className="flex items-center gap-2 text-xs text-[var(--text-secondary)] cursor-pointer">
            <input type="checkbox" checked={semForm.is_current} onChange={(e) => setSemForm({ ...semForm, is_current: e.target.checked })} />
            Set as active semester
          </label>
        </div>
      </Modal>

      <ImportSyllabusModal
        open={importOpen}
        onClose={() => setImportOpen(false)}
        semesters={semesters}
        subjects={subjects}
        defaultSemesterId={semesterFilter !== "all" ? semesterFilter : undefined}
      />

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && deleteMut.mutate(deleteTarget.id)}
        title="Delete subject?"
        description={`This will permanently remove "${deleteTarget?.name}" and its syllabus units/topics. Documents uploaded to your Library will be preserved and marked unassigned.`}
        loading={deleteMut.isPending}
      />
    </div>
  );
}
