import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  CheckCircle2,
  ChevronDown,
  Database,
  Download,
  HardDrive,
  Image as ImageIcon,
  KeyRound,
  Loader2,
  MessageSquareText,
  Plus,
  RefreshCw,
  ShieldAlert,
  Sliders,
  Square,
  Trash2,
  Zap,
} from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Input, Label, Select, Textarea } from "@/components/ui/FormControls";
import { ConfirmDialog, Modal } from "@/components/ui/Overlay";
import { Badge, Skeleton } from "@/components/ui/Primitives";
import { api, streamSSE } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type {
  AIProvider,
  BackupItem,
  ProviderRoutingSummary,
  ProviderTestResult,
  ProviderType,
  SettingsResponse,
  StorageStats,
} from "@/types/api";
import { formatBytes, formatRelativeDate } from "@/utils/format";

type SettingsTab = "general" | "providers" | "storage" | "academic";

const PROVIDER_PRESETS: Record<
  ProviderType,
  {
    name: string;
    base_url: string;
    is_local: boolean;
    chat_hint: string;
    emb_hint: string;
    note: string;
  }
> = {
  local_fastembed: {
    name: "Local Offline Embeddings",
    base_url: "local://fastembed",
    is_local: true,
    chat_hint: "",
    emb_hint: "intfloat/multilingual-e5-small",
    note: "Built-in 100% offline Multilingual E5 Small ONNX embeddings (384-dim, 100+ languages) via FastEmbed — no API key, no cloud uploads.",
  },
  openai: {
    name: "OpenAI",
    base_url: "https://api.openai.com/v1",
    is_local: false,
    chat_hint: "gpt-4o-mini",
    emb_hint: "text-embedding-3-small",
    note: "Official OpenAI API — supports chat, vision, and embeddings.",
  },
  anthropic: {
    name: "Anthropic (Claude)",
    base_url: "https://api.anthropic.com/v1",
    is_local: false,
    chat_hint: "claude-sonnet-4-20250514",
    emb_hint: "",
    note: "Uses Anthropic's OpenAI-compatible endpoint (chat/vision; pair with another provider for embeddings).",
  },
  gemini: {
    name: "Google Gemini",
    base_url: "https://generativelanguage.googleapis.com/v1beta/openai",
    is_local: false,
    chat_hint: "gemini-2.5-flash",
    emb_hint: "text-embedding-004",
    note: "Google AI Studio OpenAI-compatible endpoint — supports chat, vision, and embeddings.",
  },
  groq: {
    name: "Groq",
    base_url: "https://api.groq.com/openai/v1",
    is_local: false,
    chat_hint: "llama-3.3-70b-versatile",
    emb_hint: "",
    note: "Ultra-fast inference for open models (chat only; no native embeddings).",
  },
  openrouter: {
    name: "OpenRouter",
    base_url: "https://openrouter.ai/api/v1",
    is_local: false,
    chat_hint: "openai/gpt-4o-mini",
    emb_hint: "openai/text-embedding-3-small",
    note: "One API key for OpenAI, Claude, Gemini, Llama, DeepSeek, and more.",
  },
  deepseek: {
    name: "DeepSeek",
    base_url: "https://api.deepseek.com/v1",
    is_local: false,
    chat_hint: "deepseek-chat",
    emb_hint: "",
    note: "Official DeepSeek API (DeepSeek-V3 / R1 reasoning models).",
  },
  mistral: {
    name: "Mistral AI",
    base_url: "https://api.mistral.ai/v1",
    is_local: false,
    chat_hint: "mistral-small-latest",
    emb_hint: "mistral-embed",
    note: "Official Mistral API — supports chat and embeddings.",
  },
  nvidia_nim: {
    name: "NVIDIA NIM",
    base_url: "https://integrate.api.nvidia.com/v1",
    is_local: false,
    chat_hint: "meta/llama-3.3-70b-instruct",
    emb_hint: "nvidia/nv-embedqa-e5-v5",
    note: "NVIDIA hosted inference microservices — supports chat and embeddings.",
  },
  ollama: {
    name: "Ollama (Local)",
    base_url: "http://127.0.0.1:11434/v1",
    is_local: true,
    chat_hint: "llama3.2",
    emb_hint: "nomic-embed-text",
    note: "100% offline local models on your PC — no API key needed.",
  },
  lm_studio: {
    name: "LM Studio (Local)",
    base_url: "http://127.0.0.1:1234/v1",
    is_local: true,
    chat_hint: "loaded-local-model",
    emb_hint: "text-embedding-nomic-embed-text-v1.5",
    note: "100% offline local GGUF server — no API key needed.",
  },
  openai_compatible: {
    name: "Custom OpenAI-Compatible",
    base_url: "https://api.openai.com/v1",
    is_local: false,
    chat_hint: "model-name",
    emb_hint: "embedding-model-name",
    note: "Any compatible endpoint (vLLM, Together, Fireworks, Perplexity, Azure gateway, etc.).",
  },
};

function MiniOSPreview({ mode }: { mode: "light" | "dark" }) {
  const isDark = mode === "dark";
  return (
    <div
      className={`h-24 w-full rounded-[12px] border p-2.5 flex flex-col gap-2 overflow-hidden relative ${
        isDark
          ? "bg-gradient-to-br from-[#0b1328] via-[#070a11] to-[#081a1c] border-white/12"
          : "bg-gradient-to-br from-[#e7effb] via-[#f3f5f9] to-[#e4f3f1] border-black/8"
      }`}
    >
      {/* Mini floating liquid glass top bar */}
      <div
        className={`mx-auto flex h-4.5 w-[82%] items-center justify-between rounded-full px-2 ${
          isDark
            ? "bg-white/10 border border-white/20 backdrop-blur-md"
            : "bg-white/75 border border-white shadow-sm backdrop-blur-md"
        }`}
      >
        <div className={`h-2 w-2 rounded-full ${isDark ? "bg-sky-400" : "bg-[#1d4ed8]"}`} />
        <div className="flex items-center gap-1">
          <div className={`h-1.5 w-4 rounded-full ${isDark ? "bg-white/40" : "bg-slate-400/50"}`} />
          <div className={`h-1.5 w-3 rounded-full ${isDark ? "bg-white/20" : "bg-slate-300/70"}`} />
          <div className={`h-1.5 w-3 rounded-full ${isDark ? "bg-white/20" : "bg-slate-300/70"}`} />
        </div>
        <div className={`h-2 w-4 rounded-full ${isDark ? "bg-white/85" : "bg-[#0f172a]"}`} />
      </div>
      {/* Mini spacious content */}
      <div className="grid grid-cols-2 gap-1.5 flex-1">
        <div
          className={`rounded-[7px] p-1.5 space-y-1 ${
            isDark ? "bg-[#121929]/90 border border-white/10" : "bg-white/90 border border-black/6 shadow-sm"
          }`}
        >
          <div className="h-1 w-6 rounded-full bg-[#3b82f6]/80" />
          <div className={`h-1.5 w-full rounded-full ${isDark ? "bg-white/25" : "bg-slate-300/80"}`} />
        </div>
        <div
          className={`rounded-[7px] p-1.5 space-y-1 ${
            isDark ? "bg-[#121929]/90 border border-white/10" : "bg-white/90 border border-black/6 shadow-sm"
          }`}
        >
          <div className="h-1 w-5 rounded-full bg-[#2dd4bf]/80" />
          <div className={`h-1.5 w-3/4 rounded-full ${isDark ? "bg-white/25" : "bg-slate-300/80"}`} />
        </div>
      </div>
    </div>
  );
}

function ModelDropdownInput({
  value,
  onChange,
  options,
  placeholder,
  loading,
  onRequestFetch,
}: {
  value: string;
  onChange: (val: string) => void;
  options: string[];
  placeholder: string;
  loading?: boolean;
  onRequestFetch?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{
    top?: number;
    bottom?: number;
    left: number;
    width: number;
    maxHeight: number;
  } | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const filtered = useMemo(() => {
    const q = value.trim().toLowerCase();
    if (!q) return options.slice(0, 120);
    return options.filter((m) => m.toLowerCase().includes(q)).slice(0, 120);
  }, [options, value]);

  const placeMenu = useCallback(() => {
    const rect = wrapRef.current?.getBoundingClientRect();
    if (!rect) return;
    const spaceBelow = window.innerHeight - rect.bottom - 14;
    const spaceAbove = rect.top - 14;
    const flipUp = spaceBelow < 180 && spaceAbove > spaceBelow;
    const width = Math.min(window.innerWidth - 16, Math.max(rect.width, 280));
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
    const maxHeight = Math.max(120, Math.min(240, flipUp ? spaceAbove : spaceBelow));
    setCoords(
      flipUp
        ? { bottom: window.innerHeight - rect.top + 6, left, width, maxHeight }
        : { top: rect.bottom + 6, left, width, maxHeight }
    );
  }, []);

  useEffect(() => {
    if (!open) return;
    placeMenu();
    const onDocClick = (e: MouseEvent) => {
      const t = e.target as Node;
      if (wrapRef.current && !wrapRef.current.contains(t) && (!menuRef.current || !menuRef.current.contains(t))) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        setOpen(false);
      }
    };
    const onScroll = (e: Event) => {
      if (menuRef.current && e.target instanceof Node && menuRef.current.contains(e.target)) return;
      placeMenu();
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey, true);
    window.addEventListener("resize", placeMenu);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey, true);
      window.removeEventListener("resize", placeMenu);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [open, placeMenu]);

  return (
    <div ref={wrapRef} className="relative">
      <div className="relative flex items-center">
        <Input
          value={value}
          onChange={(e) => {
            onChange(e.target.value);
            if (options.length > 0 && !open) setOpen(true);
          }}
          onFocus={() => {
            if (options.length > 0) setOpen(true);
          }}
          placeholder={placeholder}
          className="pr-8"
        />
        <button
          type="button"
          tabIndex={-1}
          onClick={() => {
            if (options.length > 0) {
              setOpen((o) => !o);
            } else {
              onRequestFetch?.();
            }
          }}
          aria-label="Show models"
          title={options.length > 0 ? "Show loaded models" : "Load models"}
          className="absolute right-2 text-[var(--text-tertiary)] hover:text-[var(--text-primary)] cursor-pointer"
        >
          {loading ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5" />
          )}
        </button>
      </div>
      {open &&
        coords &&
        options.length > 0 &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            ref={menuRef}
            style={{
              position: "fixed",
              ...(coords.top !== undefined ? { top: coords.top } : { bottom: coords.bottom }),
              left: coords.left,
              width: coords.width,
              maxHeight: coords.maxHeight,
              zIndex: 95,
            }}
            className="overflow-y-auto rounded-[12px] border border-[var(--border-default)] bg-[var(--surface-panel)] p-1 shadow-[var(--shadow-lg)] backdrop-blur-xl"
          >
            {filtered.length === 0 ? (
              <p className="px-2.5 py-2 text-[11px] text-[var(--text-tertiary)]">
                No matching model IDs — keep typing to use a custom model.
              </p>
            ) : (
              filtered.map((m) => (
                <button
                  key={m}
                  type="button"
                  onMouseDown={(e) => {
                    e.preventDefault();
                    onChange(m);
                    setOpen(false);
                  }}
                  className={`w-full text-left truncate rounded-[8px] px-2.5 py-1.5 font-mono text-[11px] cursor-pointer transition-colors ${
                    value === m
                      ? "bg-[var(--accent-primary-soft)] text-[var(--accent-primary)] font-semibold"
                      : "text-[var(--text-primary)] hover:bg-[var(--surface-hover)]"
                  }`}
                >
                  {m}
                </button>
              ))
            )}
          </div>,
          document.body
        )}
    </div>
  );
}

export function SettingsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const { theme, setTheme, pushToast, setActiveTask } = useAppStore();

  const initialTab = (searchParams.get("tab") as SettingsTab) || "general";
  const [tab, setTab] = useState<SettingsTab>(initialTab);

  const [providerModalOpen, setProviderModalOpen] = useState(false);
  const [editingProvider, setEditingProvider] = useState<AIProvider | null>(null);
  const [deleteProvider, setDeleteProvider] = useState<AIProvider | null>(null);
  const [deleteBackupTarget, setDeleteBackupTarget] = useState<BackupItem | null>(null);
  const [deleteAllOpen, setDeleteAllOpen] = useState(false);
  const [deleteAllConfirmText, setDeleteAllConfirmText] = useState("");
  const [keepProvidersOnReset, setKeepProvidersOnReset] = useState(true);
  const [fetchedModels, setFetchedModels] = useState<string[]>([]);
  const [fetchingModels, setFetchingModels] = useState(false);
  const [fetchModelsError, setFetchModelsError] = useState<string | null>(null);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, ProviderTestResult>>({});

  const [pForm, setPForm] = useState({
    name: "OpenRouter",
    provider_type: "openrouter" as ProviderType,
    base_url: "https://openrouter.ai/api/v1",
    api_key: "",
    chat_model: "",
    image_model: "",
    embedding_model: "",
    temperature: "0.3",
    max_tokens: "2048",
    is_default_chat: true,
    is_default_image: false,
    is_default_embedding: false,
  });

  useEffect(() => {
    const t = searchParams.get("tab") as SettingsTab | null;
    if (t && ["general", "providers", "storage", "academic"].includes(t)) setTab(t);
  }, [searchParams]);

  const switchTab = (next: SettingsTab) => {
    setTab(next);
    setSearchParams({ tab: next }, { replace: true });
  };

  const { data: settingsData, isLoading: loadingSettings } = useQuery({
    queryKey: ["settings"],
    queryFn: () => api.get<SettingsResponse>("/settings"),
  });

  const { data: providers = [] } = useQuery({
    queryKey: ["providers"],
    queryFn: () => api.get<AIProvider[]>("/providers"),
  });

  const { data: routing } = useQuery({
    queryKey: ["provider-routing"],
    queryFn: () => api.get<ProviderRoutingSummary>("/providers/routing"),
    enabled: tab === "providers",
  });

  const { data: storageStats } = useQuery({
    queryKey: ["storage-stats"],
    queryFn: () => api.get<StorageStats>("/storage/stats"),
    enabled: tab === "storage",
  });

  const { data: backups = [] } = useQuery({
    queryKey: ["backups"],
    queryFn: () => api.get<BackupItem[]>("/storage/backups"),
    enabled: tab === "storage",
  });

  const [basePromptDraft, setBasePromptDraft] = useState("");
  const [profileDraft, setProfileDraft] = useState({
    display_name: "Student",
    preferred_language: "English",
    secondary_language: "",
    explanation_complexity: "intermediate",
    learning_pace: "balanced",
    teaching_style: "step_by_step",
    exam_orientation: "balanced",
  });

  useEffect(() => {
    if (settingsData) {
      setBasePromptDraft(settingsData.general.base_system_prompt);
      setProfileDraft({
        display_name: settingsData.learner_profile.display_name,
        preferred_language: settingsData.learner_profile.preferred_language,
        secondary_language: settingsData.learner_profile.secondary_language || "",
        explanation_complexity: settingsData.learner_profile.explanation_complexity,
        learning_pace: settingsData.learner_profile.learning_pace,
        teaching_style: settingsData.learner_profile.teaching_style,
        exam_orientation: settingsData.learner_profile.exam_orientation,
      });
    }
  }, [settingsData]);

  const saveSettingsMut = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.patch<SettingsResponse>("/settings", payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["settings"] });
      pushToast({ title: "Settings saved", variant: "success" });
    },
  });

  const saveProviderMut = useMutation({
    mutationFn: () => {
      const payload: Record<string, unknown> = {
        name: pForm.name.trim(),
        provider_type: pForm.provider_type,
        base_url: pForm.base_url.trim(),
        chat_model: pForm.chat_model.trim() || null,
        image_model: pForm.image_model.trim() || null,
        embedding_model: pForm.embedding_model.trim() || null,
        temperature: 0.3,
        max_tokens: 0, // 0 = model default / full capacity (never artificially truncated)
        timeout_seconds: 300, // 5-minute window for Vision & large math pages
        is_local: PROVIDER_PRESETS[pForm.provider_type].is_local,
      };
      if (pForm.api_key.trim()) payload.api_key = pForm.api_key.trim();
      if (!editingProvider) {
        payload.is_default_chat = pForm.is_default_chat;
        payload.is_default_image = pForm.is_default_image;
        payload.is_default_embedding = pForm.is_default_embedding;
        return api.post("/providers", payload);
      }
      return api.patch(`/providers/${editingProvider.id}`, payload);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["providers"] });
      queryClient.invalidateQueries({ queryKey: ["provider-routing"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      setProviderModalOpen(false);
      setEditingProvider(null);
      pushToast({ title: editingProvider ? "Provider updated" : "Provider added", variant: "success" });
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not save provider", description: err.message, variant: "error" });
    },
  });

  const setDefaultMut = useMutation({
    mutationFn: ({ id, role }: { id: string; role: "chat" | "image" | "embedding" }) =>
      api.post(`/providers/${id}/set-default`, { role }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["providers"] });
      queryClient.invalidateQueries({ queryKey: ["provider-routing"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      pushToast({ title: "Active slot updated", variant: "success" });
    },
    onError: (err: Error) => {
      pushToast({ title: "Failed", description: err.message, variant: "error" });
    },
  });

  const setFallbackMut = useMutation({
    mutationFn: ({ role, provider_id }: { role: "chat" | "image" | "embedding"; provider_id: string | null }) =>
      api.post("/providers/fallback", { role, provider_id }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["provider-routing"] });
      pushToast({ title: "Fallback provider updated", variant: "success" });
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not set fallback", description: err.message, variant: "error" });
    },
  });

  const deleteProviderMut = useMutation({
    mutationFn: (id: string) => api.delete(`/providers/${id}`),
    onSuccess: () => {
      setDeleteProvider(null);
      queryClient.invalidateQueries({ queryKey: ["providers"] });
      queryClient.invalidateQueries({ queryKey: ["provider-routing"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });

  const handleTestProvider = async (id: string) => {
    setTestingId(id);
    try {
      const res = await api.post<ProviderTestResult>(`/providers/${id}/test`);
      setTestResults((prev) => ({ ...prev, [id]: res }));
      queryClient.invalidateQueries({ queryKey: ["providers"] });
      pushToast({
        title: res.ok ? "Connection verified" : "Connection check failed",
        description: res.message,
        variant: res.ok ? "success" : "error",
      });
    } finally {
      setTestingId(null);
    }
  };

  const backupMut = useMutation({
    mutationFn: () => {
      setActiveTask({
        id: "backup",
        kind: "backup",
        title: "Creating local backup",
        stageKey: "zipping",
        stageMessage: "Packing your subjects, chats, and uploaded files into a ZIP…",
        progress: 45,
      });
      return api.post<BackupItem>("/storage/backup");
    },
    onSuccess: (b) => {
      setActiveTask({
        id: "backup",
        kind: "backup",
        title: "Backup ready",
        filename: b.filename,
        stageKey: "completed",
        stageMessage: `Saved safely (${formatBytes(b.size_bytes)})`,
        progress: 100,
        done: true,
      });
      queryClient.invalidateQueries({ queryKey: ["backups"] });
      queryClient.invalidateQueries({ queryKey: ["storage-stats"] });
      pushToast({ title: "Local backup created", description: b.filename, variant: "success" });
    },
    onError: (err: Error) => {
      setActiveTask({
        id: "backup",
        kind: "backup",
        title: "Backup failed",
        stageKey: "zipping",
        stageMessage: "Could not create backup ZIP",
        progress: 0,
        error: err.message,
      });
    },
  });

  const integrityMut = useMutation({
    mutationFn: () =>
      api.post<{ ok: boolean; integrity_check: string; foreign_key_issues: number }>(
        "/storage/integrity-check"
      ),
    onSuccess: (res) => {
      pushToast({
        title: res.ok ? "Database healthy" : "Integrity issue detected",
        description: `PRAGMA integrity_check: ${res.integrity_check} (${res.foreign_key_issues} FK issues)`,
        variant: res.ok ? "success" : "warning",
      });
    },
  });

  const reindexMut = useMutation({
    mutationFn: (mode: "embed_only" | "reprocess") =>
      api.post<{ queued_documents: number }>(`/storage/reindex?mode=${mode}`),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      pushToast({
        title: "Reindexing queued",
        description: `${res.queued_documents} document(s) queued.`,
        variant: "info",
      });
    },
  });

  const [embModalOpen, setEmbModalOpen] = useState(false);
  const [embRunning, setEmbRunning] = useState(false);
  const [embStage, setEmbStage] = useState<"checking" | "installing_pkg" | "downloading_model" | "activating" | "done" | "error">("checking");
  const [embPercent, setEmbPercent] = useState(0);
  const [embDownloadedMb, setEmbDownloadedMb] = useState(0);
  const [embTotalMb, setEmbTotalMb] = useState(118);
  const [embMessage, setEmbMessage] = useState("Preparing offline embeddings setup…");
  const [embLogs, setEmbLogs] = useState<string[]>([]);
  const [embError, setEmbError] = useState<string | null>(null);
  const [embSummary, setEmbSummary] = useState<{ model: string; dimension: number; is_default?: boolean } | null>(null);

  const startOfflineEmbeddingsInstall = async () => {
    setEmbModalOpen(true);
    setEmbRunning(true);
    setEmbStage("checking");
    setEmbPercent(5);
    setEmbDownloadedMb(0);
    setEmbTotalMb(118);
    setEmbMessage("Checking Python environment for fastembed…");
    setEmbLogs([]);
    setEmbError(null);
    setEmbSummary(null);

    try {
      await streamSSE("/providers/local-embeddings/install-and-download", undefined, {
        onEvent: (evt, payload) => {
          if (evt === "progress") {
            const st = String(payload.stage || "checking") as typeof embStage;
            setEmbStage(st);
            if (typeof payload.percent === "number") setEmbPercent(payload.percent);
            if (typeof payload.downloaded_mb === "number") setEmbDownloadedMb(payload.downloaded_mb);
            if (typeof payload.total_mb === "number") setEmbTotalMb(payload.total_mb);
            if (payload.message) setEmbMessage(String(payload.message));
          } else if (evt === "log" && payload.line) {
            setEmbLogs((prev) => [...prev.slice(-24), String(payload.line)]);
          } else if (evt === "done") {
            setEmbStage("done");
            setEmbPercent(100);
            if (typeof payload.downloaded_mb === "number") setEmbDownloadedMb(payload.downloaded_mb);
            setEmbMessage("Offline embeddings are downloaded, verified, and ready!");
            setEmbSummary({
              model: String(payload.model || "intfloat/multilingual-e5-small"),
              dimension: Number(payload.dimension || 384),
              is_default: Boolean(payload.is_default),
            });
            queryClient.invalidateQueries({ queryKey: ["providers"] });
            queryClient.invalidateQueries({ queryKey: ["provider-routing"] });
            queryClient.invalidateQueries({ queryKey: ["storage-stats"] });
            queryClient.invalidateQueries({ queryKey: ["dashboard"] });
            pushToast({
              title: "Offline embeddings ready",
              description: `${String(payload.model || "multilingual-e5-small")} (${Number(payload.dimension || 384)}-dim) active locally.`,
              variant: "success",
            });
          } else if (evt === "error") {
            setEmbStage("error");
            const msg = String(payload.message || "Failed to install offline embeddings.");
            setEmbError(msg);
            setEmbMessage("Setup could not complete");
          }
        },
      });
    } catch (err) {
      setEmbStage("error");
      setEmbError(err instanceof Error ? err.message : String(err));
      setEmbMessage("Connection lost while setting up offline embeddings");
    } finally {
      setEmbRunning(false);
    }
  };

  const stopAllMut = useMutation({
    mutationFn: () =>
      api.post<{
        ok: boolean;
        cancelled_jobs: number;
        drained_queue: number;
        stopped_active: number;
      }>("/processing/stop-all"),
    onSuccess: (res) => {
      setActiveTask(null);
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      queryClient.invalidateQueries({ queryKey: ["storage-stats"] });
      const total = Math.max(res.cancelled_jobs, res.drained_queue + res.stopped_active);
      pushToast({
        title: total > 0 ? "All processes stopped" : "No running processes",
        description:
          total > 0
            ? `Stopped ${res.cancelled_jobs} job(s) (${res.stopped_active} active, ${res.drained_queue} queued).`
            : "The background processing queue is already idle.",
        variant: total > 0 ? "success" : "info",
      });
    },
    onError: (err: Error) => {
      pushToast({
        title: "Could not stop processes",
        description: err.message,
        variant: "error",
      });
    },
  });

  const deleteBackupMut = useMutation({
    mutationFn: (filename: string) =>
      api.delete(`/storage/backups/${encodeURIComponent(filename)}`),
    onSuccess: () => {
      setDeleteBackupTarget(null);
      queryClient.invalidateQueries({ queryKey: ["backups"] });
      queryClient.invalidateQueries({ queryKey: ["storage-stats"] });
      pushToast({ title: "Backup deleted", variant: "success" });
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not delete backup", description: err.message, variant: "error" });
    },
  });

  const deleteAllDataMut = useMutation({
    mutationFn: () =>
      api.post("/storage/delete-all", { keep_providers: keepProvidersOnReset }),
    onSuccess: () => {
      setDeleteAllOpen(false);
      setDeleteAllConfirmText("");
      queryClient.clear();
      queryClient.invalidateQueries();
      pushToast({
        title: "All ScoreOS data deleted",
        description: keepProvidersOnReset
          ? "Saved AI provider keys were kept."
          : "All data and provider keys were wiped.",
        variant: "success",
      });
    },
    onError: (err: Error) => {
      pushToast({ title: "Could not wipe data", description: err.message, variant: "error" });
    },
  });

  const fetchSeqRef = useRef(0);
  const fetchModels = useCallback(
    async (opts?: { silent?: boolean }) => {
      if (pForm.provider_type === "local_fastembed") {
        setFetchedModels(["intfloat/multilingual-e5-small"]);
        setFetchModelsError(null);
        return;
      }
      if (!pForm.base_url.trim()) {
        if (!opts?.silent) {
          setFetchModelsError("Enter an API Base URL first.");
        }
        return;
      }
      const isLocal = PROVIDER_PRESETS[pForm.provider_type].is_local;
      if (!isLocal && !pForm.api_key.trim() && !editingProvider?.has_api_key) {
        if (!opts?.silent) {
          setFetchModelsError("Enter your API key first to load available models.");
        }
        return;
      }

      const seq = ++fetchSeqRef.current;
      setFetchingModels(true);
      setFetchModelsError(null);
      try {
        const res = await api.post<{ models: string[]; error?: string | null }>(
          "/providers/fetch-models",
          {
            base_url: pForm.base_url.trim(),
            api_key: pForm.api_key.trim() || undefined,
            provider_type: pForm.provider_type,
            provider_id: editingProvider?.id || undefined,
          }
        );
        if (seq !== fetchSeqRef.current) return;
        setFetchedModels(res.models || []);
        if (res.error) {
          setFetchModelsError(res.error);
          if (!opts?.silent) {
            pushToast({ title: "Could not fetch models", description: res.error, variant: "warning" });
          }
        }
      } catch (err) {
        if (seq !== fetchSeqRef.current) return;
        const msg = err instanceof Error ? err.message : String(err);
        setFetchModelsError(msg);
      } finally {
        if (seq === fetchSeqRef.current) {
          setFetchingModels(false);
        }
      }
    },
    [pForm.provider_type, pForm.base_url, pForm.api_key, editingProvider?.id, editingProvider?.has_api_key, pushToast]
  );

  // Automatically fetch all models into dropdowns when API key is pasted (or editing saved provider / local server)
  useEffect(() => {
    if (!providerModalOpen) {
      setFetchedModels([]);
      setFetchModelsError(null);
      return;
    }
    const isLocal = PROVIDER_PRESETS[pForm.provider_type].is_local;
    const ready =
      pForm.provider_type === "local_fastembed" ||
      isLocal ||
      pForm.api_key.trim().length >= 8 ||
      !!editingProvider?.has_api_key;
    if (!ready) return;
    const timer = window.setTimeout(() => {
      fetchModels({ silent: true });
    }, 650);
    return () => window.clearTimeout(timer);
  }, [providerModalOpen, pForm.provider_type, pForm.base_url, pForm.api_key, editingProvider?.id, editingProvider?.has_api_key, fetchModels]);

  const openAddProvider = () => {
    setEditingProvider(null);
    setPForm({
      name: "OpenRouter",
      provider_type: "openrouter",
      base_url: "https://openrouter.ai/api/v1",
      api_key: "",
      chat_model: "",
      image_model: "",
      embedding_model: "",
      temperature: "0.3",
      max_tokens: "2048",
      is_default_chat: providers.length === 0,
      is_default_image: false,
      is_default_embedding: false,
    });
    setProviderModalOpen(true);
  };

  const openEditProvider = (p: AIProvider) => {
    setEditingProvider(p);
    setPForm({
      name: p.name,
      provider_type: p.provider_type,
      base_url: p.base_url,
      api_key: "",
      chat_model: p.chat_model || "",
      image_model: p.image_model || "",
      embedding_model: p.embedding_model || "",
      temperature: String(p.temperature),
      max_tokens: String(p.max_tokens),
      is_default_chat: p.is_default_chat,
      is_default_image: p.is_default_image,
      is_default_embedding: p.is_default_embedding,
    });
    setProviderModalOpen(true);
  };

  if (loadingSettings) {
    return (
      <div className="mx-auto max-w-[1180px] px-6 sm:px-8 py-7 space-y-4">
        <Skeleton className="h-12 w-56" />
        <Skeleton className="h-72 w-full" />
      </div>
    );
  }

  const tabs: { id: SettingsTab; label: string; desc: string; icon: React.FC<{ className?: string }> }[] = [
    { id: "general", label: "General", desc: "Theme & prompt", icon: Sliders },
    { id: "providers", label: "AI Providers", desc: "Models & keys", icon: KeyRound },
    { id: "storage", label: "Storage", desc: "Local DB & backups", icon: HardDrive },
    { id: "academic", label: "Preferences", desc: "Language & pace", icon: Database },
  ];

  return (
    <div className="mx-auto max-w-[1180px] px-6 sm:px-8 py-7">
      <div className="mb-6">
        <p className="font-mono text-[10px] uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
          System Preferences
        </p>
        <h2 className="mt-1 font-[var(--font-display)] text-[26px] font-semibold tracking-[-0.03em] text-[var(--text-primary)]">
          Settings
        </h2>
      </div>

      {/* macOS System Settings Split Layout */}
      <div className="grid lg:grid-cols-12 gap-6 items-start">
        <aside className="lg:col-span-3 flex lg:flex-col gap-1 overflow-x-auto pb-1 lg:pb-0">
          {tabs.map((t) => {
            const Icon = t.icon;
            const active = tab === t.id;
            return (
              <button
                key={t.id}
                onClick={() => switchTab(t.id)}
                className={`flex items-center gap-3 rounded-[var(--radius-sm)] px-3 py-2.5 text-left transition-all cursor-pointer shrink-0 lg:w-full ${
                  active
                    ? "surface-panel text-[var(--text-primary)]"
                    : "text-[var(--text-secondary)] hover:bg-[var(--surface-subtle)]/70 hover:text-[var(--text-primary)] border border-transparent"
                }`}
              >
                <Icon
                  className={`h-4 w-4 shrink-0 ${
                    active ? "text-[var(--accent-primary)]" : "text-[var(--text-tertiary)]"
                  }`}
                />
                <div className="min-w-0">
                  <p className="text-[12.5px] font-medium leading-tight">{t.label}</p>
                  <p className="hidden lg:block text-[10.5px] text-[var(--text-tertiary)] mt-0.5">
                    {t.desc}
                  </p>
                </div>
              </button>
            );
          })}
        </aside>

        <div className="lg:col-span-9 space-y-5 min-w-0">
          {tab === "general" && (
            <>
              <div className="surface-panel rounded-[var(--radius-md)] p-5 space-y-4">
                <div>
                  <h3 className="text-[14px] font-semibold">Studio Theme</h3>
                  <p className="text-[12px] text-[var(--text-secondary)]">
                    Choose the material finish of your ScoreOS desktop shell.
                  </p>
                </div>
                <div className="grid sm:grid-cols-2 gap-3.5">
                  {(["light", "dark"] as const).map((mode) => (
                    <button
                      key={mode}
                      onClick={() => {
                        setTheme(mode);
                        saveSettingsMut.mutate({ general: { theme: mode } });
                      }}
                      className={`rounded-[var(--radius-md)] border p-3 text-left cursor-pointer transition-all space-y-3 ${
                        theme === mode
                          ? "border-[var(--text-primary)] bg-[var(--surface-elevated)] shadow-[var(--shadow-sm)]"
                          : "border-[var(--border-subtle)] bg-[var(--surface-subtle)]/40 hover:border-[var(--border-default)]"
                      }`}
                    >
                      <MiniOSPreview mode={mode} />
                      <div className="flex items-center justify-between px-0.5">
                        <div>
                          <p className="text-[12.5px] font-semibold capitalize text-[var(--text-primary)]">
                            {mode === "light" ? "Porcelain Glass" : "Midnight Sapphire"}
                          </p>
                          <p className="text-[11px] text-[var(--text-tertiary)]">
                            {mode === "light" ? "Crisp alabaster & ultramarine rim" : "Deep slate & frosted refraction"}
                          </p>
                        </div>
                        <span
                          className={`h-4 w-4 rounded-full border flex items-center justify-center ${
                            theme === mode
                              ? "border-[var(--text-primary)] bg-[var(--text-primary)]"
                              : "border-[var(--border-strong)]"
                          }`}
                        >
                          {theme === mode && (
                            <span className="h-1.5 w-1.5 rounded-full bg-[var(--text-inverse)]" />
                          )}
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              </div>

              <div className="surface-panel rounded-[var(--radius-md)] p-5 space-y-3">
                <div>
                  <h3 className="text-[14px] font-semibold">Base System Prompt</h3>
                  <p className="text-[12px] text-[var(--text-secondary)]">
                    Prepended to every grounded study session before learner preferences and retrieved excerpts.
                  </p>
                </div>
                <Textarea
                  rows={5}
                  value={basePromptDraft}
                  onChange={(e) => setBasePromptDraft(e.target.value)}
                />
                <div className="flex justify-end">
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => saveSettingsMut.mutate({ general: { base_system_prompt: basePromptDraft } })}
                  >
                    Save Prompt
                  </Button>
                </div>
              </div>

              <div className="surface-panel rounded-[var(--radius-md)] p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div>
                  <h3 className="text-[13.5px] font-semibold">Background Processes</h3>
                  <p className="text-[12px] text-[var(--text-secondary)]">
                    Immediately cancel any running or queued PDF Vision extraction, chunking, or embedding jobs. Saved pages are preserved.
                  </p>
                </div>
                <Button
                  variant="secondary"
                  size="sm"
                  className="border-[var(--status-error)]/40 text-[var(--status-error)] hover:bg-[var(--status-error-soft)] shrink-0"
                  disabled={stopAllMut.isPending}
                  onClick={() => stopAllMut.mutate()}
                >
                  {stopAllMut.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Square className="h-3 w-3 fill-current" />
                  )}
                  Stop All Processes
                </Button>
              </div>
            </>
          )}

          {tab === "providers" && (
            <>
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                  <h3 className="text-[15px] font-semibold">AI Providers</h3>
                  <p className="text-[12px] text-[var(--text-secondary)]">
                    Connect OpenAI, Anthropic, Gemini, Groq, OpenRouter, DeepSeek, Mistral, NVIDIA NIM, Ollama, LM Studio, or any custom OpenAI-compatible endpoint.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {routing && !routing.local_embedding_cached && (
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={embRunning}
                      onClick={() => startOfflineEmbeddingsInstall()}
                    >
                      {embRunning ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Download className="h-3.5 w-3.5" />
                      )}
                      {embRunning
                        ? "Downloading…"
                        : "Download Offline Embeddings"}
                    </Button>
                  )}
                  <Button variant="primary" size="sm" onClick={openAddProvider}>
                    <Plus className="h-3.5 w-3.5" /> Add Provider
                  </Button>
                </div>
              </div>

              {/* 3-Slot Active Pipeline Routing with User-Configurable Fallbacks */}
              {routing && (
                <div className="grid sm:grid-cols-3 gap-3">
                  {[
                    { key: "text" as const, apiRole: "chat" as const, title: "Text (Chat)", icon: MessageSquareText, slot: routing.text },
                    { key: "image" as const, apiRole: "image" as const, title: "Vision (Images & Pages)", icon: ImageIcon, slot: routing.image },
                    { key: "embedding" as const, apiRole: "embedding" as const, title: "Embeddings", icon: Database, slot: routing.embedding },
                  ].map(({ key, apiRole, title, icon: SlotIcon, slot }) => {
                    const eligibleFallbacks = providers.filter((p) => {
                      if (!p.is_enabled || p.id === slot.provider_id) return false;
                      if (apiRole === "chat") return !!p.chat_model;
                      if (apiRole === "image") return !!p.image_model;
                      return !!p.embedding_model;
                    });
                    return (
                      <div key={key} className="surface-panel rounded-[14px] p-3.5 space-y-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-[var(--text-primary)]">
                            <SlotIcon className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
                            {title}
                          </span>
                          <Badge
                            tone={
                              slot.status === "configured"
                                ? "success"
                                : slot.status === "local_fallback"
                                ? "teal"
                                : slot.status === "fallback_to_text"
                                ? "accent"
                                : "neutral"
                            }
                          >
                            {slot.status === "configured"
                              ? slot.is_local
                                ? "Local"
                                : "API"
                              : slot.status === "local_fallback"
                              ? "Local"
                              : slot.status === "fallback_to_text"
                              ? "Text"
                              : "Off"}
                          </Badge>
                        </div>
                        <div>
                          <p className="truncate text-[12px] font-medium text-[var(--text-primary)]">
                            {slot.provider_name || "Not assigned"}
                          </p>
                          <p
                            title={slot.model || undefined}
                            className="truncate font-mono text-[10.5px] text-[var(--text-tertiary)]"
                          >
                            {slot.model || "—"}
                          </p>
                        </div>
                        <div className="border-t border-[var(--border-subtle)] pt-2 space-y-1">
                          <label className="block font-mono text-[9.5px] uppercase tracking-wider text-[var(--text-tertiary)]">
                            Auto Fallback
                          </label>
                          <Select
                            aria-label={`${title} fallback provider`}
                            value={slot.fallback_provider_id || ""}
                            disabled={setFallbackMut.isPending}
                            onChange={(e) =>
                              setFallbackMut.mutate({
                                role: apiRole,
                                provider_id: e.target.value || null,
                              })
                            }
                            className="h-7 w-full text-[11px]"
                          >
                            <option value="">
                              {apiRole === "embedding" && routing.local_embedding_cached
                                ? "Local cache (default)"
                                : apiRole === "image"
                                ? "Direct text (default)"
                                : "None"}
                            </option>
                            {eligibleFallbacks.map((fp) => {
                              const fm =
                                apiRole === "chat"
                                  ? fp.chat_model
                                  : apiRole === "image"
                                  ? fp.image_model
                                  : fp.embedding_model;
                              return (
                                <option key={fp.id} value={fp.id}>
                                  {fp.name} · {fm}
                                </option>
                              );
                            })}
                          </Select>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              <div className="rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--surface-panel)] px-4 py-3 flex items-start gap-3 text-[12px] text-[var(--text-secondary)]">
                <ShieldAlert className="h-4 w-4 text-[var(--accent-primary)] shrink-0 mt-0.5" />
                <p className="leading-relaxed">
                  <strong className="text-[var(--text-primary)]">Separate task slots:</strong> Assign different providers for <strong>Text (Chat)</strong>, <strong>Vision</strong> (all pages of visual/office resources — PDF, DOCX, PPTX, XLSX, CSV, images — are converted to page images and read by your Vision model; TXT/MD extract directly as text), and <strong>Embeddings</strong> (local fallback: <code>intfloat/multilingual-e5-small</code>). API keys stay encrypted locally.
                </p>
              </div>

              {providers.length === 0 ? (
                <div className="surface-panel rounded-[var(--radius-md)] p-10 text-center space-y-3">
                  <KeyRound className="mx-auto h-6 w-6 text-[var(--text-tertiary)]" />
                  <p className="text-[13px] font-medium text-[var(--text-primary)]">No providers connected</p>
                  <p className="text-[12px] text-[var(--text-secondary)] max-w-sm mx-auto">
                    Workspace, Library, and FTS5 search work offline without a key. Add a provider to unlock AI Chat and Qdrant embeddings.
                  </p>
                  <Button variant="primary" size="sm" onClick={openAddProvider}>
                    <Plus className="h-3.5 w-3.5" /> Add First Provider
                  </Button>
                </div>
              ) : (
                <div className="space-y-3.5">
                  {providers.map((p) => {
                    const lastTest = testResults[p.id];
                    return (
                      <div key={p.id} className="surface-panel rounded-[var(--radius-md)] p-5 space-y-4">
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div className="space-y-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <h4 className="text-[14.5px] font-semibold text-[var(--text-primary)]">{p.name}</h4>
                              <Badge tone={p.is_local ? "teal" : "neutral"}>
                                {p.is_local ? "Local" : "External"}
                              </Badge>
                              {p.is_default_chat && <Badge tone="accent">Text</Badge>}
                              {p.is_default_image && <Badge tone="accent">Vision</Badge>}
                              {p.is_default_embedding && <Badge tone="teal">Embeddings</Badge>}
                              {p.last_status === "connected" && <Badge tone="success">Connected</Badge>}
                              {p.last_status === "error" && <Badge tone="error">Error</Badge>}
                            </div>
                            <p className="font-mono text-[11px] text-[var(--text-tertiary)]">{p.base_url}</p>
                          </div>

                          <div className="flex items-center gap-1.5">
                            <Button
                              variant="secondary"
                              size="sm"
                              disabled={testingId === p.id}
                              onClick={() => handleTestProvider(p.id)}
                            >
                              <Zap className="h-3.5 w-3.5" />
                              {testingId === p.id ? "Testing…" : "Test"}
                            </Button>
                            <Button variant="ghost" size="sm" onClick={() => openEditProvider(p)}>
                              Edit
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              className="text-[var(--status-error)] hover:bg-[var(--status-error-soft)]"
                              onClick={() => setDeleteProvider(p)}
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </Button>
                          </div>
                        </div>

                        <div className="grid sm:grid-cols-3 gap-3 text-[12px] pt-3 border-t border-[var(--border-subtle)]">
                          <div>
                            <p className="font-mono text-[10px] uppercase text-[var(--text-tertiary)]">Text / Chat</p>
                            <div className="mt-0.5 flex items-center gap-2">
                              <span title={p.chat_model || undefined} className="font-mono text-[11px] text-[var(--text-primary)] truncate">
                                {p.chat_model || "—"}
                              </span>
                              {p.chat_model && !p.is_default_chat && (
                                <button
                                  onClick={() => setDefaultMut.mutate({ id: p.id, role: "chat" })}
                                  className="text-[11px] text-[var(--accent-primary)] hover:underline cursor-pointer shrink-0"
                                >
                                  Use
                                </button>
                              )}
                            </div>
                          </div>
                          <div>
                            <p className="font-mono text-[10px] uppercase text-[var(--text-tertiary)]">Vision (Images &amp; Pages)</p>
                            <div className="mt-0.5 flex items-center gap-2">
                              <span title={p.image_model || undefined} className="font-mono text-[11px] text-[var(--text-primary)] truncate">
                                {p.image_model || "—"}
                              </span>
                              {p.image_model && !p.is_default_image && (
                                <button
                                  onClick={() => setDefaultMut.mutate({ id: p.id, role: "image" })}
                                  className="text-[11px] text-[var(--accent-primary)] hover:underline cursor-pointer shrink-0"
                                >
                                  Use
                                </button>
                              )}
                            </div>
                          </div>
                          <div>
                            <p className="font-mono text-[10px] uppercase text-[var(--text-tertiary)]">Embeddings</p>
                            <div className="mt-0.5 flex items-center gap-2">
                              <span title={p.embedding_model || undefined} className="font-mono text-[11px] text-[var(--text-primary)] truncate">
                                {p.embedding_model || "—"}
                              </span>
                              {p.embedding_model && !p.is_default_embedding && (
                                <button
                                  onClick={() => setDefaultMut.mutate({ id: p.id, role: "embedding" })}
                                  className="text-[11px] text-[var(--accent-secondary)] hover:underline cursor-pointer shrink-0"
                                >
                                  Use
                                </button>
                              )}
                            </div>
                          </div>
                        </div>
                        <p className="font-mono text-[10px] text-[var(--text-tertiary)]">
                          API Key: {p.has_api_key ? p.api_key_hint || "Configured" : "None"}
                        </p>

                        {(lastTest?.message || p.last_error) && (
                          <p
                            className={`font-mono text-[11px] ${
                              (lastTest ? lastTest.ok : p.last_status === "connected")
                                ? "text-[var(--status-success)]"
                                : "text-[var(--status-error)]"
                            }`}
                          >
                            {lastTest?.message || p.last_error}
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </>
          )}

          {tab === "storage" && (
            <div className="space-y-5">
              {storageStats && (
                <>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3.5">
                    {[
                      { label: "TOTAL DATA", value: formatBytes(storageStats.total_bytes) },
                      { label: "DOCUMENTS", value: formatBytes(storageStats.uploads_bytes) },
                      { label: "SQLITE DB", value: formatBytes(storageStats.database_bytes) },
                      { label: "QDRANT INDEX", value: formatBytes(storageStats.qdrant_bytes) },
                    ].map((s) => (
                      <div key={s.label} className="surface-panel rounded-[var(--radius-md)] p-4">
                        <p className="font-mono text-[9.5px] tracking-[0.08em] text-[var(--text-tertiary)]">
                          {s.label}
                        </p>
                        <p className="mt-1.5 font-[var(--font-display)] text-[20px] font-semibold leading-none tabular-nums">
                          {s.value}
                        </p>
                      </div>
                    ))}
                  </div>

                  <div className="surface-panel rounded-[var(--radius-md)] p-5 space-y-4 text-[12px]">
                    <h3 className="text-[13.5px] font-semibold">Paths & Engine Diagnostics</h3>
                    <dl className="grid sm:grid-cols-2 gap-3.5">
                      <div>
                        <dt className="font-mono text-[10px] uppercase text-[var(--text-tertiary)]">Data Directory</dt>
                        <dd className="mt-0.5 font-mono text-[11.5px] text-[var(--text-primary)] break-all">{storageStats.data_dir}</dd>
                      </div>
                      <div>
                        <dt className="font-mono text-[10px] uppercase text-[var(--text-tertiary)]">Uploads Vault</dt>
                        <dd className="mt-0.5 font-mono text-[11.5px] text-[var(--text-primary)] break-all">{storageStats.uploads_dir}</dd>
                      </div>
                      <div>
                        <dt className="font-mono text-[10px] uppercase text-[var(--text-tertiary)]">Vector Store</dt>
                        <dd className="mt-0.5 font-mono text-[11.5px] text-[var(--text-primary)]">{storageStats.vector_store_status}</dd>
                      </div>
                      <div>
                        <dt className="font-mono text-[10px] uppercase text-[var(--text-tertiary)]">Embedded Chunks</dt>
                        <dd className="mt-0.5 font-mono text-[11.5px] text-[var(--text-primary)] tabular-nums">
                          {storageStats.embedded_chunks_count} / {storageStats.chunks_count}
                        </dd>
                      </div>
                      <div>
                        <dt className="font-mono text-[10px] uppercase text-[var(--text-tertiary)]">Extraction Mode</dt>
                        <dd className="mt-0.5 font-mono text-[11.5px] text-[var(--text-primary)]">
                          Vision AI (auto text fallback)
                        </dd>
                      </div>
                      <div>
                        <dt className="font-mono text-[10px] uppercase text-[var(--text-tertiary)]">Offline Embeddings</dt>
                        <dd className="mt-0.5 font-mono text-[11.5px] text-[var(--text-primary)]">
                          {storageStats.local_embedding_cached
                            ? "cached (multilingual-e5-small)"
                            : storageStats.local_embedding_available
                            ? "installed (not downloaded)"
                            : "not installed (optional)"}
                        </dd>
                      </div>
                    </dl>

                    <div className="flex flex-wrap gap-2 pt-3 border-t border-[var(--border-subtle)]">
                      <Button variant="secondary" size="sm" onClick={() => integrityMut.mutate()}>
                        <CheckCircle2 className="h-3.5 w-3.5" /> Integrity Check
                      </Button>
                      <Button variant="secondary" size="sm" onClick={() => reindexMut.mutate("embed_only")}>
                        <RefreshCw className="h-3.5 w-3.5" /> Embed Chunks
                      </Button>
                      <Button variant="secondary" size="sm" onClick={() => reindexMut.mutate("reprocess")}>
                        <RefreshCw className="h-3.5 w-3.5" /> Reprocess All
                      </Button>
                      <Button
                        variant="secondary"
                        size="sm"
                        className="border-[var(--status-error)]/40 text-[var(--status-error)] hover:bg-[var(--status-error-soft)]"
                        disabled={stopAllMut.isPending}
                        onClick={() => stopAllMut.mutate()}
                      >
                        {stopAllMut.isPending ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Square className="h-3 w-3 fill-current" />
                        )}
                        Stop All Processes
                      </Button>
                      <Button variant="primary" size="sm" onClick={() => backupMut.mutate()}>
                        <Archive className="h-3.5 w-3.5" /> Create Backup
                      </Button>
                    </div>
                  </div>
                </>
              )}

              <div className="surface-panel rounded-[var(--radius-md)] p-5 space-y-3">
                <h3 className="text-[13.5px] font-semibold">Local Backups</h3>
                {backups.length === 0 ? (
                  <p className="text-[12px] text-[var(--text-tertiary)]">No local backups yet.</p>
                ) : (
                  <div className="divide-y divide-[var(--border-subtle)]">
                    {backups.map((b) => (
                      <div key={b.filename} className="flex items-center justify-between py-2.5 text-[12px]">
                        <div>
                          <p className="font-mono font-medium text-[var(--text-primary)]">{b.filename}</p>
                          <p className="text-[11px] text-[var(--text-tertiary)]">
                            {formatBytes(b.size_bytes)} · {formatRelativeDate(b.created_at)}
                          </p>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <a
                            href={b.download_url}
                            className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-xs)] border border-[var(--border-default)] bg-[var(--surface-elevated)] px-2.5 text-xs font-medium hover:bg-[var(--surface-hover)]"
                          >
                            <Download className="h-3.5 w-3.5" /> Download
                          </a>
                          <Button
                            variant="ghost"
                            size="sm"
                            aria-label={`Delete backup ${b.filename}`}
                            className="text-[var(--status-error)] hover:bg-[var(--status-error-soft)]"
                            onClick={() => setDeleteBackupTarget(b)}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="rounded-[var(--radius-md)] border border-[var(--status-error)]/30 bg-[var(--status-error-soft)]/35 p-5 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-1">
                  <h3 className="text-[13.5px] font-semibold text-[var(--status-error)]">
                    Danger Zone — Delete All Data
                  </h3>
                  <p className="text-[12px] text-[var(--text-secondary)] max-w-xl">
                    Permanently deletes all subjects, syllabi, uploaded documents, extracted pages, chunks, vector indexes, chat history, and local backups.
                  </p>
                </div>
                <Button
                  variant="secondary"
                  size="sm"
                  className="border-[var(--status-error)]/40 text-[var(--status-error)] hover:bg-[var(--status-error)] hover:text-white"
                  onClick={() => {
                    setDeleteAllConfirmText("");
                    setDeleteAllOpen(true);
                  }}
                >
                  <Trash2 className="h-3.5 w-3.5" /> Delete All Data
                </Button>
              </div>
            </div>
          )}

          {tab === "academic" && (
            <div className="surface-panel rounded-[var(--radius-md)] p-5 space-y-5">
              <div>
                <h3 className="text-[14px] font-semibold">Academic & Teaching Preferences</h3>
                <p className="text-[12px] text-[var(--text-secondary)]">
                  Applied directly to AI study sessions and prepared for the Phase 2 adaptive learner profile.
                </p>
              </div>
              <div className="grid sm:grid-cols-2 gap-4">
                <div>
                  <Label>Display Name</Label>
                  <Input
                    value={profileDraft.display_name}
                    onChange={(e) => setProfileDraft({ ...profileDraft, display_name: e.target.value })}
                  />
                </div>
                <div>
                  <Label>Preferred Language</Label>
                  <Input
                    value={profileDraft.preferred_language}
                    onChange={(e) => setProfileDraft({ ...profileDraft, preferred_language: e.target.value })}
                    placeholder="English, Hindi, Hinglish…"
                  />
                </div>
                <div>
                  <Label>Secondary Language (optional)</Label>
                  <Input
                    value={profileDraft.secondary_language}
                    onChange={(e) => setProfileDraft({ ...profileDraft, secondary_language: e.target.value })}
                  />
                </div>
                <div>
                  <Label>Explanation Complexity</Label>
                  <Select
                    value={profileDraft.explanation_complexity}
                    onChange={(e) => setProfileDraft({ ...profileDraft, explanation_complexity: e.target.value })}
                  >
                    <option value="beginner">Beginner (first principles)</option>
                    <option value="intermediate">Intermediate (university standard)</option>
                    <option value="advanced">Advanced (rigorous & formal)</option>
                    <option value="exam_focused">Exam-Focused (marks-oriented)</option>
                  </Select>
                </div>
                <div>
                  <Label>Learning Pace</Label>
                  <Select
                    value={profileDraft.learning_pace}
                    onChange={(e) => setProfileDraft({ ...profileDraft, learning_pace: e.target.value })}
                  >
                    <option value="slow">Slow & thorough</option>
                    <option value="balanced">Balanced</option>
                    <option value="fast">Fast & concise</option>
                  </Select>
                </div>
                <div>
                  <Label>Teaching Style</Label>
                  <Select
                    value={profileDraft.teaching_style}
                    onChange={(e) => setProfileDraft({ ...profileDraft, teaching_style: e.target.value })}
                  >
                    <option value="step_by_step">Step by step</option>
                    <option value="examples_first">Examples first</option>
                    <option value="concise">Concise bullet summary</option>
                    <option value="detailed">Detailed derivations</option>
                    <option value="socratic">Socratic questioning</option>
                  </Select>
                </div>
              </div>
              <div className="flex justify-end pt-2 border-t border-[var(--border-subtle)]">
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() =>
                    saveSettingsMut.mutate({
                      learner_profile: {
                        ...profileDraft,
                        secondary_language: profileDraft.secondary_language || null,
                      },
                    })
                  }
                >
                  Save Preferences
                </Button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Provider Modal */}
      <Modal
        open={providerModalOpen}
        onClose={() => setProviderModalOpen(false)}
        title={editingProvider ? "Edit AI Provider" : "Add AI Provider"}
        description="Supports any OpenAI-compatible chat and/or embeddings endpoint."
        maxWidth="max-w-xl"
        footer={
          <>
            <Button variant="ghost" onClick={() => setProviderModalOpen(false)}>Cancel</Button>
            <Button
              variant="primary"
              disabled={!pForm.name.trim() || !pForm.base_url.trim() || saveProviderMut.isPending}
              onClick={() => saveProviderMut.mutate()}
            >
              {editingProvider ? "Save Changes" : "Add Provider"}
            </Button>
          </>
        }
      >
        <div className="space-y-3 pb-2">
          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <Label>Provider Preset</Label>
              <Select
                value={pForm.provider_type}
                onChange={(e) => {
                  const pt = e.target.value as ProviderType;
                  const preset = PROVIDER_PRESETS[pt];
                  setPForm({
                    ...pForm,
                    provider_type: pt,
                    name: editingProvider ? pForm.name : preset.name,
                    base_url: preset.base_url,
                  });
                }}
              >
                <option value="local_fastembed">Local Offline (FastEmbed)</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic (Claude)</option>
                <option value="gemini">Google Gemini</option>
                <option value="groq">Groq</option>
                <option value="openrouter">OpenRouter</option>
                <option value="deepseek">DeepSeek</option>
                <option value="mistral">Mistral AI</option>
                <option value="nvidia_nim">NVIDIA NIM</option>
                <option value="ollama">Ollama (Local)</option>
                <option value="lm_studio">LM Studio (Local)</option>
                <option value="openai_compatible">Custom OpenAI-Compatible</option>
              </Select>
            </div>
            <div>
              <Label>Display Name</Label>
              <Input value={pForm.name} onChange={(e) => setPForm({ ...pForm, name: e.target.value })} />
            </div>
          </div>

          <p className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-subtle)]/70 px-3 py-2 text-[11.5px] text-[var(--text-secondary)]">
            {PROVIDER_PRESETS[pForm.provider_type].note}
          </p>

          <div>
            <Label>API Base URL</Label>
            <Input value={pForm.base_url} onChange={(e) => setPForm({ ...pForm, base_url: e.target.value })} placeholder={PROVIDER_PRESETS[pForm.provider_type].base_url} />
          </div>

          <div>
            <div className="flex items-center justify-between gap-2 mb-1">
              <Label className="!mb-0">
                API Key {editingProvider?.has_api_key ? "(leave blank to keep stored key)" : PROVIDER_PRESETS[pForm.provider_type].is_local ? "(not needed for local server)" : "(paste key to auto-load models)"}
              </Label>
              {pForm.provider_type !== "local_fastembed" && (
                <button
                  type="button"
                  onClick={() => fetchModels()}
                  disabled={fetchingModels}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--accent-primary)] hover:underline cursor-pointer disabled:opacity-50"
                >
                  {fetchingModels ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <RefreshCw className="h-3 w-3" />
                  )}
                  {fetchingModels
                    ? "Loading models…"
                    : fetchedModels.length > 0
                    ? `Refresh (${fetchedModels.length} models)`
                    : "Fetch models"}
                </button>
              )}
            </div>
            <Input
              type="password"
              value={pForm.api_key}
              onChange={(e) => setPForm({ ...pForm, api_key: e.target.value })}
              placeholder={editingProvider?.api_key_hint || (PROVIDER_PRESETS[pForm.provider_type].is_local ? "Optional" : "sk-…")}
              autoComplete="off"
            />
            {fetchModelsError && (
              <p className="mt-1 text-[11px] text-[var(--status-warning)]">{fetchModelsError}</p>
            )}
            {fetchedModels.length > 0 && !fetchModelsError && (
              <p className="mt-1 text-[11px] text-[var(--status-success)]">
                Loaded {fetchedModels.length} model(s) — pick from the dropdowns below or type a custom ID.
              </p>
            )}
          </div>

          <div className="grid sm:grid-cols-2 gap-3">
            {pForm.provider_type !== "local_fastembed" && (
              <>
                <div>
                  <Label>Text / Chat Model</Label>
                  <ModelDropdownInput
                    value={pForm.chat_model}
                    onChange={(v) => setPForm({ ...pForm, chat_model: v })}
                    options={fetchedModels}
                    loading={fetchingModels}
                    onRequestFetch={() => fetchModels()}
                    placeholder={`e.g. ${PROVIDER_PRESETS[pForm.provider_type].chat_hint || "model-id"}`}
                  />
                </div>
                <div>
                  <Label>Vision Model (Images &amp; PDF Pages)</Label>
                  <ModelDropdownInput
                    value={pForm.image_model}
                    onChange={(v) => setPForm({ ...pForm, image_model: v })}
                    options={fetchedModels}
                    loading={fetchingModels}
                    onRequestFetch={() => fetchModels()}
                    placeholder="e.g. gemini-3.5-flash-lite / qwen3-vl:4b"
                  />
                </div>
              </>
            )}
            <div className={pForm.provider_type === "local_fastembed" ? "sm:col-span-2" : ""}>
              <Label>Embedding Model</Label>
              <ModelDropdownInput
                value={pForm.embedding_model}
                onChange={(v) => setPForm({ ...pForm, embedding_model: v })}
                options={fetchedModels}
                loading={fetchingModels}
                onRequestFetch={() => fetchModels()}
                placeholder={
                  PROVIDER_PRESETS[pForm.provider_type].emb_hint
                    ? `e.g. ${PROVIDER_PRESETS[pForm.provider_type].emb_hint}`
                    : "Optional"
                }
              />
            </div>
          </div>

          <p className="text-[11px] text-[var(--text-tertiary)]">
            Models run at their full default capacity (no artificial token cap) with a 5-minute Vision timeout.
          </p>

          {!editingProvider && (
            <div className="grid grid-cols-2 gap-2 text-xs text-[var(--text-secondary)]">
              {pForm.provider_type !== "local_fastembed" && (
                <>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input type="checkbox" checked={pForm.is_default_chat} onChange={(e) => setPForm({ ...pForm, is_default_chat: e.target.checked })} />
                    Default for Text (Chat)
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input type="checkbox" checked={pForm.is_default_image} onChange={(e) => setPForm({ ...pForm, is_default_image: e.target.checked })} />
                    Default for Vision (Images &amp; Pages)
                  </label>
                </>
              )}
              <label className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={pForm.is_default_embedding} onChange={(e) => setPForm({ ...pForm, is_default_embedding: e.target.checked })} />
                Default for Embeddings
              </label>
            </div>
          )}
        </div>
      </Modal>

      <Modal
        open={embModalOpen}
        onClose={() => {
          if (!embRunning) setEmbModalOpen(false);
        }}
        title={
          embStage === "done"
            ? "Offline Embeddings Ready"
            : embStage === "error"
            ? "Offline Embeddings Setup Failed"
            : "Downloading Offline Embeddings"
        }
        description="Installs fastembed automatically if missing and downloads Multilingual E5 Small (~118 MB ONNX, 100+ languages) for 100% offline search."
        footer={
          embStage === "error" ? (
            <>
              <Button variant="ghost" onClick={() => setEmbModalOpen(false)}>Close</Button>
              <Button variant="primary" onClick={() => startOfflineEmbeddingsInstall()}>
                <RefreshCw className="h-3.5 w-3.5" /> Retry
              </Button>
            </>
          ) : (
            <Button
              variant={embStage === "done" ? "primary" : "secondary"}
              disabled={embRunning}
              onClick={() => setEmbModalOpen(false)}
            >
              {embRunning ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" /> Working…
                </>
              ) : (
                "Done"
              )}
            </Button>
          )
        }
      >
        <div className="space-y-4">
          {/* Progress Bar */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[12px]">
              <span className="font-medium text-[var(--text-primary)] truncate pr-3">{embMessage}</span>
              <span className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums shrink-0">
                {embPercent}%
              </span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-[var(--surface-inset)] border border-[var(--border-subtle)]">
              <div
                className={`h-full rounded-full transition-all duration-300 ${
                  embStage === "error"
                    ? "bg-[var(--status-error)]"
                    : embStage === "done"
                    ? "bg-[var(--status-success)]"
                    : "bg-[var(--accent-primary)]"
                }`}
                style={{ width: `${Math.max(4, Math.min(100, embPercent))}%` }}
              />
            </div>
            <div className="flex items-center justify-between text-[11px] text-[var(--text-tertiary)] font-mono">
              <span>
                {embStage === "downloading_model" || embStage === "activating" || embStage === "done"
                  ? `${embDownloadedMb.toFixed(1)} MB / ~${embTotalMb.toFixed(0)} MB`
                  : "Local ONNX runtime setup"}
              </span>
              <span>intfloat/multilingual-e5-small</span>
            </div>
          </div>

          {/* 4-Step Pipeline Status */}
          <div className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--surface-panel)] divide-y divide-[var(--border-subtle)]">
            {(
              [
                { id: "checking", label: "Check Python environment & fastembed" },
                { id: "installing_pkg", label: "Install optional fastembed package (if missing)" },
                { id: "downloading_model", label: "Download quantized ONNX model (~118 MB)" },
                { id: "activating", label: "Verify 384-dim vectors & activate provider" },
              ] as const
            ).map((step, idx) => {
              const order = ["checking", "installing_pkg", "downloading_model", "activating", "done"];
              const currentIdx = embStage === "error" ? -1 : order.indexOf(embStage);
              const isComplete = embStage === "done" || (currentIdx > idx);
              const isActive = embStage !== "done" && embStage !== "error" && currentIdx === idx;
              return (
                <div key={step.id} className="flex items-center gap-3 px-3.5 py-2.5 text-[12.5px]">
                  {isComplete ? (
                    <CheckCircle2 className="h-4 w-4 text-[var(--status-success)] shrink-0" />
                  ) : isActive ? (
                    <Loader2 className="h-4 w-4 text-[var(--accent-primary)] animate-spin shrink-0" />
                  ) : (
                    <span className="h-4 w-4 rounded-full border border-[var(--border-strong)] shrink-0" />
                  )}
                  <span
                    className={
                      isComplete || isActive
                        ? "font-medium text-[var(--text-primary)]"
                        : "text-[var(--text-tertiary)]"
                    }
                  >
                    {step.label}
                  </span>
                </div>
              );
            })}
          </div>

          {embSummary && embStage === "done" && (
            <div className="rounded-[12px] border border-[var(--status-success)]/30 bg-[var(--status-success-soft)]/50 px-3.5 py-2.5 text-[12px] text-[var(--text-primary)]">
              <strong>{embSummary.model}</strong> ({embSummary.dimension}-dim){" "}
              {embSummary.is_default
                ? "is now your active default embedding engine."
                : "is cached and added to your providers. Click Use next to Embeddings to make it default."}
            </div>
          )}

          {embError && (
            <div className="rounded-[12px] border border-[var(--status-error)]/30 bg-[var(--status-error-soft)] px-3.5 py-2.5 text-[12px] text-[var(--status-error)] whitespace-pre-wrap">
              {embError}
            </div>
          )}

          {embLogs.length > 0 && (
            <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-2.5 max-h-32 overflow-y-auto font-mono text-[10.5px] leading-relaxed text-[var(--text-secondary)]">
              {embLogs.map((line, i) => (
                <div key={`${i}-${line.slice(0, 12)}`} className="break-all">
                  {line}
                </div>
              ))}
            </div>
          )}
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteProvider}
        onClose={() => setDeleteProvider(null)}
        onConfirm={() => deleteProvider && deleteProviderMut.mutate(deleteProvider.id)}
        title="Remove provider?"
        description={`"${deleteProvider?.name}" and its encrypted API key will be removed from local configuration.`}
        loading={deleteProviderMut.isPending}
      />

      <ConfirmDialog
        open={!!deleteBackupTarget}
        onClose={() => setDeleteBackupTarget(null)}
        onConfirm={() => deleteBackupTarget && deleteBackupMut.mutate(deleteBackupTarget.filename)}
        title="Delete backup?"
        description={`"${deleteBackupTarget?.filename}" will be permanently removed from data/backups.`}
        loading={deleteBackupMut.isPending}
      />

      <Modal
        open={deleteAllOpen}
        onClose={() => setDeleteAllOpen(false)}
        title="Delete ALL ScoreOS Data?"
        description="This permanently wipes all subjects, syllabi, documents, extracted pages, chunks, vector indexes, chat history, and local backups."
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleteAllOpen(false)}>Cancel</Button>
            <Button
              variant="primary"
              className="!bg-[var(--status-error)] hover:!opacity-90"
              disabled={deleteAllConfirmText.trim().toUpperCase() !== "DELETE" || deleteAllDataMut.isPending}
              onClick={() => deleteAllDataMut.mutate()}
            >
              {deleteAllDataMut.isPending ? "Deleting…" : "Permanently Delete All"}
            </Button>
          </>
        }
      >
        <div className="space-y-3 pb-2">
          <label className="flex items-center gap-2 text-[12.5px] text-[var(--text-primary)] cursor-pointer">
            <input
              type="checkbox"
              checked={keepProvidersOnReset}
              onChange={(e) => setKeepProvidersOnReset(e.target.checked)}
            />
            Keep my saved AI provider configurations &amp; encrypted API keys
          </label>
          <div>
            <Label>Type DELETE to confirm</Label>
            <Input
              value={deleteAllConfirmText}
              onChange={(e) => setDeleteAllConfirmText(e.target.value)}
              placeholder="DELETE"
              autoComplete="off"
            />
          </div>
        </div>
      </Modal>
    </div>
  );
}
