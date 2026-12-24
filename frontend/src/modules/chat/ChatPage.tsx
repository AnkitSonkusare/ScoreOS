import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowDown,
  ArrowUp,
  BookmarkPlus,
  BookOpen,
  Brain,
  Check,
  Clock,
  Copy,
  Edit3,
  ExternalLink,
  FileText,
  GitCompare,
  Globe,
  HelpCircle,
  Layers,
  Loader2,
  PanelLeft,
  PanelLeftClose,
  Pin,
  PinOff,
  Plus,
  RotateCcw,
  Search,
  Settings,
  Sigma,
  Sparkles,
  Square,
  SquarePen,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { ScoreOSLogoMark } from "@/components/common/BrandLogo";
import { Select } from "@/components/ui/FormControls";
import { ConfirmDialog } from "@/components/ui/Overlay";
import { Badge } from "@/components/ui/Primitives";
import { api, streamSSE } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type {
  ChatMessage,
  Citation,
  Conversation,
  ConversationDetail,
  DashboardSummary,
  SettingsResponse,
  Subject,
  SubjectDetail,
} from "@/types/api";
import { cn } from "@/utils/cn";
import { formatDurationMs } from "@/utils/format";

type ScopeType = "library" | "subject" | "unit" | "topic";

function AssistantAvatar() {
  return (
    <ScoreOSLogoMark className="h-7 w-7 ring-1 ring-[var(--border-default)] shadow-[var(--shadow-xs)]" />
  );
}

function groupConversationsByDate(items: Conversation[]) {
  const now = Date.now();
  const dayMs = 86_400_000;
  const groups: { label: string; items: Conversation[] }[] = [
    { label: "Today", items: [] },
    { label: "Previous 7 days", items: [] },
    { label: "Earlier", items: [] },
  ];
  for (const c of items) {
    const t = new Date(c.updated_at).getTime();
    const age = now - t;
    if (age < dayMs) groups[0].items.push(c);
    else if (age < dayMs * 7) groups[1].items.push(c);
    else groups[2].items.push(c);
  }
  return groups.filter((g) => g.items.length > 0);
}

function getScopeDotClass(scope: ScopeType): string {
  if (scope === "topic") return "bg-[var(--accent-secondary)]";
  if (scope === "unit") return "bg-indigo-500";
  if (scope === "subject") return "bg-[var(--accent-primary)]";
  return "bg-[var(--text-tertiary)]";
}

export function ChatPage() {
  const { conversationId } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const pushToast = useAppStore((s) => s.pushToast);
  const setActiveTask = useAppStore((s) => s.setActiveTask);
  const setProcessModalOpen = useAppStore((s) => s.setProcessModalOpen);

  const [historyOpen, setHistoryOpen] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth >= 1024 : true
  );
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [highlightedCiteIdx, setHighlightedCiteIdx] = useState<number | null>(null);

  // Minimal sidebar search
  const [railSearch, setRailSearch] = useState("");

  const [input, setInput] = useState("");
  const [attachments, setAttachments] = useState<File[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [streamStageLabel, setStreamStageLabel] = useState<string>("");
  const [streamStartedAt, setStreamStartedAt] = useState<number | null>(null);
  const [streamNowMs, setStreamNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    if (!streaming || !streamStartedAt) return;
    setStreamNowMs(Date.now());
    const id = window.setInterval(() => setStreamNowMs(Date.now()), 250);
    return () => window.clearInterval(id);
  }, [streaming, streamStartedAt]);
  const [streamedText, setStreamedText] = useState("");
  const [reasoningMode, setReasoningMode] = useState<"fast" | "reasoning">(() => {
    try {
      return localStorage.getItem("scoreos-chat-mode") === "reasoning" ? "reasoning" : "fast";
    } catch {
      return "fast";
    }
  });
  const setModePersisted = (mode: "fast" | "reasoning") => {
    setReasoningMode(mode);
    try {
      localStorage.setItem("scoreos-chat-mode", mode);
    } catch {
      // ignore storage errors
    }
  };
  const streamAccRef = useRef("");
  const streamRafRef = useRef<number | null>(null);
  const lastFlushTsRef = useRef(0);
  const latestMetaUserRef = useRef<ChatMessage | null>(null);
  const [streamCitations, setStreamCitations] = useState<Citation[]>([]);
  const [streamRetrievalMode, setStreamRetrievalMode] = useState<string | null>(null);
  const [pendingUserMsg, setPendingUserMsg] = useState<ChatMessage | null>(null);
  const [activeCitations, setActiveCitations] = useState<Citation[]>([]);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [savingNoteId, setSavingNoteId] = useState<string | null>(null);
  const [skippedGapIds, setSkippedGapIds] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<Conversation | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [showScrollBtn, setShowScrollBtn] = useState(false);

  const [newScopeType, setNewScopeType] = useState<ScopeType>(() =>
    searchParams.get("subject") ? "subject" : "library"
  );
  const [newSubjectId, setNewSubjectId] = useState(() => searchParams.get("subject") || "");
  const [newUnitId, setNewUnitId] = useState(() => searchParams.get("unit") || "");
  const [newTopicId, setNewTopicId] = useState(() => searchParams.get("topic") || "");

  // Sync URL query params (?subject=&unit=&topic=) when arriving from Workspace without creating an empty chat row
  useEffect(() => {
    if (conversationId) return;
    const qsSubj = searchParams.get("subject");
    const qsUnit = searchParams.get("unit");
    const qsTopic = searchParams.get("topic");
    if (qsTopic) {
      setNewScopeType("topic");
      if (qsSubj) setNewSubjectId(qsSubj);
      if (qsUnit) setNewUnitId(qsUnit);
      setNewTopicId(qsTopic);
    } else if (qsUnit) {
      setNewScopeType("unit");
      if (qsSubj) setNewSubjectId(qsSubj);
      setNewUnitId(qsUnit);
      setNewTopicId("");
    } else if (qsSubj) {
      setNewScopeType("subject");
      setNewSubjectId(qsSubj);
      setNewUnitId("");
      setNewTopicId("");
    }
  }, [conversationId, searchParams]);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const scrollEndRef = useRef<HTMLDivElement>(null);
  const isNearBottomRef = useRef(true);
  const abortRef = useRef<AbortController | null>(null);

  const { data: dash } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api.get<DashboardSummary>("/dashboard/summary"),
  });

  const { data: settings } = useQuery({
    queryKey: ["settings"],
    queryFn: () => api.get<SettingsResponse>("/settings"),
    staleTime: 60_000,
  });

  const { data: conversations = [] } = useQuery({
    queryKey: ["conversations"],
    queryFn: () => api.get<Conversation[]>("/chat/conversations"),
  });

  const { data: subjects = [] } = useQuery({
    queryKey: ["subjects"],
    queryFn: () => api.get<Subject[]>("/subjects"),
  });

  const { data: detail } = useQuery({
    queryKey: ["conversation", conversationId],
    queryFn: () => api.get<ConversationDetail>(`/chat/conversations/${conversationId}`),
    enabled: !!conversationId,
  });

  const activeSubjectId = detail ? detail.subject_id || "" : newSubjectId;
  const activeUnitId = detail ? detail.unit_id || "" : newUnitId;
  const activeTopicId = detail ? detail.topic_id || "" : newTopicId;
  const currentScopeType: ScopeType = detail ? detail.scope_type : newScopeType;

  const { data: subjectDetail } = useQuery({
    queryKey: ["subject", activeSubjectId],
    queryFn: () => api.get<SubjectDetail>(`/subjects/${activeSubjectId}`),
    enabled: !!activeSubjectId,
  });

  const allUnits = subjectDetail?.units ?? [];
  const availableTopics = useMemo(() => {
    if (activeUnitId) {
      return allUnits.find((u) => u.id === activeUnitId)?.topics ?? [];
    }
    return allUnits.flatMap((u) => u.topics);
  }, [allUnits, activeUnitId]);

  const filteredConversations = useMemo(() => {
    const q = railSearch.trim().toLowerCase();
    if (!q) return conversations;
    return conversations.filter((c) => {
      const haystack = [c.title, c.subject_name, c.unit_title, c.topic_title]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [conversations, railSearch]);

  const pinnedConvs = useMemo(
    () => filteredConversations.filter((c) => !!c.is_pinned),
    [filteredConversations]
  );

  const groupedConvs = useMemo(
    () => groupConversationsByDate(filteredConversations.filter((c) => !c.is_pinned)),
    [filteredConversations]
  );

  // Close mobile/tablet overlays on Escape
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (sourcesOpen && window.innerWidth < 1280) setSourcesOpen(false);
      else if (historyOpen && window.innerWidth < 1024) setHistoryOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sourcesOpen, historyOpen]);

  useEffect(() => {
    if (detail?.messages) {
      const lastWithCitations = [...detail.messages]
        .reverse()
        .find((m) => m.role === "assistant" && m.citations.length > 0);
      setActiveCitations(lastWithCitations?.citations ?? []);
    } else if (!conversationId) {
      setActiveCitations([]);
    }
  }, [conversationId, detail?.id, detail?.messages?.length]);

  const scrollToBottom = (behavior: ScrollBehavior = "smooth") => {
    scrollEndRef.current?.scrollIntoView({ behavior });
  };

  useEffect(() => {
    if (!streaming && isNearBottomRef.current) {
      scrollToBottom("auto");
    }
  }, [detail?.messages?.length, pendingUserMsg, streaming]);

  // Instant GPU scroll locked to rAF during active streaming (prevents smooth-scroll stutter)
  useEffect(() => {
    if (!streaming || !isNearBottomRef.current) return;
    const el = scrollContainerRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [streamedText, streaming]);

  useEffect(() => {
    return () => {
      if (streamRafRef.current !== null) {
        window.cancelAnimationFrame(streamRafRef.current);
      }
    };
  }, []);

  const handleScroll = () => {
    const el = scrollContainerRef.current;
    if (!el) return;
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
    const near = distance < 120;
    isNearBottomRef.current = near;
    setShowScrollBtn(!near && el.scrollHeight > el.clientHeight + 200);
  };

  const resizeTextarea = (el: HTMLTextAreaElement | null) => {
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  };

  // Never create empty conversations in SQLite — draft locally until the first message is sent!
  const startNewDraftChat = () => {
    navigate("/chat");
    setActiveCitations([]);
    setPendingUserMsg(null);
    setStreamedText("");
    setInput("");
    setAttachments([]);
    if (window.innerWidth < 1024) setHistoryOpen(false);
    window.setTimeout(() => textareaRef.current?.focus(), 60);
  };

  const togglePinMut = useMutation({
    mutationFn: ({ id, is_pinned }: { id: string; is_pinned: boolean }) =>
      api.patch<Conversation>(`/chat/conversations/${id}`, { is_pinned }),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
      queryClient.invalidateQueries({ queryKey: ["conversation", updated.id] });
    },
  });

  const updateScopeMut = useMutation({
    mutationFn: (payload: {
      scope_type: ScopeType;
      subject_id: string | null;
      unit_id: string | null;
      topic_id: string | null;
    }) => api.patch<Conversation>(`/chat/conversations/${conversationId}`, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["conversation", conversationId] });
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
    },
  });

  const renameMut = useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      api.patch(`/chat/conversations/${id}`, { title }),
    onSuccess: () => {
      setRenamingId(null);
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
      queryClient.invalidateQueries({ queryKey: ["conversation", conversationId] });
    },
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => api.delete(`/chat/conversations/${id}`),
    onSuccess: (_d, id) => {
      setDeleteTarget(null);
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
      if (conversationId === id) navigate("/chat");
    },
  });

  const stopStreaming = () => {
    abortRef.current?.abort();
  };

  const scopeSummaryLabel = useMemo(() => {
    if (currentScopeType === "topic") {
      const t = availableTopics.find((item) => item.id === activeTopicId);
      if (t) return t.title;
      const u = allUnits.find((item) => item.id === activeUnitId);
      if (u) return `Unit ${u.unit_number}: ${u.title}`;
      const s = subjects.find((item) => item.id === activeSubjectId);
      return s ? s.name : "Pick topic";
    }
    if (currentScopeType === "unit") {
      const u = allUnits.find((item) => item.id === activeUnitId);
      if (u) return `Unit ${u.unit_number}: ${u.title}`;
      const s = subjects.find((item) => item.id === activeSubjectId);
      return s ? `${s.name} · Unit` : "Pick unit";
    }
    if (currentScopeType === "subject") {
      return subjects.find((item) => item.id === activeSubjectId)?.name || "Pick subject";
    }
    return "Entire Library";
  }, [currentScopeType, activeSubjectId, activeUnitId, activeTopicId, subjects, allUnits, availableTopics]);

  const starterCards = useMemo(() => {
    const focusName =
      scopeSummaryLabel !== "Entire Library" &&
      !scopeSummaryLabel.startsWith("Pick ")
        ? scopeSummaryLabel
        : "my uploaded notes";
    return [
      {
        icon: BookOpen,
        tag: "Summary",
        title: `Summarize ${focusName === "my uploaded notes" ? "my notes" : "this scope"}`,
        prompt: `Summarize the key concepts, definitions, and theorems from ${focusName}.`,
      },
      {
        icon: Sigma,
        tag: "Derivation",
        title: "Step-by-step derivation",
        prompt: `Explain the main formulas and derivations in ${focusName} step by step with every variable defined.`,
      },
      {
        icon: GitCompare,
        tag: "Compare",
        title: "Compare key concepts",
        prompt: `Compare the core ideas in ${focusName} using a clear Markdown table.`,
      },
      {
        icon: HelpCircle,
        tag: "Practice",
        title: "Exam-ready quiz",
        prompt: `Create 5 exam-style practice questions with concise hints based only on ${focusName}.`,
      },
    ];
  }, [scopeSummaryLabel]);

  const runStream = async (
    convId: string,
    fd: FormData | undefined,
    endpoint: string,
    promptLabel: string
  ) => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setStreaming(true);
    setStreamStartedAt(Date.now());
    setStreamedText("");
    setStreamCitations([]);
    setStreamRetrievalMode(null);
    setStreamStageLabel("Searching your study notes…");
    isNearBottomRef.current = true;

    setActiveTask({
      id: `chat-${convId}`,
      kind: "chat",
      title: "Preparing your answer",
      filename: promptLabel.slice(0, 60),
      stageKey: "retrieving",
      stageMessage: "Searching your notes for matching excerpts…",
      progress: 30,
      techMeta: {
        scope: scopeSummaryLabel,
        mode: "hybrid",
        model: dash?.ai_chat_model || "Unconfigured",
      },
    });

    let localAcc = "";
    let gotFirstDelta = false;
    streamAccRef.current = "";
    latestMetaUserRef.current = null;

    const flushStream = (force = false) => {
      const now = performance.now();
      if (!force && now - lastFlushTsRef.current < 32) {
        if (streamRafRef.current === null) {
          streamRafRef.current = window.requestAnimationFrame(() => {
            streamRafRef.current = null;
            flushStream(true);
          });
        }
        return;
      }
      lastFlushTsRef.current = now;
      setStreamedText(streamAccRef.current);
    };

    try {
      await streamSSE(
        endpoint,
        fd,
        {
          onMeta: (meta) => {
            if (meta.user_message) {
              const um = meta.user_message as ChatMessage;
              latestMetaUserRef.current = um;
              setPendingUserMsg(um);
            }
            const cits = (meta.citations as Citation[]) || [];
            setStreamCitations(cits);
            if (cits.length > 0) setActiveCitations(cits);
            const info = meta.retrieval_info as { mode_used?: string; total_candidates?: number } | undefined;
            const tech = meta.technical_info as Record<string, string | number | undefined> | undefined;
            if (info?.mode_used) setStreamRetrievalMode(info.mode_used);
            setStreamStageLabel(
              cits.length > 0
                ? `Found ${cits.length} excerpt(s) — writing answer…`
                : "Asking AI…"
            );
            setActiveTask({
              id: `chat-${convId}`,
              kind: "chat",
              title: "Writing your answer",
              filename: promptLabel.slice(0, 60),
              stageKey: "generating",
              stageMessage:
                cits.length > 0
                  ? `Assembled ${cits.length} top excerpt(s) — streaming reply…`
                  : "Streaming reply from AI model…",
              progress: 72,
              techMeta: {
                scope: String(tech?.scope || scopeSummaryLabel),
                mode: String(tech?.mode || info?.mode_used || "none"),
                model: String(tech?.model || dash?.ai_chat_model || "Unconfigured"),
                candidates: tech?.candidates ?? info?.total_candidates ?? 0,
                selected_chunks: tech?.selected_chunks ?? cits.length,
              },
            });
          },
          onDelta: (delta) => {
            if (!gotFirstDelta) {
              gotFirstDelta = true;
              setStreamStageLabel("");
            }
            localAcc += delta;
            streamAccRef.current = localAcc;
            flushStream(false);
          },
          onError: (msg) => {
            setActiveTask({
              id: `chat-${convId}`,
              kind: "chat",
              title: "Could not complete answer",
              filename: promptLabel.slice(0, 60),
              stageKey: "generating",
              stageMessage: "The AI provider returned an error",
              progress: 0,
              error: msg,
              techMeta: {
                scope: scopeSummaryLabel,
                model: dash?.ai_chat_model || "Unconfigured",
              },
            });
            pushToast({ title: "AI response error", description: msg, variant: "error" });
          },
          onDone: (payload) => {
            if (streamRafRef.current !== null) {
              window.cancelAnimationFrame(streamRafRef.current);
              streamRafRef.current = null;
            }
            flushStream(true);
            const curTask = useAppStore.getState().activeTask;
            const prevMeta = curTask?.techMeta;
            const doneMsg = payload?.assistant_message as ChatMessage | undefined;
            const msgDuration =
              typeof doneMsg?.duration_ms === "number" ? doneMsg.duration_ms : undefined;

            // Synchronously inject final persisted messages into cache to eliminate end-of-stream flicker
            if (doneMsg?.id) {
              queryClient.setQueryData<ConversationDetail | undefined>(
                ["conversation", convId],
                (prev) => {
                  if (!prev) return prev;
                  const nextMessages = [...prev.messages];
                  const um = latestMetaUserRef.current;
                  if (um && !nextMessages.some((x) => x.id === um.id)) {
                    nextMessages.push(um);
                  }
                  const existIdx = nextMessages.findIndex((x) => x.id === doneMsg.id);
                  if (existIdx >= 0) nextMessages[existIdx] = doneMsg;
                  else nextMessages.push(doneMsg);
                  return { ...prev, messages: nextMessages, message_count: nextMessages.length };
                }
              );
            }

            setActiveTask({
              id: `chat-${convId}`,
              kind: "chat",
              title: "Answer ready",
              filename: promptLabel.slice(0, 60),
              stageKey: "completed",
              stageMessage: "Done! Click any citation chip below to inspect sources.",
              progress: 100,
              done: true,
              startedAt: curTask?.id === `chat-${convId}` ? curTask.startedAt : undefined,
              durationMs: msgDuration,
              techMeta: prevMeta,
            });
            window.setTimeout(() => {
              const cur = useAppStore.getState().activeTask;
              if (cur?.id === `chat-${convId}` && cur.done && !useAppStore.getState().processModalOpen) {
                setActiveTask(null);
              }
            }, 3500);
          },
        },
        ctrl.signal
      );
    } catch {
      setActiveTask(null);
    } finally {
      if (streamRafRef.current !== null) {
        window.cancelAnimationFrame(streamRafRef.current);
        streamRafRef.current = null;
      }
      setStreaming(false);
      setStreamStartedAt(null);
      setStreamStageLabel("");
      setStreamedText("");
      setPendingUserMsg(null);
      setStreamCitations([]);
      queryClient.invalidateQueries({ queryKey: ["conversation", convId] });
      queryClient.invalidateQueries({ queryKey: ["conversations"] });
    }
  };

  const handleSend = async (overrideText?: string) => {
    const textToSend = (overrideText ?? input).trim();
    if ((!textToSend && attachments.length === 0) || streaming) return;

    let targetId = conversationId;
    if (!targetId) {
      try {
        const created = await api.post<Conversation>("/chat/conversations", {
          title: "New Study Session",
          scope_type: newScopeType,
          subject_id: newScopeType !== "library" ? newSubjectId || null : null,
          unit_id:
            newScopeType === "unit" || newScopeType === "topic" ? newUnitId || null : null,
          topic_id: newScopeType === "topic" ? newTopicId || null : null,
        });
        targetId = created.id;
        queryClient.invalidateQueries({ queryKey: ["conversations"] });
        navigate(`/chat/${created.id}`, { replace: true });
      } catch (err) {
        pushToast({
          title: "Could not create session",
          description: err instanceof Error ? err.message : String(err),
          variant: "error",
        });
        return;
      }
    }

    const fd = new FormData();
    fd.append("content", textToSend);
    fd.append("reasoning_mode", reasoningMode);
    attachments.forEach((f) => fd.append("files", f));
    setInput("");
    setAttachments([]);
    if (textareaRef.current) textareaRef.current.style.height = "auto";
    await runStream(
      targetId,
      fd,
      `/chat/conversations/${targetId}/messages/stream`,
      textToSend || "Attachment"
    );
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const items = Array.from(e.clipboardData.items);
    const pastedFiles = items
      .filter((i) => i.kind === "file")
      .map((i) => i.getAsFile())
      .filter((f): f is File => f !== null);
    if (pastedFiles.length > 0) {
      setAttachments((prev) => [...prev, ...pastedFiles]);
    }
  };

  const handleRegenerate = async () => {
    if (!conversationId || streaming) return;
    const fd = new FormData();
    fd.append("reasoning_mode", reasoningMode);
    await runStream(
      conversationId,
      fd,
      `/chat/conversations/${conversationId}/regenerate`,
      "Regenerated prompt"
    );
  };

  const handleTeachGap = async (promptText: string, useWeb: boolean) => {
    if (!conversationId || streaming) return;
    const fd = new FormData();
    fd.append("content", promptText);
    fd.append("reasoning_mode", reasoningMode);
    fd.append("allow_general_knowledge", "true");
    fd.append("use_web_search", useWeb ? "true" : "false");
    await runStream(
      conversationId,
      fd,
      `/chat/conversations/${conversationId}/messages/stream`,
      promptText || "Teach syllabus topic"
    );
  };

  const handleSaveAsNote = async (
    msg: ChatMessage,
    msgIdx: number,
    visibleMessages: ChatMessage[]
  ) => {
    if (!msg.content.trim() || savingNoteId) return;
    setSavingNoteId(msg.id);
    const prevUser = [...visibleMessages.slice(0, msgIdx)]
      .reverse()
      .find((x) => x.role === "user");
    const rawTitle = (prevUser?.content || detail?.title || "Study Note")
      .trim()
      .split(/\r?\n/)[0];
    const cleanTitle = rawTitle.slice(0, 120).trim() || "Study Note";
    try {
      await api.post("/documents/from-note", {
        title: cleanTitle,
        content: msg.content,
        subject_id: activeSubjectId || null,
        unit_id: activeUnitId || null,
        topic_id: activeTopicId || null,
        category: "lecture_notes",
      });
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      pushToast({
        title: "Saved to Library & indexing…",
        description: `Added "${cleanTitle}" as a searchable Markdown note.`,
        variant: "success",
      });
    } catch (err) {
      pushToast({
        title: "Could not save note",
        description: err instanceof Error ? err.message : String(err),
        variant: "error",
      });
    } finally {
      setSavingNoteId(null);
    }
  };

  const copyText = (id: string, text: string) => {
    navigator.clipboard.writeText(text).catch(() => undefined);
    setCopiedId(id);
    window.setTimeout(() => setCopiedId(null), 1600);
  };

  const messages = detail?.messages ?? [];
  const showPendingUser =
    pendingUserMsg && !messages.some((m) => m.id === pendingUserMsg.id);
  const isEmpty = messages.length === 0 && !showPendingUser && !streaming;
  const studentName = settings?.learner_profile.display_name || "there";
  const hasContentToSend = input.trim().length > 0 || attachments.length > 0;

  /* ---------- Minimal Floating Sidebar: New Chat · Search · History · Model ---------- */
  const studyRailContent = (
    <div className="flex h-full w-full flex-col overflow-hidden">
      {/* 1. New Chat + Collapse & 2. Search */}
      <div className="p-3 space-y-2.5 shrink-0">
        <div className="flex items-center gap-1.5">
          <button
            onClick={startNewDraftChat}
            className="flex flex-1 h-9 items-center justify-center gap-2 rounded-[11px] bg-[var(--cta-bg)] px-3 text-[12.5px] font-medium text-[var(--cta-fg)] shadow-[var(--cta-shadow)] hover:bg-[var(--cta-hover)] transition-all cursor-pointer"
          >
            <SquarePen className="h-3.5 w-3.5" />
            <span>New chat</span>
          </button>
          <button
            onClick={() => setHistoryOpen(false)}
            title="Hide sidebar"
            aria-label="Hide sidebar"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[11px] border border-[var(--border-subtle)] text-[var(--text-tertiary)] hover:bg-[var(--surface-hover)] hover:text-[var(--text-primary)] cursor-pointer transition-colors"
          >
            <PanelLeftClose className="h-4 w-4" />
          </button>
        </div>

        <div className="flex items-center gap-2 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/80 px-2.5 h-8.5 focus-within:border-[var(--accent-primary)]/50 transition-colors">
          <Search className="h-3.5 w-3.5 shrink-0 text-[var(--text-tertiary)]" />
          <input
            value={railSearch}
            onChange={(e) => setRailSearch(e.target.value)}
            placeholder="Search chats…"
            className="no-focus-ring w-full bg-transparent text-[12px] text-[var(--text-primary)] placeholder:text-[var(--text-tertiary)] border-0 focus:outline-none"
          />
          {railSearch && (
            <button
              type="button"
              onClick={() => setRailSearch("")}
              aria-label="Clear search"
              className="text-[var(--text-tertiary)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              <X className="h-3 w-3" />
            </button>
          )}
        </div>
      </div>

      {/* 3. Pinned (unlimited!) + History */}
      <div className="flex-1 overflow-y-auto px-2 pb-3 space-y-4">
        {pinnedConvs.length === 0 && groupedConvs.length === 0 ? (
          <p className="px-3 py-10 text-center text-[12px] text-[var(--text-tertiary)]">
            {railSearch ? "No matching chats." : "No chats yet."}
          </p>
        ) : (
          <>
            {pinnedConvs.length > 0 && (
              <div className="space-y-0.5">
                <p className="px-2.5 pb-1 flex items-center gap-1 text-[10.5px] font-medium text-[var(--accent-primary)]">
                  <Pin className="h-3 w-3" /> Pinned ({pinnedConvs.length})
                </p>
                {pinnedConvs.map((c) => {
                  const active = c.id === conversationId;
                  return (
                    <div
                      key={c.id}
                      onClick={() => {
                        navigate(`/chat/${c.id}`);
                        if (window.innerWidth < 1024) setHistoryOpen(false);
                      }}
                      className={cn(
                        "group relative flex items-center gap-1.5 rounded-[10px] px-2.5 py-2 cursor-pointer transition-colors",
                        active
                          ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] font-medium shadow-[var(--shadow-xs)] border border-[var(--border-subtle)]"
                          : "text-[var(--text-secondary)] hover:bg-[var(--surface-subtle)]/90 hover:text-[var(--text-primary)] border border-transparent"
                      )}
                    >
                      <div className="min-w-0 flex-1">
                        {renamingId === c.id ? (
                          <form
                            onSubmit={(e) => {
                              e.preventDefault();
                              if (renameValue.trim()) {
                                renameMut.mutate({ id: c.id, title: renameValue.trim() });
                              }
                            }}
                            onClick={(e) => e.stopPropagation()}
                          >
                            <input
                              autoFocus
                              value={renameValue}
                              onChange={(e) => setRenameValue(e.target.value)}
                              onBlur={() => setRenamingId(null)}
                              className="no-focus-ring w-full rounded-md bg-[var(--surface-panel)] border border-[var(--accent-primary)] px-1.5 py-0.5 text-[12px] text-[var(--text-primary)] focus:outline-none"
                            />
                          </form>
                        ) : (
                          <p className="truncate text-[12.5px]">{c.title}</p>
                        )}
                      </div>
                      <div
                        className="hidden group-hover:flex items-center gap-0.5 shrink-0"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          onClick={() => togglePinMut.mutate({ id: c.id, is_pinned: false })}
                          title="Unpin"
                          aria-label="Unpin chat"
                          className="rounded-md p-1 hover:bg-[var(--surface-hover)] text-[var(--accent-primary)] cursor-pointer"
                        >
                          <PinOff className="h-3 w-3" />
                        </button>
                        <button
                          onClick={() => {
                            setRenamingId(c.id);
                            setRenameValue(c.title);
                          }}
                          title="Rename"
                          aria-label="Rename chat"
                          className="rounded-md p-1 hover:bg-[var(--surface-hover)] text-[var(--text-tertiary)] hover:text-[var(--text-primary)] cursor-pointer"
                        >
                          <Edit3 className="h-3 w-3" />
                        </button>
                        <button
                          onClick={() => setDeleteTarget(c)}
                          title="Delete"
                          aria-label="Delete chat"
                          className="rounded-md p-1 hover:bg-[var(--status-error-soft)] text-[var(--text-tertiary)] hover:text-[var(--status-error)] cursor-pointer"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {groupedConvs.map((group) => (
              <div key={group.label} className="space-y-0.5">
                <p className="px-2.5 pb-1 text-[10.5px] font-medium text-[var(--text-tertiary)]">
                  {group.label}
                </p>
                {group.items.map((c) => {
                  const active = c.id === conversationId;
                  return (
                    <div
                      key={c.id}
                      onClick={() => {
                        navigate(`/chat/${c.id}`);
                        if (window.innerWidth < 1024) setHistoryOpen(false);
                      }}
                      className={cn(
                        "group relative flex items-center gap-1.5 rounded-[10px] px-2.5 py-2 cursor-pointer transition-colors",
                        active
                          ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] font-medium shadow-[var(--shadow-xs)] border border-[var(--border-subtle)]"
                          : "text-[var(--text-secondary)] hover:bg-[var(--surface-subtle)]/90 hover:text-[var(--text-primary)] border border-transparent"
                      )}
                    >
                      <div className="min-w-0 flex-1">
                        {renamingId === c.id ? (
                          <form
                            onSubmit={(e) => {
                              e.preventDefault();
                              if (renameValue.trim()) {
                                renameMut.mutate({ id: c.id, title: renameValue.trim() });
                              }
                            }}
                            onClick={(e) => e.stopPropagation()}
                          >
                            <input
                              autoFocus
                              value={renameValue}
                              onChange={(e) => setRenameValue(e.target.value)}
                              onBlur={() => setRenamingId(null)}
                              className="no-focus-ring w-full rounded-md bg-[var(--surface-panel)] border border-[var(--accent-primary)] px-1.5 py-0.5 text-[12px] text-[var(--text-primary)] focus:outline-none"
                            />
                          </form>
                        ) : (
                          <p className="truncate text-[12.5px]">{c.title}</p>
                        )}
                      </div>

                      <div
                        className="hidden group-hover:flex items-center gap-0.5 shrink-0"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          onClick={() => togglePinMut.mutate({ id: c.id, is_pinned: true })}
                          title="Pin chat"
                          aria-label="Pin chat"
                          className="rounded-md p-1 hover:bg-[var(--surface-hover)] text-[var(--text-tertiary)] hover:text-[var(--accent-primary)] cursor-pointer"
                        >
                          <Pin className="h-3 w-3" />
                        </button>
                        <button
                          onClick={() => {
                            setRenamingId(c.id);
                            setRenameValue(c.title);
                          }}
                          title="Rename"
                          aria-label="Rename chat"
                          className="rounded-md p-1 hover:bg-[var(--surface-hover)] text-[var(--text-tertiary)] hover:text-[var(--text-primary)] cursor-pointer"
                        >
                          <Edit3 className="h-3 w-3" />
                        </button>
                        <button
                          onClick={() => setDeleteTarget(c)}
                          title="Delete"
                          aria-label="Delete chat"
                          className="rounded-md p-1 hover:bg-[var(--status-error-soft)] text-[var(--text-tertiary)] hover:text-[var(--status-error)] cursor-pointer"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            ))}
          </>
        )}
      </div>

      {/* 4. Model */}
      <div className="shrink-0 border-t border-[var(--border-subtle)] p-2.5">
        <Link
          to="/settings?tab=providers"
          title={dash?.ai_chat_model || "Configure AI model"}
          className="flex items-center justify-between gap-2 rounded-[11px] border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/90 px-3 py-2 hover:border-[var(--border-default)] transition-colors"
        >
          <div className="flex items-center gap-2 min-w-0">
            <span
              className={cn(
                "status-led shrink-0",
                dash?.ai_chat_configured ? "status-led-online" : "status-led-idle"
              )}
            />
            <span className="truncate font-mono text-[11px] font-medium text-[var(--text-primary)]">
              {dash?.ai_chat_configured ? dash.ai_chat_model : "Connect AI model"}
            </span>
          </div>
          <Settings className="h-3.5 w-3.5 shrink-0 text-[var(--text-tertiary)]" />
        </Link>
      </div>
    </div>
  );

  const sourcesListContent = (
    <>
      <div className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--border-subtle)] px-4">
        <div className="flex items-center gap-2">
          <Layers className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
          <h3 className="text-[12.5px] font-semibold text-[var(--text-primary)]">Sources</h3>
          {activeCitations.length > 0 && (
            <span className="rounded-full bg-[var(--accent-primary-soft)] px-1.5 py-0.5 font-mono text-[9.5px] font-semibold text-[var(--accent-primary)]">
              {activeCitations.length}
            </span>
          )}
        </div>
        <button
          onClick={() => setSourcesOpen(false)}
          aria-label="Close sources"
          className="rounded-md p-1 text-[var(--text-tertiary)] hover:bg-[var(--surface-hover)] hover:text-[var(--text-primary)] cursor-pointer"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
      <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
        {activeCitations.length === 0 ? (
          <p className="px-3 py-10 text-center text-[12px] text-[var(--text-tertiary)] leading-relaxed">
            Page citations from your indexed notes appear here after you ask a question.
          </p>
        ) : (
          activeCitations.map((c) => {
            const isWeb =
              c.source_type === "web" && Boolean(c.section_title?.startsWith("http"));
            let webHost: string | null = null;
            if (isWeb && c.section_title) {
              try {
                webHost = new URL(c.section_title).hostname.replace(/^www\./, "");
              } catch {
                webHost = c.section_title;
              }
            }
            return (
              <div
                key={c.id}
                id={`source-card-${c.citation_index}`}
                className={cn(
                  "rounded-[12px] border p-3 space-y-1.5 transition-colors",
                  highlightedCiteIdx === c.citation_index
                    ? "border-[var(--accent-primary)] bg-[var(--accent-primary-soft)]/35 shadow-[var(--shadow-sm)]"
                    : "border-[var(--border-subtle)] bg-[var(--surface-elevated)]"
                )}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <span className="inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-[var(--accent-primary-soft)] px-1 font-mono text-[10px] font-semibold text-[var(--accent-primary)] mr-1.5">
                      {c.citation_index}
                    </span>
                    <span className="text-[12px] font-medium text-[var(--text-primary)] break-words">
                      {c.filename}
                    </span>
                  </div>
                  {isWeb && c.section_title ? (
                    <a
                      href={c.section_title}
                      target="_blank"
                      rel="noreferrer"
                      title="Open web source"
                      className="text-[var(--text-tertiary)] hover:text-[var(--accent-primary)] shrink-0"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  ) : (
                    c.document_id && (
                      <Link
                        to={`/library?doc=${c.document_id}`}
                        title="Open in Library"
                        className="text-[var(--text-tertiary)] hover:text-[var(--accent-primary)] shrink-0"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                      </Link>
                    )
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-1.5 text-[10.5px] text-[var(--text-tertiary)]">
                  {c.page_number != null && <span>Page {c.page_number}</span>}
                  {c.subject_name && !isWeb && <span>· {c.subject_name}</span>}
                  {isWeb && webHost && <span className="truncate max-w-[160px]">{webHost}</span>}
                  <Badge tone={isWeb || c.source_type === "hybrid" ? "teal" : "neutral"}>
                    {isWeb ? "Web" : c.source_type}
                  </Badge>
                </div>
                {c.section_title && !isWeb && (
                  <p className="text-[11px] font-medium text-[var(--accent-secondary)]">
                    {c.section_title}
                  </p>
                )}
                <div className="border-t border-[var(--border-subtle)] pt-1.5">
                  <AcademicMarkdown
                    content={c.excerpt}
                    className="text-[11.5px] leading-[1.55] text-[var(--text-secondary)]"
                  />
                </div>
              </div>
            );
          })
        )}
      </div>
    </>
  );

  return (
    <div className="relative flex h-full w-full overflow-hidden">
      {/* Desktop Floating Elevated Study Rail */}
      <AnimatePresence initial={false}>
        {historyOpen && (
          <motion.div
            initial={{ width: 0, opacity: 0 }}
            animate={{ width: 268, opacity: 1 }}
            exit={{ width: 0, opacity: 0 }}
            transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
            className="hidden lg:flex shrink-0 overflow-hidden py-3 pl-3"
          >
            <aside className="flex w-[256px] shrink-0 flex-col rounded-[20px] surface-panel shadow-[var(--shadow-md)] overflow-hidden">
              {studyRailContent}
            </aside>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Mobile/Tablet Study Rail Slide-Over Drawer */}
      <AnimatePresence>
        {historyOpen && (
          <div className="fixed inset-0 z-50 lg:hidden flex">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setHistoryOpen(false)}
              className="absolute inset-0 bg-[var(--surface-overlay)] backdrop-blur-[3px]"
            />
            <motion.aside
              initial={{ x: -300 }}
              animate={{ x: 0 }}
              exit={{ x: -300 }}
              transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              className="relative w-[290px] max-w-[88vw] h-full bg-[var(--bg-window)] border-r border-[var(--border-default)] flex flex-col shadow-[var(--shadow-lg)]"
            >
              {studyRailContent}
            </motion.aside>
          </div>
        )}
      </AnimatePresence>

      {/* Main Conversational Column */}
      <div className="flex min-w-0 flex-1 flex-col relative">
        {/* Clean Context Scope Bar (Library → Subject → Specific Unit → Specific Topic) */}
        <header className="flex min-h-14 shrink-0 flex-wrap items-center justify-between gap-2 px-3 sm:px-5 pt-2.5 pb-1">
          <div className="flex items-center gap-1.5 min-w-0 flex-wrap">
            {!historyOpen && (
              <>
                <button
                  onClick={() => setHistoryOpen(true)}
                  title="Open study chats"
                  aria-label="Open study chats"
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-[var(--border-subtle)] bg-[var(--surface-panel)] text-[var(--text-secondary)] hover:bg-[var(--surface-elevated)] hover:text-[var(--text-primary)] cursor-pointer transition-colors"
                >
                  <PanelLeft className="h-4 w-4" />
                </button>
                <button
                  onClick={startNewDraftChat}
                  title="New study chat"
                  aria-label="New study chat"
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-[var(--border-subtle)] bg-[var(--surface-panel)] text-[var(--text-secondary)] hover:bg-[var(--surface-elevated)] hover:text-[var(--text-primary)] cursor-pointer transition-colors"
                >
                  <SquarePen className="h-4 w-4" />
                </button>
              </>
            )}

            {/* Mobile toggle when rail collapsed state on lg */}
            {historyOpen && (
              <button
                onClick={() => setHistoryOpen(true)}
                title="Open study chats"
                aria-label="Open study chats"
                className="flex lg:hidden h-8 w-8 shrink-0 items-center justify-center rounded-full border border-[var(--border-subtle)] bg-[var(--surface-panel)] text-[var(--text-secondary)] cursor-pointer"
              >
                <PanelLeft className="h-4 w-4" />
              </button>
            )}

            {/* Scope Level Dropdown (Now includes Specific Unit!) */}
            <Select
              aria-label="Scope level"
              value={currentScopeType}
              onChange={(e) => {
                const st = e.target.value as ScopeType;
                const defaultSubj =
                  st === "library" ? null : activeSubjectId || subjects[0]?.id || null;
                if (detail) {
                  updateScopeMut.mutate({
                    scope_type: st,
                    subject_id: defaultSubj,
                    unit_id: st === "unit" || st === "topic" ? activeUnitId || null : null,
                    topic_id: st === "topic" ? activeTopicId || null : null,
                  });
                } else {
                  setNewScopeType(st);
                  if (st === "library") {
                    setNewSubjectId("");
                    setNewUnitId("");
                    setNewTopicId("");
                  } else if (!newSubjectId && subjects[0]) {
                    setNewSubjectId(subjects[0].id);
                  }
                  if (st === "subject") {
                    setNewUnitId("");
                    setNewTopicId("");
                  }
                  if (st === "unit") {
                    setNewTopicId("");
                  }
                }
              }}
              className="h-8 w-[144px] sm:w-[152px]"
            >
              <option value="library">Entire Library</option>
              <option value="subject">Subject</option>
              <option value="unit">Specific Unit</option>
              <option value="topic">Specific Topic</option>
            </Select>

            {currentScopeType !== "library" && (
              <Select
                aria-label="Select subject"
                value={activeSubjectId}
                onChange={(e) => {
                  const sid = e.target.value || null;
                  if (detail) {
                    updateScopeMut.mutate({
                      scope_type: detail.scope_type,
                      subject_id: sid,
                      unit_id: null,
                      topic_id: null,
                    });
                  } else {
                    setNewSubjectId(sid || "");
                    setNewUnitId("");
                    setNewTopicId("");
                  }
                }}
                className="h-8 w-[170px] sm:w-[210px]"
              >
                <option value="">Select subject…</option>
                {subjects.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </Select>
            )}

            {(currentScopeType === "unit" || currentScopeType === "topic") && (
              <Select
                aria-label="Select unit"
                value={activeUnitId}
                onChange={(e) => {
                  const uid = e.target.value || null;
                  if (detail) {
                    updateScopeMut.mutate({
                      scope_type: detail.scope_type,
                      subject_id: detail.subject_id,
                      unit_id: uid,
                      topic_id: null,
                    });
                  } else {
                    setNewUnitId(uid || "");
                    setNewTopicId("");
                  }
                }}
                className="h-8 w-[160px] sm:w-[196px]"
              >
                <option value="">
                  {currentScopeType === "topic" ? "All units…" : "Select unit…"}
                </option>
                {allUnits.map((u) => (
                  <option key={u.id} value={u.id}>
                    Unit {u.unit_number}: {u.title}
                  </option>
                ))}
              </Select>
            )}

            {currentScopeType === "topic" && (
              <Select
                aria-label="Select topic"
                value={activeTopicId}
                onChange={(e) => {
                  const tid = e.target.value || null;
                  if (detail) {
                    updateScopeMut.mutate({
                      scope_type: "topic",
                      subject_id: detail.subject_id,
                      unit_id: detail.unit_id,
                      topic_id: tid,
                    });
                  } else {
                    setNewTopicId(tid || "");
                  }
                }}
                className="h-8 w-[160px] sm:w-[196px]"
              >
                <option value="">Select topic…</option>
                {availableTopics.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.title}
                  </option>
                ))}
              </Select>
            )}
          </div>

          <div className="flex items-center gap-1.5 shrink-0 ml-auto">
            {dash?.ai_chat_configured ? (
              <span
                title={dash.ai_chat_model || undefined}
                className="hidden md:inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-1 font-mono text-[10.5px] text-[var(--text-secondary)] max-w-[180px]"
              >
                <span className="status-led status-led-online shrink-0" />
                <span className="truncate">{dash.ai_chat_model}</span>
              </span>
            ) : (
              <Link
                to="/settings?tab=providers"
                className="inline-flex h-8 items-center gap-1.5 rounded-full border border-[var(--border-default)] bg-[var(--surface-panel)] px-2.5 sm:px-3 text-[11.5px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--border-strong)] transition-colors whitespace-nowrap"
              >
                <span className="status-led status-led-idle shrink-0" />
                <span className="hidden sm:inline">Connect AI</span>
              </Link>
            )}

            <button
              onClick={() => setSourcesOpen((o) => !o)}
              aria-label="Toggle sources panel"
              className={cn(
                "inline-flex h-8 items-center gap-1.5 rounded-full border px-2.5 sm:px-3 text-[11.5px] font-medium transition-colors cursor-pointer",
                sourcesOpen
                  ? "border-[var(--border-strong)] bg-[var(--surface-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-xs)]"
                  : "border-[var(--border-subtle)] bg-[var(--surface-panel)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              )}
            >
              <Layers className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Sources</span>
              {activeCitations.length > 0 && (
                <span className="font-mono text-[10px] text-[var(--accent-primary)]">
                  {activeCitations.length}
                </span>
              )}
            </button>
          </div>
        </header>

        {/* Scrollable Message Stream */}
        <div
          ref={scrollContainerRef}
          onScroll={handleScroll}
          className="flex-1 overflow-y-auto px-4 sm:px-6 relative"
        >
          <div
            className={cn(
              "mx-auto w-full max-w-[780px]",
              isEmpty ? "flex min-h-full flex-col py-6 pb-10" : "py-5 space-y-6 pb-8"
            )}
          >
            {isEmpty ? (
              <div className="my-auto flex flex-col items-center text-center space-y-6 pb-4">
                <div className="space-y-3">
                  <ScoreOSLogoMark className="mx-auto h-14 w-14 ring-1 ring-[var(--border-default)] shadow-[var(--shadow-md)]" />
                  <h2 className="font-editorial text-[34px] sm:text-[48px] leading-[1.06] text-[var(--text-primary)]">
                    What are we studying,{" "}
                    <em className="italic text-[var(--accent-primary)]">{studentName}</em>?
                  </h2>
                  <p className="text-[13.5px] text-[var(--text-secondary)] max-w-md mx-auto">
                    Grounded answers from{" "}
                    <strong className="font-medium text-[var(--text-primary)]">
                      {scopeSummaryLabel}
                    </strong>{" "}
                    — with page citations.
                    {!dash?.ai_chat_configured && (
                      <>
                        {" "}
                        <Link
                          to="/settings?tab=providers"
                          className="text-[var(--accent-primary)] font-medium hover:underline"
                        >
                          Link an AI provider
                        </Link>{" "}
                        to generate answers.
                      </>
                    )}
                  </p>
                </div>

                <div className="grid w-full max-w-[680px] sm:grid-cols-2 gap-2.5 text-left">
                  {starterCards.map((card) => {
                    const Icon = card.icon;
                    return (
                      <button
                        key={card.tag}
                        onClick={() => {
                          setInput(card.prompt);
                          textareaRef.current?.focus();
                        }}
                        className="group card-interactive rounded-[16px] p-3.5 text-left flex items-start gap-3 cursor-pointer"
                      >
                        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[10px] bg-[var(--surface-subtle)] border border-[var(--border-subtle)] text-[var(--text-secondary)] group-hover:bg-[var(--accent-primary-soft)] group-hover:text-[var(--accent-primary)] transition-colors">
                          <Icon className="h-4 w-4" />
                        </span>
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <p className="text-[12.5px] font-semibold text-[var(--text-primary)] truncate">
                              {card.title}
                            </p>
                          </div>
                          <p className="mt-0.5 text-[11.5px] leading-snug text-[var(--text-tertiary)] line-clamp-2">
                            {card.prompt}
                          </p>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            ) : (
              <>
                {messages
                  .filter(
                    (m, idx) =>
                      !(
                        streaming &&
                        m.role === "assistant" &&
                        idx === messages.length - 1 &&
                        !m.content &&
                        !m.error_message
                      )
                  )
                  .map((m, idx, visibleMessages) =>
                    m.role === "user" ? (
                      <div key={m.id} className="flex justify-end">
                        <div className="max-w-[85%] sm:max-w-[78%] rounded-[22px] rounded-br-[6px] border border-[var(--border-subtle)] bg-[var(--surface-elevated)] px-4 py-3 text-[14px] leading-[1.6] text-[var(--text-primary)] shadow-[var(--shadow-xs)] space-y-2">
                          {m.attachments.length > 0 && (
                            <div className="flex flex-wrap gap-2">
                              {m.attachments.map((att) =>
                                att.is_image ? (
                                  <img
                                    key={att.id}
                                    src={att.url}
                                    alt={att.filename}
                                    className="max-h-40 rounded-[12px] border border-[var(--border-default)] object-cover"
                                  />
                                ) : (
                                  <span
                                    key={att.id}
                                    className="inline-flex items-center gap-1.5 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-subtle)] px-2.5 py-1 text-[11.5px] text-[var(--text-secondary)]"
                                  >
                                    <FileText className="h-3 w-3" /> {att.filename}
                                  </span>
                                )
                              )}
                            </div>
                          )}
                          <p className="whitespace-pre-wrap">{m.content}</p>
                        </div>
                      </div>
                    ) : (
                      <div key={m.id} className="group flex items-start gap-3">
                        <AssistantAvatar />
                        <div className="min-w-0 flex-1 space-y-2.5 pt-0.5">
                          <div className="flex items-center gap-2 flex-wrap text-[11px] text-[var(--text-tertiary)]">
                            <span className="font-semibold text-[var(--text-primary)]">ScoreOS</span>
                            {m.model_used && (
                              <span className="font-mono text-[10.5px]">{m.model_used}</span>
                            )}
                            {m.duration_ms != null && (
                              <span
                                title="Total response time"
                                className="inline-flex items-center gap-1 rounded-full border border-[var(--border-subtle)] bg-[var(--surface-subtle)]/70 px-1.5 py-0.5 font-mono text-[10px] text-[var(--text-secondary)] tabular-nums"
                              >
                                <Clock className="h-2.5 w-2.5 text-[var(--accent-primary)]" />
                                {formatDurationMs(m.duration_ms)}
                              </span>
                            )}
                            {m.retrieval_mode === "web_ai" && (
                              <Badge tone="teal">
                                <Globe className="h-2.5 w-2.5" /> AI + Web
                              </Badge>
                            )}
                            {m.retrieval_mode === "ai_knowledge" && (
                              <Badge tone="accent">
                                <Sparkles className="h-2.5 w-2.5" /> AI Knowledge
                              </Badge>
                            )}
                            {m.insufficient_context &&
                              m.retrieval_mode !== "ai_knowledge" &&
                              m.retrieval_mode !== "web_ai" &&
                              m.error_message !== "syllabus_gap_pending" && (
                                <Badge tone="warning">Limited notes coverage</Badge>
                              )}
                          </div>

                          {m.error_message &&
                            m.error_message !== "ai_provider_not_configured" &&
                            m.error_message !== "syllabus_gap_pending" && (
                              <div className="rounded-[12px] border border-[var(--status-error)]/25 bg-[var(--status-error-soft)] px-3.5 py-2.5 text-[12.5px] text-[var(--status-error)]">
                                {m.error_message}
                              </div>
                            )}

                          {m.error_message === "syllabus_gap_pending" ? (
                            <div className="rounded-[14px] border border-[var(--status-warning)]/35 bg-[var(--status-warning-soft)]/50 p-4 space-y-3">
                              <AcademicMarkdown content={m.content} />
                              {skippedGapIds.has(m.id) ? (
                                <p className="text-[12px] text-[var(--text-tertiary)]">
                                  Skipped. Upload notes for this topic in Library anytime to study from your own material.
                                </p>
                              ) : (
                                <div className="flex flex-wrap items-center gap-2">
                                  <button
                                    type="button"
                                    disabled={streaming}
                                    onClick={() => {
                                      const prevUser = [...visibleMessages.slice(0, idx)]
                                        .reverse()
                                        .find((x) => x.role === "user");
                                      handleTeachGap(prevUser?.content || "", false);
                                    }}
                                    className="inline-flex h-8 items-center gap-1.5 rounded-full bg-[var(--cta-bg)] px-3.5 text-[12px] font-medium text-[var(--cta-fg)] hover:bg-[var(--cta-hover)] transition-colors cursor-pointer disabled:opacity-50"
                                  >
                                    <Sparkles className="h-3.5 w-3.5" />
                                    Yes, teach it
                                  </button>
                                  <button
                                    type="button"
                                    disabled={streaming}
                                    onClick={() => {
                                      const prevUser = [...visibleMessages.slice(0, idx)]
                                        .reverse()
                                        .find((x) => x.role === "user");
                                      handleTeachGap(prevUser?.content || "", true);
                                    }}
                                    className="inline-flex h-8 items-center gap-1.5 rounded-full border border-[var(--accent-secondary)]/45 bg-[var(--surface-elevated)] px-3.5 text-[12px] font-medium text-[var(--accent-secondary)] hover:bg-[var(--accent-secondary-soft)] transition-colors cursor-pointer disabled:opacity-50"
                                  >
                                    <Globe className="h-3.5 w-3.5" />
                                    Yes + Web Search
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setSkippedGapIds((prev) => {
                                        const next = new Set(prev);
                                        next.add(m.id);
                                        return next;
                                      })
                                    }
                                    className="inline-flex h-8 items-center rounded-full border border-[var(--border-default)] bg-[var(--surface-panel)] px-3 text-[12px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-hover)] transition-colors cursor-pointer"
                                  >
                                    No, skip
                                  </button>
                                </div>
                              )}
                            </div>
                          ) : m.content ? (
                            <AcademicMarkdown
                              content={m.content}
                              citations={m.citations}
                              onCitationClick={(cit) => {
                                setActiveCitations(m.citations);
                                setHighlightedCiteIdx(cit.citation_index);
                                setSourcesOpen(true);
                                window.setTimeout(() => {
                                  document
                                    .getElementById(`source-card-${cit.citation_index}`)
                                    ?.scrollIntoView({ behavior: "smooth", block: "nearest" });
                                }, 180);
                              }}
                            />
                          ) : !m.error_message ? (
                            <AcademicMarkdown content="_No response generated._" />
                          ) : null}

                          {m.error_message !== "syllabus_gap_pending" && (
                            <div className="flex flex-wrap items-center gap-1 pt-0.5 text-[var(--text-tertiary)]">
                              <button
                                onClick={() => copyText(m.id, m.content)}
                                title="Copy response"
                                className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[11px] hover:bg-[var(--surface-hover)] hover:text-[var(--text-primary)] cursor-pointer transition-colors"
                              >
                                {copiedId === m.id ? (
                                  <Check className="h-3.5 w-3.5 text-[var(--status-success)]" />
                                ) : (
                                  <Copy className="h-3.5 w-3.5" />
                                )}
                                {copiedId === m.id ? "Copied" : "Copy"}
                              </button>
                              {m.content && m.error_message !== "ai_provider_not_configured" && (
                                <button
                                  type="button"
                                  disabled={savingNoteId === m.id}
                                  onClick={() => handleSaveAsNote(m, idx, visibleMessages)}
                                  title="Save answer as a searchable note in your Library"
                                  className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[11px] hover:bg-[var(--surface-hover)] hover:text-[var(--text-primary)] cursor-pointer transition-colors disabled:opacity-50"
                                >
                                  {savingNoteId === m.id ? (
                                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                  ) : (
                                    <BookmarkPlus className="h-3.5 w-3.5" />
                                  )}
                                  Save as note
                                </button>
                              )}
                              {idx === visibleMessages.length - 1 && !streaming && (
                                <button
                                  onClick={handleRegenerate}
                                  title="Regenerate response"
                                  className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[11px] hover:bg-[var(--surface-hover)] hover:text-[var(--text-primary)] cursor-pointer transition-colors"
                                >
                                  <RotateCcw className="h-3.5 w-3.5" /> Regenerate
                                </button>
                              )}
                              {m.citations.length > 0 && (
                                <button
                                  onClick={() => {
                                    setActiveCitations(m.citations);
                                    setSourcesOpen(true);
                                  }}
                                  className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[11px] hover:bg-[var(--surface-hover)] hover:text-[var(--text-primary)] cursor-pointer transition-colors"
                                >
                                  <Layers className="h-3.5 w-3.5" /> {m.citations.length} source
                                  {m.citations.length === 1 ? "" : "s"}
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      </div>
                    )
                  )}

                {showPendingUser && pendingUserMsg && (
                  <div className="flex justify-end">
                    <div className="max-w-[85%] sm:max-w-[78%] rounded-[22px] rounded-br-[6px] border border-[var(--border-subtle)] bg-[var(--surface-elevated)] px-4 py-3 text-[14px] text-[var(--text-primary)] shadow-[var(--shadow-xs)]">
                      <p className="whitespace-pre-wrap">{pendingUserMsg.content}</p>
                    </div>
                  </div>
                )}

                {streaming && (
                  <div className="flex items-start gap-3">
                    <AssistantAvatar />
                    <div className="min-w-0 flex-1 space-y-2.5 pt-0.5">
                      <div className="flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-tertiary)]">
                        <Loader2 className="h-3.5 w-3.5 text-[var(--accent-primary)] animate-spin" />
                        <span className="font-semibold text-[var(--text-primary)]">
                          {streamStageLabel || "Writing answer…"}
                        </span>
                        {streamStartedAt != null && (
                          <span className="inline-flex items-center gap-1 font-mono text-[10.5px] text-[var(--text-secondary)] tabular-nums">
                            <Clock className="h-3 w-3 text-[var(--accent-primary)]" />
                            {formatDurationMs(Math.max(0, streamNowMs - streamStartedAt))}
                          </span>
                        )}
                        {streamRetrievalMode && (
                          <span className="font-mono text-[10px]">({streamRetrievalMode})</span>
                        )}
                        <button
                          type="button"
                          onClick={() => setProcessModalOpen(true)}
                          className="font-semibold text-[var(--accent-primary)] hover:underline cursor-pointer"
                        >
                          See what’s happening →
                        </button>
                      </div>
                      {streamedText ? (
                        <AcademicMarkdown
                          streaming
                          content={streamedText}
                          citations={streamCitations}
                          onCitationClick={(cit) => {
                            setActiveCitations(streamCitations);
                            setHighlightedCiteIdx(cit.citation_index);
                            setSourcesOpen(true);
                          }}
                        />
                      ) : (
                        <div className="space-y-2 py-1 max-w-md">
                          <div className="h-3 w-3/4 rounded-full bg-[var(--surface-hover)] animate-pulse" />
                          <div className="h-3 w-1/2 rounded-full bg-[var(--surface-hover)] animate-pulse" />
                        </div>
                      )}
                      {streamCitations.length > 0 && !streamedText && (
                        <p className="text-[11px] text-[var(--text-tertiary)]">
                          Loaded {streamCitations.length} excerpt(s) from your local vault.
                        </p>
                      )}
                    </div>
                  </div>
                )}
                <div ref={scrollEndRef} />
              </>
            )}
          </div>
        </div>

        {/* Floating Scroll-to-Bottom Button */}
        <AnimatePresence>
          {showScrollBtn && (
            <motion.button
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 8 }}
              onClick={() => scrollToBottom("smooth")}
              aria-label="Scroll to latest message"
              className="absolute bottom-[132px] left-1/2 -translate-x-1/2 z-20 flex h-8 w-8 items-center justify-center rounded-full border border-[var(--border-default)] bg-[var(--surface-elevated)] text-[var(--text-secondary)] shadow-[var(--shadow-md)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              <ArrowDown className="h-4 w-4" />
            </motion.button>
          )}
        </AnimatePresence>

        {/* Floating Pill Composer Dock */}
        <div className="shrink-0 px-3 sm:px-6 pb-4 sm:pb-5 pt-2">
          <div className="mx-auto max-w-[780px] space-y-2">
            {attachments.length > 0 && (
              <div className="flex flex-wrap gap-2 px-1">
                {attachments.map((f, i) => (
                  <span
                    key={`${f.name}-${i}`}
                    className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-default)] bg-[var(--surface-elevated)] px-3 py-1 text-[11.5px] shadow-[var(--shadow-xs)]"
                  >
                    <FileText className="h-3 w-3 text-[var(--accent-primary)]" />
                    <span className="max-w-[160px] truncate">{f.name}</span>
                    <button
                      type="button"
                      onClick={() => setAttachments((p) => p.filter((_, idx) => idx !== i))}
                      className="text-[var(--text-tertiary)] hover:text-[var(--status-error)] cursor-pointer"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}

            <div className="rounded-[26px] border border-[var(--border-default)] bg-[var(--surface-elevated)] shadow-[var(--shadow-md)] transition-all focus-within:border-[var(--accent-primary)]/60 focus-within:ring-2 focus-within:ring-[var(--accent-primary-ring)] focus-within:shadow-[var(--shadow-lg)] px-4 pt-3 pb-2.5">
              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                onPaste={handlePaste}
                onChange={(e) => {
                  setInput(e.target.value);
                  resizeTextarea(e.currentTarget);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSend();
                  }
                }}
                placeholder={`Ask ScoreOS about ${scopeSummaryLabel}…`}
                className="no-focus-ring w-full resize-none border-0 bg-transparent text-[14.5px] leading-[1.55] text-[var(--text-primary)] placeholder:text-[var(--text-tertiary)] focus:outline-none focus-visible:outline-none overflow-y-auto max-h-[180px]"
              />

              <div className="mt-2 flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 min-w-0">
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    title="Attach image or document"
                    aria-label="Attach file"
                    className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-[var(--border-subtle)] bg-[var(--surface-panel)] text-[var(--text-secondary)] hover:bg-[var(--surface-hover)] hover:text-[var(--text-primary)] cursor-pointer transition-colors"
                  >
                    <Plus className="h-4 w-4" />
                  </button>
                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    accept=".png,.jpg,.jpeg,.webp,.pdf,.txt,.md,.docx"
                    className="hidden"
                    onChange={(e) => {
                      const picked = Array.from(e.target.files || []);
                      setAttachments((prev) => [...prev, ...picked]);
                      e.target.value = "";
                    }}
                  />
                  <span
                    title={scopeSummaryLabel}
                    className="inline-flex h-7 items-center gap-1.5 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-subtle)] px-2.5 text-[11px] font-medium text-[var(--text-secondary)] max-w-[230px]"
                  >
                    <span
                      className={cn("h-1.5 w-1.5 rounded-full shrink-0", getScopeDotClass(currentScopeType))}
                    />
                    <span className="truncate">{scopeSummaryLabel}</span>
                  </span>

                  {/* Fast vs Reasoning animated segmented toggle */}
                  <div
                    role="group"
                    aria-label="Response speed mode"
                    className="inline-flex h-7 shrink-0 items-center rounded-full border border-[var(--border-subtle)] bg-[var(--surface-subtle)] p-0.5"
                  >
                    {(
                      [
                        { id: "fast", label: "Fast", icon: Zap, tip: "Direct answer (~2.5× faster)" },
                        { id: "reasoning", label: "Reasoning", icon: Brain, tip: "Deep step-by-step thinking for hard proofs" },
                      ] as const
                    ).map(({ id, label, icon: ModeIcon, tip }) => {
                      const active = reasoningMode === id;
                      return (
                        <button
                          key={id}
                          type="button"
                          title={tip}
                          aria-pressed={active}
                          onClick={() => setModePersisted(id)}
                          className={cn(
                            "inline-flex h-6 items-center gap-1 rounded-full px-2.5 text-[11px] font-medium cursor-pointer transition-colors",
                            active
                              ? "bg-[var(--surface-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-xs)] border border-[var(--border-subtle)]"
                              : "text-[var(--text-tertiary)] hover:text-[var(--text-secondary)]"
                          )}
                        >
                          <ModeIcon
                            className={cn(
                              "h-3 w-3",
                              active && id === "fast" && "text-[var(--accent-primary)]",
                              active && id === "reasoning" && "text-[var(--accent-secondary)]"
                            )}
                          />
                          <span className="hidden sm:inline">{label}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {streaming ? (
                  <button
                    type="button"
                    onClick={stopStreaming}
                    aria-label="Stop generating"
                    title="Stop generating"
                    className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[var(--cta-bg)] text-[var(--cta-fg)] hover:opacity-90 cursor-pointer transition-all shadow-[var(--shadow-xs)]"
                  >
                    <Square className="h-3 w-3 fill-current" />
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => handleSend()}
                    disabled={!hasContentToSend}
                    aria-label="Send message"
                    className={cn(
                      "flex h-8 w-8 shrink-0 items-center justify-center rounded-full transition-all",
                      hasContentToSend
                        ? "bg-[var(--cta-bg)] text-[var(--cta-fg)] hover:bg-[var(--cta-hover)] shadow-[var(--cta-shadow)] cursor-pointer"
                        : "bg-[var(--surface-hover)] text-[var(--text-tertiary)] cursor-not-allowed"
                    )}
                  >
                    <ArrowUp className="h-4 w-4" />
                  </button>
                )}
              </div>
            </div>

            <p className="text-center text-[10.5px] text-[var(--text-tertiary)]">
              ScoreOS cites retrieved local excerpts only and never uploads your full library.
            </p>
          </div>
        </div>
      </div>

      {/* Desktop Floating Inline Sources Drawer */}
      <AnimatePresence>
        {sourcesOpen && (
          <motion.div
            initial={{ width: 0, opacity: 0 }}
            animate={{ width: 332, opacity: 1 }}
            exit={{ width: 0, opacity: 0 }}
            transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
            className="hidden xl:flex shrink-0 overflow-hidden py-3 pr-3"
          >
            <aside className="flex w-[320px] shrink-0 flex-col rounded-[20px] surface-panel shadow-[var(--shadow-md)] overflow-hidden">
              {sourcesListContent}
            </aside>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Mobile/Tablet Sources Overlay Drawer */}
      <AnimatePresence>
        {sourcesOpen && (
          <div className="fixed inset-0 z-50 xl:hidden flex justify-end">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setSourcesOpen(false)}
              className="absolute inset-0 bg-[var(--surface-overlay)] backdrop-blur-[3px]"
            />
            <motion.aside
              initial={{ x: 320 }}
              animate={{ x: 0 }}
              exit={{ x: 320 }}
              transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              className="relative w-[320px] max-w-[90vw] h-full bg-[var(--bg-window)] border-l border-[var(--border-default)] flex flex-col shadow-[var(--shadow-lg)]"
            >
              {sourcesListContent}
            </motion.aside>
          </div>
        )}
      </AnimatePresence>

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && deleteMut.mutate(deleteTarget.id)}
        title="Delete chat?"
        description={`"${deleteTarget?.title}" and its messages will be deleted from local storage.`}
        loading={deleteMut.isPending}
      />
    </div>
  );
}
