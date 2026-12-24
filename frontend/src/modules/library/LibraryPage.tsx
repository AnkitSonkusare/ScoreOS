import React, { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import {
  AlertTriangle,
  Check,
  Clock,
  Copy,
  Database,
  Download,
  ExternalLink,
  Grid,
  List,
  RefreshCw,
  Search,
  Trash2,
  Upload,
} from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { FileTypeIcon, ProcessingStatusBadge } from "@/components/common/StatusIndicators";
import { Button } from "@/components/ui/Button";
import { Input, Label, Select } from "@/components/ui/FormControls";
import { ConfirmDialog, Drawer, Modal } from "@/components/ui/Overlay";
import { Badge, ProgressBar, Skeleton } from "@/components/ui/Primitives";
import { api, uploadWithProgress } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type {
  DocumentAssetItem,
  DocumentChunkItem,
  DocumentItem,
  DocumentListResponse,
  DocumentPageItem,
  DocumentUploadResponse,
  Subject,
  SubjectDetail,
} from "@/types/api";
import {
  DOCUMENT_CATEGORIES,
  formatBytes,
  formatDurationMs,
  formatRelativeDate,
  SUPPORTED_EXTENSIONS,
} from "@/utils/format";

export function LibraryPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);
  const setActiveTask = useAppStore((s) => s.setActiveTask);
  const setProcessModalOpen = useAppStore((s) => s.setProcessModalOpen);
  const [uploadProgress, setUploadProgress] = useState<{ percent: number; loaded: number; total: number } | null>(null);

  const [viewMode, setViewMode] = useState<"grid" | "list">("grid");
  const [search, setSearch] = useState("");
  const [subjectFilter, setSubjectFilter] = useState("all");
  const [extFilter, setExtFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");

  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadFiles, setUploadFiles] = useState<File[]>([]);
  const [uploadSubjectId, setUploadSubjectId] = useState("");
  const [uploadUnitId, setUploadUnitId] = useState("");
  const [uploadTopicId, setUploadTopicId] = useState("");
  const [uploadCategory, setUploadCategory] = useState("lecture_notes");
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [selectedDocId, setSelectedDocId] = useState<string | null>(searchParams.get("doc"));
  const [inspectorTab, setInspectorTab] = useState<"pages" | "chunks" | "assets">("pages");
  const [renderMode, setRenderMode] = useState<"formatted" | "raw">("formatted");
  const [chunkPageFilter, setChunkPageFilter] = useState<number | "all">("all");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<DocumentItem | null>(null);
  const [metaDraft, setMetaDraft] = useState({
    subject_id: "",
    unit_id: "",
    topic_id: "",
    category: "lecture_notes",
  });

  useEffect(() => {
    const d = searchParams.get("doc");
    if (d) setSelectedDocId(d);
    if (searchParams.get("upload") === "1") {
      setUploadSubjectId(searchParams.get("subject") || "");
      setUploadOpen(true);
      searchParams.delete("upload");
      setSearchParams(searchParams, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  const { data: subjects = [] } = useQuery({
    queryKey: ["subjects"],
    queryFn: () => api.get<Subject[]>("/subjects"),
  });

  const { data: listData, isLoading } = useQuery({
    queryKey: ["documents", { search, subjectFilter, extFilter, statusFilter }],
    queryFn: () => {
      const p = new URLSearchParams();
      if (search.trim()) p.set("search", search.trim());
      if (subjectFilter !== "all") p.set("subject_id", subjectFilter);
      if (extFilter !== "all") p.set("file_ext", extFilter);
      if (statusFilter !== "all") p.set("status", statusFilter);
      p.set("limit", "200");
      return api.get<DocumentListResponse>(`/documents?${p.toString()}`);
    },
    refetchInterval: (q) => {
      const items = q.state.data?.items ?? [];
      const anyActive = items.some((d) =>
        ["uploaded", "queued", "processing", "extracting", "chunking", "indexing"].includes(d.status)
      );
      return anyActive ? 2000 : false;
    },
  });

  const docs = listData?.items ?? [];

  const { data: selectedDoc } = useQuery({
    queryKey: ["document", selectedDocId],
    queryFn: () => api.get<DocumentItem>(`/documents/${selectedDocId}`),
    enabled: !!selectedDocId,
  });

  const { data: uploadSubjectDetail } = useQuery({
    queryKey: ["subject", uploadSubjectId],
    queryFn: () => api.get<SubjectDetail>(`/subjects/${uploadSubjectId}`),
    enabled: !!uploadSubjectId,
  });

  const { data: metaSubjectDetail } = useQuery({
    queryKey: ["subject", metaDraft.subject_id],
    queryFn: () => api.get<SubjectDetail>(`/subjects/${metaDraft.subject_id}`),
    enabled: !!selectedDocId && !!metaDraft.subject_id,
  });

  useEffect(() => {
    if (selectedDoc) {
      setMetaDraft({
        subject_id: selectedDoc.subject_id || "",
        unit_id: selectedDoc.unit_id || "",
        topic_id: selectedDoc.topic_id || "",
        category: selectedDoc.category || "lecture_notes",
      });
    }
  }, [selectedDoc?.id, selectedDoc?.subject_id, selectedDoc?.unit_id, selectedDoc?.topic_id, selectedDoc?.category]);

  const updateMetaMut = useMutation({
    mutationFn: () =>
      api.patch<DocumentItem>(`/documents/${selectedDocId}`, {
        subject_id: metaDraft.subject_id || null,
        unit_id: metaDraft.unit_id || null,
        topic_id: metaDraft.topic_id || null,
        category: metaDraft.category,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["document", selectedDocId] });
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      pushToast({ title: "Metadata saved & synced to index", variant: "success" });
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not save metadata", description: err.message, variant: "error" });
    },
  });

  const { data: docPages = [] } = useQuery({
    queryKey: ["document-pages", selectedDocId],
    queryFn: () => api.get<DocumentPageItem[]>(`/documents/${selectedDocId}/pages`),
    enabled: !!selectedDocId,
  });

  const { data: docChunks = [] } = useQuery({
    queryKey: ["document-chunks", selectedDocId],
    queryFn: () => api.get<DocumentChunkItem[]>(`/documents/${selectedDocId}/chunks`),
    enabled: !!selectedDocId,
  });

  const { data: docAssets = [] } = useQuery({
    queryKey: ["document-assets", selectedDocId],
    queryFn: () => api.get<DocumentAssetItem[]>(`/documents/${selectedDocId}/assets`),
    enabled: !!selectedDocId,
  });

  const copySnippet = (id: string, text: string) => {
    navigator.clipboard?.writeText(text).catch(() => undefined);
    setCopiedId(id);
    window.setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1500);
  };

  const reprocessMut = useMutation({
    mutationFn: ({
      id,
      embedOnly,
      visionOcr,
      ocrOnly,
    }: {
      id: string;
      embedOnly?: boolean;
      visionOcr?: boolean;
      ocrOnly?: boolean;
    }) => {
      const q = ocrOnly
        ? "?ocr_only=true"
        : embedOnly
        ? "?embed_only=true"
        : visionOcr
        ? "?vision_ocr=true"
        : "";
      return api.post(`/documents/${id}/reprocess${q}`);
    },
    onSuccess: (_d, vars) => {
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      pushToast({
        title: vars.ocrOnly
          ? "Vision-only reading queued (skipping chunking & embeddings)"
          : vars.visionOcr
          ? "Vision indexing queued (page-by-page, no OCR fallback)"
          : vars.embedOnly
          ? "Vector embedding queued"
          : "Reprocessing queued (page-by-page Vision model)",
        variant: "info",
      });
    },
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => api.delete(`/documents/${id}`),
    onSuccess: (_d, id) => {
      if (selectedDocId === id) closeInspector();
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      setDeleteTarget(null);
      pushToast({ title: "Document deleted", variant: "success" });
    },
  });

  const openInspector = (id: string) => {
    setSelectedDocId(id);
    setInspectorTab("pages");
    setChunkPageFilter("all");
    const next = new URLSearchParams(searchParams);
    next.set("doc", id);
    setSearchParams(next, { replace: true });
  };

  const closeInspector = () => {
    setSelectedDocId(null);
    const next = new URLSearchParams(searchParams);
    next.delete("doc");
    setSearchParams(next, { replace: true });
  };

  const handleUploadSubmit = async () => {
    if (uploadFiles.length === 0) return;
    setUploading(true);
    const totalSize = uploadFiles.reduce((acc, f) => acc + f.size, 0);
    const displayName =
      uploadFiles.length === 1 ? uploadFiles[0].name : `${uploadFiles.length} documents`;
    setUploadProgress({ percent: 0, loaded: 0, total: totalSize });
    setActiveTask({
      id: `upload-${Date.now()}`,
      kind: "upload",
      title: "Uploading to ScoreOS",
      filename: displayName,
      stageKey: "uploading",
      stageMessage: "Saving a safe copy on this computer…",
      progress: 0,
      bytesLoaded: 0,
      bytesTotal: totalSize,
    });

    try {
      const fd = new FormData();
      uploadFiles.forEach((f) => fd.append("files", f));
      if (uploadSubjectId) fd.append("subject_id", uploadSubjectId);
      if (uploadUnitId) fd.append("unit_id", uploadUnitId);
      if (uploadTopicId) fd.append("topic_id", uploadTopicId);
      fd.append("category", uploadCategory);
      const res = await uploadWithProgress<DocumentUploadResponse>(
        "/documents/upload",
        fd,
        (info) => {
          setUploadProgress(info);
          setActiveTask({
            id: "active-upload",
            kind: "upload",
            title: info.percent < 100 ? "Uploading to ScoreOS" : "Finishing upload…",
            filename: displayName,
            stageKey: info.percent < 100 ? "uploading" : "queued",
            stageMessage:
              info.percent < 100
                ? `Uploading ${info.percent}% (${formatBytes(info.loaded)} of ${formatBytes(info.total)})`
                : "Checking file safety and adding to processing queue…",
            progress: Math.max(2, Math.round(info.percent * 0.2)),
            bytesLoaded: info.loaded,
            bytesTotal: info.total,
          });
        }
      );
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      setUploadOpen(false);
      setUploadFiles([]);
      setUploadProgress(null);

      if (res.accepted_count > 0) {
        setActiveTask({
          id: res.results.find((r) => r.status === "accepted")?.document?.id || "processing",
          kind: "processing",
          title: "Processing your document",
          filename: displayName,
          stageKey: "queued",
          stageMessage: "Saved safely! Starting page-by-page reading…",
          progress: 12,
        });
      } else {
        setActiveTask(null);
      }

      const summary = [
        res.accepted_count > 0 ? `${res.accepted_count} queued` : null,
        res.duplicate_count > 0 ? `${res.duplicate_count} duplicate skipped` : null,
        res.rejected_count > 0 ? `${res.rejected_count} rejected` : null,
      ]
        .filter(Boolean)
        .join(" · ");
      pushToast({
        title: "Upload complete",
        description: summary,
        variant: res.rejected_count > 0 && res.accepted_count === 0 ? "error" : "success",
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setActiveTask({
        id: "upload-err",
        kind: "upload",
        title: "Upload failed",
        filename: displayName,
        stageKey: "uploading",
        stageMessage: "Could not upload file",
        progress: 0,
        error: msg,
      });
      pushToast({
        title: "Upload failed",
        description: msg,
        variant: "error",
      });
    } finally {
      setUploading(false);
      setUploadProgress(null);
    }
  };

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const dropped = Array.from(e.dataTransfer.files);
    if (dropped.length > 0) {
      setUploadFiles((prev) => [...prev, ...dropped]);
      setUploadOpen(true);
    }
  };

  return (
    <div
      className="mx-auto max-w-[1320px] px-5 sm:px-8 py-7 space-y-6 min-h-[calc(100vh-80px)]"
      onDragOver={(e) => {
        e.preventDefault();
        if (!dragging) setDragging(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget.contains(e.relatedTarget as Node)) return;
        setDragging(false);
      }}
      onDrop={onDrop}
    >
      {/* Full-viewport subtle drop hint */}
      {dragging && (
        <div className="fixed inset-4 z-40 rounded-[var(--radius-xl)] border-2 border-dashed border-[var(--accent-primary)] bg-[var(--accent-primary-soft)]/80 backdrop-blur-[4px] flex flex-col items-center justify-center pointer-events-none">
          <Upload className="h-9 w-9 text-[var(--accent-primary)]" />
          <p className="mt-3 text-base font-semibold text-[var(--text-primary)]">
            Drop documents to import into ScoreOS
          </p>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">
            PDF, DOCX, PPTX, TXT, MD, PNG, JPG, WEBP, CSV, XLSX
          </p>
        </div>
      )}

      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
            Local Vault
          </p>
          <h2 className="mt-1 font-[var(--font-display)] text-[26px] font-semibold tracking-[-0.03em] text-[var(--text-primary)]">
            Document Library
          </h2>
          <p className="mt-1 text-[13px] text-[var(--text-secondary)]">
            Native extraction, table parsing, semantic chunking, and local FTS5 / Qdrant indexing.
          </p>
        </div>
        <Button variant="primary" size="sm" onClick={() => setUploadOpen(true)}>
          <Upload className="h-3.5 w-3.5" /> Upload Documents
        </Button>
      </div>

      {/* Filters & View Toggle */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px] max-w-xs">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-[var(--text-tertiary)]" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter documents…"
            className="pl-8"
          />
        </div>
        <Select
          value={subjectFilter}
          onChange={(e) => setSubjectFilter(e.target.value)}
          className="w-40"
        >
          <option value="all">All Subjects</option>
          <option value="unassigned">Unassigned</option>
          {subjects.map((s) => (
            <option key={s.id} value={s.id}>{s.name}</option>
          ))}
        </Select>
        <Select
          value={extFilter}
          onChange={(e) => setExtFilter(e.target.value)}
          className="w-32"
        >
          <option value="all">All Types</option>
          {SUPPORTED_EXTENSIONS.map((ext) => (
            <option key={ext} value={ext}>{ext.toUpperCase()}</option>
          ))}
        </Select>
        <Select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="w-36"
        >
          <option value="all">All Status</option>
          <option value="completed">Indexed</option>
          <option value="processing">Processing</option>
          <option value="queued">Queued</option>
          <option value="failed">Failed</option>
        </Select>

        <div className="ml-auto flex items-center rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--surface-inset)] p-0.5">
          <button
            onClick={() => setViewMode("grid")}
            aria-label="Grid view"
            className={`rounded-[7px] p-1.5 cursor-pointer transition-colors ${
              viewMode === "grid"
                ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-xs)] border border-[var(--border-subtle)]"
                : "text-[var(--text-tertiary)] hover:text-[var(--text-primary)] border border-transparent"
            }`}
          >
            <Grid className="h-3.5 w-3.5" />
          </button>
          <button
            onClick={() => setViewMode("list")}
            aria-label="List view"
            className={`rounded-[7px] p-1.5 cursor-pointer transition-colors ${
              viewMode === "list"
                ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-xs)] border border-[var(--border-subtle)]"
                : "text-[var(--text-tertiary)] hover:text-[var(--text-primary)] border border-transparent"
            }`}
          >
            <List className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Document Collection */}
      {isLoading ? (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          <Skeleton className="h-36" />
          <Skeleton className="h-36" />
          <Skeleton className="h-36" />
        </div>
      ) : docs.length === 0 ? (
        <div
          onClick={() => setUploadOpen(true)}
          className="surface-panel rounded-[var(--radius-lg)] py-20 px-6 text-center cursor-pointer relative overflow-hidden group hover:border-[var(--border-strong)] transition-colors"
        >
          <div className="pointer-events-none absolute inset-0 studio-grid-bg opacity-55" />
          <div className="relative space-y-3">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-[14px] border border-[var(--border-default)] bg-[var(--surface-elevated)] shadow-[var(--shadow-sm)] text-[var(--text-primary)] group-hover:-translate-y-0.5 transition-transform">
              <Upload className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
                Drop study materials or click to browse
              </h3>
              <p className="mt-1 text-[12.5px] text-[var(--text-secondary)]">
                Files stay locally in <span className="font-mono text-[11px]">data/uploads/</span> and are indexed automatically.
              </p>
            </div>
            <div className="flex flex-wrap justify-center gap-1.5 pt-2">
              {["PDF", "DOCX", "PPTX", "MD", "TXT", "CSV", "XLSX", "PNG", "JPG", "WEBP"].map((ext) => (
                <span key={ext} className="keycap">
                  {ext}
                </span>
              ))}
            </div>
          </div>
        </div>
      ) : viewMode === "grid" ? (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {docs.map((doc) => {
            const active = ["uploaded", "queued", "processing", "extracting", "chunking", "indexing"].includes(doc.status);
            return (
              <div
                key={doc.id}
                onClick={() => openInspector(doc.id)}
                className="card-interactive rounded-[var(--radius-md)] p-4 flex flex-col justify-between gap-3.5 cursor-pointer group"
              >
                <div className="flex items-start gap-3">
                  <FileTypeIcon ext={doc.file_ext} />
                  <div className="min-w-0 flex-1">
                    <h3 className="truncate text-[13.5px] font-semibold text-[var(--text-primary)] group-hover:text-[var(--accent-primary)] transition-colors">
                      {doc.original_filename}
                    </h3>
                    <p className="mt-0.5 text-[11.5px] text-[var(--text-tertiary)] truncate">
                      {doc.subject_name || "Unassigned"} · {formatBytes(doc.file_size)}
                    </p>
                  </div>
                </div>

                {active && <ProgressBar value={doc.progress} tone="primary" />}

                <div className="flex items-center justify-between gap-2 pt-2 border-t border-[var(--border-subtle)]">
                  <ProcessingStatusBadge status={doc.status} />
                  <div className="flex items-center gap-1.5 text-[11px] text-[var(--text-tertiary)] tabular-nums">
                    {doc.processing_ms != null && (
                      <>
                        <span className="inline-flex items-center gap-0.5 font-mono" title="Processing time">
                          <Clock className="h-3 w-3" />
                          {formatDurationMs(doc.processing_ms)}
                        </span>
                        <span>·</span>
                      </>
                    )}
                    <span className="font-mono uppercase">{doc.file_ext}</span>
                    <span>·</span>
                    <span>{formatRelativeDate(doc.uploaded_at)}</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="surface-panel rounded-[var(--radius-md)] overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/55 text-[11px] uppercase tracking-wider text-[var(--text-tertiary)]">
                  <th className="py-2.5 pl-4 pr-3">Name</th>
                  <th className="py-2.5 px-3 hidden md:table-cell">Subject</th>
                  <th className="py-2.5 px-3 hidden sm:table-cell">Type</th>
                  <th className="py-2.5 px-3 hidden sm:table-cell">Size</th>
                  <th className="py-2.5 px-3">Status</th>
                  <th className="py-2.5 px-3 hidden lg:table-cell">Chunks</th>
                  <th className="py-2.5 pl-3 pr-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)] text-[13px]">
                {docs.map((doc) => (
                  <tr
                    key={doc.id}
                    onClick={() => openInspector(doc.id)}
                    className="hover:bg-[var(--surface-hover)]/45 cursor-pointer"
                  >
                    <td className="py-2.5 pl-4 pr-3">
                      <div className="flex items-center gap-2.5">
                        <FileTypeIcon ext={doc.file_ext} className="h-7 w-7 rounded-[7px]" />
                        <span className="truncate max-w-[260px] font-medium text-[var(--text-primary)]">
                          {doc.original_filename}
                        </span>
                      </div>
                    </td>
                    <td className="py-2.5 px-3 text-xs text-[var(--text-secondary)] hidden md:table-cell">
                      {doc.subject_name || "Unassigned"}
                    </td>
                    <td className="py-2.5 px-3 font-mono text-[11px] uppercase text-[var(--text-tertiary)] hidden sm:table-cell">
                      {doc.file_ext}
                    </td>
                    <td className="py-2.5 px-3 text-xs text-[var(--text-secondary)] hidden sm:table-cell">
                      {formatBytes(doc.file_size)}
                    </td>
                    <td className="py-2.5 px-3"><ProcessingStatusBadge status={doc.status} /></td>
                    <td className="py-2.5 px-3 text-xs text-[var(--text-tertiary)] tabular-nums hidden lg:table-cell">
                      <div>{doc.chunk_count}</div>
                      {doc.processing_ms != null && (
                        <div className="inline-flex items-center gap-0.5 font-mono text-[10px]">
                          <Clock className="h-2.5 w-2.5" />
                          {formatDurationMs(doc.processing_ms)}
                        </div>
                      )}
                    </td>
                    <td
                      className="py-2.5 pl-3 pr-4 text-right"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <div className="inline-flex items-center gap-1">
                        {doc.status === "failed" && (
                          <button
                            onClick={() => reprocessMut.mutate({ id: doc.id })}
                            title="Retry processing"
                            className="rounded p-1.5 text-[var(--accent-primary)] hover:bg-[var(--accent-primary-soft)] cursor-pointer"
                          >
                            <RefreshCw className="h-3.5 w-3.5" />
                          </button>
                        )}
                        <button
                          onClick={() => setDeleteTarget(doc)}
                          title="Delete document"
                          className="rounded p-1.5 text-[var(--text-tertiary)] hover:text-[var(--status-error)] hover:bg-[var(--status-error-soft)] cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Upload Modal */}
      <Modal
        open={uploadOpen}
        onClose={() => !uploading && setUploadOpen(false)}
        title="Upload Documents"
        description="Original files are stored locally under data/uploads and processed asynchronously."
        spring
        footer={
          <>
            <Button variant="ghost" onClick={() => setUploadOpen(false)} disabled={uploading}>
              Cancel
            </Button>
            <Button
              variant="primary"
              disabled={uploadFiles.length === 0 || uploading}
              onClick={handleUploadSubmit}
            >
              {uploading ? "Uploading…" : `Upload ${uploadFiles.length || ""} File${uploadFiles.length === 1 ? "" : "s"}`}
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <motion.div
            whileHover={{ scale: 1.008 }}
            whileTap={{ scale: 0.992 }}
            transition={{ type: "spring", stiffness: 420, damping: 28 }}
            onDragOver={(e) => {
              e.preventDefault();
              e.stopPropagation();
              setDragging(true);
            }}
            onDragLeave={(e) => {
              e.stopPropagation();
              setDragging(false);
            }}
            onDrop={(e) => {
              e.preventDefault();
              e.stopPropagation();
              setDragging(false);
              const picked = Array.from(e.dataTransfer.files || []);
              if (picked.length > 0) {
                setUploadFiles((prev) => [...prev, ...picked]);
              }
            }}
            onClick={() => fileInputRef.current?.click()}
            className={`group rounded-[var(--radius-md)] border-2 border-dashed p-6 text-center cursor-pointer transition-all duration-200 ${
              dragging
                ? "border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] shadow-[0_0_0_4px_var(--accent-primary-ring)]"
                : "border-[var(--border-default)] hover:border-[var(--accent-primary)] bg-[var(--surface-subtle)]/50 hover:bg-[var(--surface-subtle)]/85"
            }`}
          >
            <motion.div
              animate={dragging ? { y: -4, scale: 1.12 } : { y: 0, scale: 1 }}
              transition={{ type: "spring", stiffness: 400, damping: 22 }}
              className="mx-auto flex h-11 w-11 items-center justify-center rounded-2xl bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]"
            >
              <Upload className="h-5 w-5 transition-transform duration-200 group-hover:-translate-y-0.5" />
            </motion.div>
            <p className="mt-2.5 text-[13px] font-medium text-[var(--text-primary)]">
              {dragging ? "Drop files to add them" : "Click to browse or drag files here"}
            </p>
            <p className="mt-1 text-[11px] text-[var(--text-tertiary)]">
              PDF, DOCX, PPTX, TXT, MD, PNG, JPG, JPEG, WEBP, CSV, XLSX
            </p>
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept={SUPPORTED_EXTENSIONS.map((e) => `.${e}`).join(",")}
              className="hidden"
              onChange={(e) => {
                const picked = Array.from(e.target.files || []);
                setUploadFiles((prev) => [...prev, ...picked]);
              }}
            />
          </motion.div>

          <AnimatePresence initial={false}>
            {uploadFiles.length > 0 && (
              <motion.div
                initial={{ opacity: 0, y: -6, height: 0 }}
                animate={{ opacity: 1, y: 0, height: "auto" }}
                exit={{ opacity: 0, y: -6, height: 0 }}
                transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
                className="overflow-hidden"
              >
                <div className="max-h-36 overflow-y-auto rounded-[var(--radius-sm)] border border-[var(--border-subtle)] divide-y divide-[var(--border-subtle)]">
                  <AnimatePresence initial={false}>
                    {uploadFiles.map((f, idx) => (
                      <motion.div
                        key={`${f.name}-${f.size}-${idx}`}
                        initial={{ opacity: 0, x: -8 }}
                        animate={{ opacity: 1, x: 0 }}
                        exit={{ opacity: 0, x: 12, height: 0 }}
                        transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                        className="flex items-center justify-between px-3 py-2 text-xs bg-[var(--surface-elevated)]/60"
                      >
                        <span className="truncate font-medium text-[var(--text-primary)]">{f.name}</span>
                        <div className="flex items-center gap-2 shrink-0">
                          <span className="font-mono text-[11px] text-[var(--text-tertiary)]">
                            {formatBytes(f.size)}
                          </span>
                          <button
                            onClick={() => setUploadFiles((prev) => prev.filter((_, i) => i !== idx))}
                            className="text-[var(--text-tertiary)] hover:text-[var(--status-error)] cursor-pointer transition-colors"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </motion.div>
                    ))}
                  </AnimatePresence>
                </div>
              </motion.div>
            )}
          </AnimatePresence>

          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <Label>Assign Subject</Label>
              <Select
                value={uploadSubjectId}
                onChange={(e) => {
                  setUploadSubjectId(e.target.value);
                  setUploadUnitId("");
                  setUploadTopicId("");
                }}
              >
                <option value="">Unassigned (General Library)</option>
                {subjects.map((s) => (
                  <option key={s.id} value={s.id}>{s.name}</option>
                ))}
              </Select>
            </div>
            <div>
              <Label>Resource Category</Label>
              <Select value={uploadCategory} onChange={(e) => setUploadCategory(e.target.value)}>
                {DOCUMENT_CATEGORIES.map((c) => (
                  <option key={c.value} value={c.value}>{c.label}</option>
                ))}
              </Select>
            </div>
            {uploadSubjectId && (uploadSubjectDetail?.units?.length ?? 0) > 0 && (
              <>
                <div>
                  <Label>Unit (optional)</Label>
                  <Select
                    value={uploadUnitId}
                    onChange={(e) => {
                      setUploadUnitId(e.target.value);
                      setUploadTopicId("");
                    }}
                  >
                    <option value="">All / Unspecified</option>
                    {uploadSubjectDetail!.units.map((u) => (
                      <option key={u.id} value={u.id}>
                        Unit {u.unit_number}: {u.title}
                      </option>
                    ))}
                  </Select>
                </div>
                <div>
                  <Label>Topic (optional)</Label>
                  <Select value={uploadTopicId} onChange={(e) => setUploadTopicId(e.target.value)}>
                    <option value="">All / Unspecified</option>
                    {(uploadUnitId
                      ? uploadSubjectDetail!.units.find((u) => u.id === uploadUnitId)?.topics ?? []
                      : uploadSubjectDetail!.units.flatMap((u) => u.topics)
                    ).map((t) => (
                      <option key={t.id} value={t.id}>{t.title}</option>
                    ))}
                  </Select>
                </div>
              </>
            )}
          </div>

          {uploading && uploadProgress && (
            <div className="rounded-[12px] border border-[var(--border-default)] bg-[var(--surface-subtle)]/70 p-3.5 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-[var(--text-primary)]">
                  Uploading {uploadProgress.percent}%
                </span>
                <button
                  type="button"
                  onClick={() => setProcessModalOpen(true)}
                  className="font-semibold text-[var(--accent-primary)] hover:underline cursor-pointer"
                >
                  See what’s happening →
                </button>
              </div>
              <ProgressBar value={uploadProgress.percent} tone="primary" />
              <p className="font-mono text-[10.5px] text-[var(--text-tertiary)]">
                {formatBytes(uploadProgress.loaded)} / {formatBytes(uploadProgress.total)}
              </p>
            </div>
          )}
        </div>
      </Modal>

      {/* Document Inspector Drawer */}
      <Drawer
        open={!!selectedDocId}
        onClose={closeInspector}
        title={selectedDoc?.original_filename || "Document Inspector"}
        subtitle={
          selectedDoc
            ? `${selectedDoc.file_ext.toUpperCase()} · ${formatBytes(selectedDoc.file_size)} · ${selectedDoc.page_count} page(s) · ${selectedDoc.chunk_count} chunk(s)${
                selectedDoc.processing_ms != null ? ` · Took ${formatDurationMs(selectedDoc.processing_ms)}` : ""
              }`
            : undefined
        }
        widthClass="max-w-4xl"
      >
        {selectedDoc && (
          <div className="flex flex-col h-full">
            <div className="p-5 space-y-4 border-b border-[var(--border-subtle)]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <ProcessingStatusBadge status={selectedDoc.status} />
                  {selectedDoc.embedding_status === "completed" ? (
                    <Badge tone="teal">Vectors Indexed</Badge>
                  ) : selectedDoc.embedding_status === "skipped_ocr_only" ? (
                    <Badge tone="accent">Vision Only (no index)</Badge>
                  ) : selectedDoc.embedding_status === "skipped_no_provider" ? (
                    <Badge tone="neutral">FTS5 Keyword Only</Badge>
                  ) : selectedDoc.embedding_status === "failed" ? (
                    <Badge tone="warning">Embedding Failed</Badge>
                  ) : null}
                  {selectedDoc.ocr_used && (
                    <Badge tone="accent">
                      {selectedDoc.ocr_engine?.startsWith("vision:")
                        ? `Vision: ${selectedDoc.ocr_engine.slice(7)}`
                        : `Vision: ${selectedDoc.ocr_engine || "enabled"}`}
                    </Badge>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <a
                    href={`/api/v1/documents/${selectedDoc.id}/file`}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex h-8 items-center gap-1 rounded-[var(--radius-xs)] border border-[var(--border-default)] bg-[var(--surface-elevated)] px-2.5 text-xs font-medium hover:bg-[var(--surface-hover)]"
                  >
                    <ExternalLink className="h-3.5 w-3.5" /> Open
                  </a>
                  <a
                    href={`/api/v1/documents/${selectedDoc.id}/file?download=true`}
                    className="inline-flex h-8 items-center gap-1 rounded-[var(--radius-xs)] border border-[var(--border-default)] bg-[var(--surface-elevated)] px-2.5 text-xs font-medium hover:bg-[var(--surface-hover)]"
                  >
                    <Download className="h-3.5 w-3.5" />
                  </a>
                  {selectedDoc.chunk_count > 0 && selectedDoc.embedding_status !== "completed" && (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => reprocessMut.mutate({ id: selectedDoc.id, embedOnly: true })}
                    >
                      <Database className="h-3.5 w-3.5" /> Embed
                    </Button>
                  )}
                  <Button
                    variant="secondary"
                    size="sm"
                    title="Convert all pages to images, re-read with Vision AI, rebuild chunks, and refresh local index"
                    onClick={() => reprocessMut.mutate({ id: selectedDoc.id })}
                  >
                    <RefreshCw className="h-3.5 w-3.5" /> Reprocess
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-[var(--status-error)] hover:bg-[var(--status-error-soft)]"
                    onClick={() => setDeleteTarget(selectedDoc)}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>

              {/* Editable Document Metadata (syncs to chunks & FTS5) */}
              <div className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--surface-subtle)]/45 p-3 space-y-2.5">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  <div>
                    <p className="text-[10px] font-mono uppercase text-[var(--text-tertiary)] mb-1">Subject</p>
                    <Select
                      className="h-8"
                      value={metaDraft.subject_id}
                      onChange={(e) =>
                        setMetaDraft({ ...metaDraft, subject_id: e.target.value, unit_id: "", topic_id: "" })
                      }
                    >
                      <option value="">General</option>
                      {subjects.map((s) => (
                        <option key={s.id} value={s.id}>{s.name}</option>
                      ))}
                    </Select>
                  </div>
                  <div>
                    <p className="text-[10px] font-mono uppercase text-[var(--text-tertiary)] mb-1">Unit</p>
                    <Select
                      className="h-8"
                      value={metaDraft.unit_id}
                      disabled={!metaDraft.subject_id}
                      onChange={(e) =>
                        setMetaDraft({ ...metaDraft, unit_id: e.target.value, topic_id: "" })
                      }
                    >
                      <option value="">None</option>
                      {(metaSubjectDetail?.units ?? []).map((u) => (
                        <option key={u.id} value={u.id}>Unit {u.unit_number}: {u.title}</option>
                      ))}
                    </Select>
                  </div>
                  <div>
                    <p className="text-[10px] font-mono uppercase text-[var(--text-tertiary)] mb-1">Topic</p>
                    <Select
                      className="h-8"
                      value={metaDraft.topic_id}
                      disabled={!metaDraft.subject_id}
                      onChange={(e) => setMetaDraft({ ...metaDraft, topic_id: e.target.value })}
                    >
                      <option value="">None</option>
                      {(metaDraft.unit_id
                        ? metaSubjectDetail?.units.find((u) => u.id === metaDraft.unit_id)?.topics ?? []
                        : metaSubjectDetail?.units.flatMap((u) => u.topics) ?? []
                      ).map((t) => (
                        <option key={t.id} value={t.id}>{t.title}</option>
                      ))}
                    </Select>
                  </div>
                  <div>
                    <p className="text-[10px] font-mono uppercase text-[var(--text-tertiary)] mb-1">Category</p>
                    <Select
                      className="h-8"
                      value={metaDraft.category}
                      onChange={(e) => setMetaDraft({ ...metaDraft, category: e.target.value })}
                    >
                      {DOCUMENT_CATEGORIES.map((c) => (
                        <option key={c.value} value={c.value}>{c.label}</option>
                      ))}
                    </Select>
                  </div>
                </div>
                <div className="flex justify-end">
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={updateMetaMut.isPending}
                    onClick={() => updateMetaMut.mutate()}
                  >
                    {updateMetaMut.isPending ? "Saving…" : "Save Metadata"}
                  </Button>
                </div>
              </div>

              {selectedDoc.error_message && (
                <div className="rounded-[var(--radius-sm)] bg-[var(--status-error-soft)] border border-[var(--status-error)]/20 p-3 text-xs text-[var(--status-error)]">
                  {selectedDoc.error_message}
                </div>
              )}
              {selectedDoc.warnings.length > 0 && (
                <div className="rounded-[var(--radius-sm)] bg-[var(--status-warning-soft)] border border-[var(--status-warning)]/20 p-3 space-y-1 text-xs text-[var(--status-warning)]">
                  {selectedDoc.warnings.map((w, i) => (
                    <div key={i} className="flex items-start gap-2">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                      <span>{w}</span>
                    </div>
                  ))}
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] -mb-5">
                <div className="flex gap-1">
                  {(
                    [
                      { key: "pages", label: `Pages (${docPages.length || selectedDoc.page_count})` },
                      { key: "chunks", label: `Chunks (${docChunks.length || selectedDoc.chunk_count})` },
                      { key: "assets", label: `Assets (${docAssets.length || selectedDoc.asset_count})` },
                    ] as const
                  ).map((t) => (
                    <button
                      key={t.key}
                      onClick={() => setInspectorTab(t.key)}
                      className={`px-3 py-2 text-xs font-medium border-b-2 transition-colors cursor-pointer ${
                        inspectorTab === t.key
                          ? "border-[var(--accent-primary)] text-[var(--text-primary)]"
                          : "border-transparent text-[var(--text-tertiary)] hover:text-[var(--text-primary)]"
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
                {inspectorTab !== "assets" && (
                  <div className="inline-flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-subtle)] p-0.5 mb-1.5 text-[11px]">
                    {(["formatted", "raw"] as const).map((m) => (
                      <button
                        key={m}
                        type="button"
                        onClick={() => setRenderMode(m)}
                        className={`px-2 py-0.5 rounded-md font-medium capitalize transition-colors cursor-pointer ${
                          renderMode === m
                            ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-xs)]"
                            : "text-[var(--text-tertiary)] hover:text-[var(--text-primary)]"
                        }`}
                      >
                        {m}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-4">
              {inspectorTab === "pages" &&
                (docPages.length === 0 ? (
                  <p className="text-xs text-[var(--text-tertiary)]">No extracted pages yet.</p>
                ) : (
                  docPages.map((pg) => {
                    const pageChunks = docChunks.filter((c) => c.page_number === pg.page_number);
                    const wordCount = pg.text_content.trim()
                      ? pg.text_content.trim().split(/\s+/).length
                      : 0;
                    const methodTone =
                      pg.extraction_method === "vision" || pg.extraction_method === "vision_ocr"
                        ? "accent"
                        : pg.extraction_method === "ocr"
                        ? "warning"
                        : "neutral";
                    const methodLabel =
                      pg.extraction_method === "vision" || pg.extraction_method === "vision_ocr"
                        ? "Vision"
                        : pg.extraction_method === "vision_pending"
                        ? "Vision Pending"
                        : pg.extraction_method === "ocr"
                        ? "OCR"
                        : pg.extraction_method;

                    return (
                      <div
                        key={pg.id}
                        className="rounded-[14px] border border-[var(--border-subtle)] bg-[var(--surface-elevated)] shadow-[var(--shadow-xs)] overflow-hidden"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/55 px-4 py-2.5 text-xs">
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-[var(--text-primary)]">
                              Page {pg.page_number}
                            </span>
                            <Badge tone={methodTone}>{methodLabel}</Badge>
                            <span className="font-mono text-[10.5px] text-[var(--text-tertiary)] tabular-nums">
                              {wordCount} words
                            </span>
                            {pg.duration_ms != null && (
                              <span
                                title="Time taken to extract this page"
                                className="inline-flex items-center gap-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--surface-elevated)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--text-secondary)] tabular-nums"
                              >
                                <Clock className="h-2.5 w-2.5 text-[var(--accent-primary)]" />
                                {formatDurationMs(pg.duration_ms)}
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-1.5 text-[11px] text-[var(--text-tertiary)]">
                            {pg.ocr_confidence != null && (
                              <Badge tone={pg.ocr_confidence >= 0.75 ? "success" : "warning"}>
                                {Math.round(pg.ocr_confidence * 100)}% conf
                              </Badge>
                            )}
                            {pg.has_tables && <Badge tone="teal">Table</Badge>}
                            {pg.has_images && <Badge tone="neutral">Visual</Badge>}
                            {pg.text_content && (
                              <button
                                type="button"
                                onClick={() => copySnippet(`page-${pg.id}`, pg.text_content)}
                                className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--surface-elevated)] px-2 py-0.5 text-[10.5px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-hover)] cursor-pointer"
                              >
                                {copiedId === `page-${pg.id}` ? (
                                  <>
                                    <Check className="h-3 w-3 text-[var(--status-success)]" /> Copied
                                  </>
                                ) : (
                                  <>
                                    <Copy className="h-3 w-3" /> Copy
                                  </>
                                )}
                              </button>
                            )}
                          </div>
                        </div>

                        <div
                          className={`p-4 gap-4 ${
                            pg.preview_url ? "grid lg:grid-cols-[260px_1fr] items-start" : ""
                          }`}
                        >
                          {pg.preview_url && (
                            <a
                              href={pg.preview_url}
                              target="_blank"
                              rel="noreferrer"
                              title="Open full-size page image"
                              className="block rounded-[10px] border border-[var(--border-subtle)] bg-white p-1.5 hover:border-[var(--accent-primary)] transition-colors"
                            >
                              <img
                                src={pg.preview_url}
                                alt={`Page ${pg.page_number} preview`}
                                className="w-full max-h-[380px] rounded-[6px] object-contain"
                              />
                              <p className="mt-1 text-center font-mono text-[10px] text-slate-500">
                                Original scan · click to zoom
                              </p>
                            </a>
                          )}

                          <div className="min-w-0 max-h-[420px] overflow-y-auto rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-panel)]/55 p-4">
                            {!pg.text_content ? (
                              <p className="text-[12.5px] italic text-[var(--text-tertiary)]">
                                No text extracted from this page yet. Check any warning banner above or re-run Vision Only.
                              </p>
                            ) : renderMode === "raw" ? (
                              <pre className="whitespace-pre-wrap break-words font-mono text-[12px] leading-relaxed text-[var(--text-secondary)]">
                                {pg.text_content}
                              </pre>
                            ) : (
                              <AcademicMarkdown
                                content={pg.text_content}
                                className="text-[13.5px] leading-[1.7]"
                              />
                            )}
                          </div>
                        </div>

                        {pageChunks.length > 0 && (
                          <details className="border-t border-[var(--border-subtle)] bg-[var(--surface-subtle)]/35 px-4 py-2.5">
                            <summary className="cursor-pointer select-none text-[11.5px] font-medium text-[var(--accent-primary)] hover:underline">
                              {pageChunks.length} chunk{pageChunks.length === 1 ? "" : "s"} created from Page {pg.page_number}
                            </summary>
                            <div className="mt-2.5 space-y-2.5">
                              {pageChunks.map((ch) => (
                                <div
                                  key={ch.id}
                                  className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-elevated)] p-3 space-y-2"
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2 text-[10.5px] font-mono text-[var(--text-tertiary)]">
                                    <span>
                                      Chunk #{ch.chunk_index + 1} · ~{ch.token_estimate} tok
                                    </span>
                                    <div className="flex items-center gap-1.5">
                                      <Badge tone="neutral">{ch.chunk_type}</Badge>
                                      {ch.is_embedded && <Badge tone="teal">Embedded</Badge>}
                                    </div>
                                  </div>
                                  {renderMode === "raw" ? (
                                    <pre className="whitespace-pre-wrap break-words font-mono text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
                                      {ch.content}
                                    </pre>
                                  ) : (
                                    <AcademicMarkdown
                                      content={ch.content}
                                      className="text-[13px] leading-[1.65]"
                                    />
                                  )}
                                </div>
                              ))}
                            </div>
                          </details>
                        )}
                      </div>
                    );
                  })
                ))}

              {inspectorTab === "chunks" &&
                (docChunks.length === 0 ? (
                  <div className="rounded-[14px] border border-[var(--border-subtle)] bg-[var(--surface-elevated)] p-6 text-center space-y-3">
                    <p className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                      No chunks built yet
                    </p>
                    <p className="text-[12px] text-[var(--text-secondary)] max-w-md mx-auto">
                      {selectedDoc.embedding_status === "skipped_ocr_only"
                        ? "This document has extracted pages without chunks yet. Click Reprocess to build searchable chunks & embeddings."
                        : "Click Reprocess to split extracted pages into searchable study chunks."}
                    </p>
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={() => reprocessMut.mutate({ id: selectedDoc.id })}
                    >
                      <RefreshCw className="h-3.5 w-3.5" /> Reprocess Document
                    </Button>
                  </div>
                ) : (
                  <div className="space-y-3">
                    {(() => {
                      const uniquePages = Array.from(
                        new Set(docChunks.map((c) => c.page_number).filter((n): n is number => n != null))
                      ).sort((a, b) => a - b);
                      const visibleChunks =
                        chunkPageFilter === "all"
                          ? docChunks
                          : docChunks.filter((c) => c.page_number === chunkPageFilter);
                      return (
                        <>
                          {uniquePages.length > 1 && (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => setChunkPageFilter("all")}
                                className={`rounded-full px-2.5 py-1 text-[11px] font-medium border transition-colors cursor-pointer ${
                                  chunkPageFilter === "all"
                                    ? "border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]"
                                    : "border-[var(--border-subtle)] bg-[var(--surface-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                                }`}
                              >
                                All ({docChunks.length})
                              </button>
                              {uniquePages.map((pn) => {
                                const cnt = docChunks.filter((c) => c.page_number === pn).length;
                                return (
                                  <button
                                    key={pn}
                                    type="button"
                                    onClick={() => setChunkPageFilter(pn)}
                                    className={`rounded-full px-2.5 py-1 text-[11px] font-medium border transition-colors cursor-pointer ${
                                      chunkPageFilter === pn
                                        ? "border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]"
                                        : "border-[var(--border-subtle)] bg-[var(--surface-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                                    }`}
                                  >
                                    p.{pn} ({cnt})
                                  </button>
                                );
                              })}
                            </div>
                          )}

                          {visibleChunks.map((ch) => (
                            <div
                              key={ch.id}
                              className="rounded-[14px] border border-[var(--border-subtle)] bg-[var(--surface-elevated)] shadow-[var(--shadow-xs)] overflow-hidden"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/55 px-4 py-2 text-[11px] text-[var(--text-tertiary)]">
                                <span className="font-mono">
                                  Chunk #{ch.chunk_index + 1} · Page {ch.page_number ?? "—"} · ~{ch.token_estimate} tok
                                </span>
                                <div className="flex items-center gap-1.5">
                                  <Badge tone="neutral">{ch.chunk_type}</Badge>
                                  {ch.is_embedded ? (
                                    <Badge tone="teal">Embedded</Badge>
                                  ) : (
                                    <Badge tone="neutral">FTS5</Badge>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() => copySnippet(`chunk-${ch.id}`, ch.content)}
                                    className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--surface-elevated)] px-2 py-0.5 text-[10.5px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-hover)] cursor-pointer"
                                  >
                                    {copiedId === `chunk-${ch.id}` ? (
                                      <>
                                        <Check className="h-3 w-3 text-[var(--status-success)]" /> Copied
                                      </>
                                    ) : (
                                      <>
                                        <Copy className="h-3 w-3" /> Copy
                                      </>
                                    )}
                                  </button>
                                </div>
                              </div>
                              <div className="p-4 space-y-2">
                                {ch.section_title && (
                                  <p className="text-xs font-semibold text-[var(--text-primary)]">
                                    {ch.section_title}
                                  </p>
                                )}
                                {renderMode === "raw" ? (
                                  <pre className="whitespace-pre-wrap break-words font-mono text-[12px] leading-relaxed text-[var(--text-secondary)]">
                                    {ch.content}
                                  </pre>
                                ) : (
                                  <AcademicMarkdown
                                    content={ch.content}
                                    className="text-[13.5px] leading-[1.7]"
                                  />
                                )}
                              </div>
                            </div>
                          ))}
                        </>
                      );
                    })()}
                  </div>
                ))}

              {inspectorTab === "assets" &&
                (docAssets.length === 0 ? (
                  <p className="text-xs text-[var(--text-tertiary)]">No extracted visual assets.</p>
                ) : (
                  <div className="grid sm:grid-cols-2 gap-3">
                    {docAssets.map((a) => (
                      <div
                        key={a.id}
                        className="rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--surface-elevated)] overflow-hidden"
                      >
                        <img
                          src={a.url}
                          alt={a.caption || a.asset_type}
                          className="h-44 w-full object-contain bg-white p-2"
                        />
                        <div className="px-3 py-2 border-t border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]">
                          <p className="truncate font-medium">{a.caption || a.asset_type}</p>
                          <p className="text-[var(--text-tertiary)]">
                            Page {a.page_number ?? "—"} {a.width && a.height ? `· ${a.width}×${a.height}` : ""}
                          </p>
                        </div>
                      </div>
                    ))}
                  </div>
                ))}
            </div>
          </div>
        )}
      </Drawer>

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && deleteMut.mutate(deleteTarget.id)}
        title="Delete document?"
        description={`"${deleteTarget?.original_filename}" and all extracted pages, chunks, FTS5 entries, and vectors will be removed permanently.`}
        loading={deleteMut.isPending}
      />
    </div>
  );
}
