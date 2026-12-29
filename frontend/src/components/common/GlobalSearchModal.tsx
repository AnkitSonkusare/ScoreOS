import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import {
  Archive,
  BookOpen,
  Calendar,
  Compass,
  FileText,
  FolderKanban,
  Hash,
  KeyRound,
  Layers,
  MessageSquare,
  MessageSquareText,
  Moon,
  Plus,
  Puzzle,
  Search,
  Sun,
  Upload,
  X,
  Zap,
} from "lucide-react";
import { AcademicMarkdown } from "@/components/common/AcademicMarkdown";
import { api } from "@/services/apiClient";
import type { QuickSearchItem, QuickSearchResponse } from "@/types/api";
import { useAppStore } from "@/stores/useAppStore";

interface SearchGroup {
  label: string;
  items: QuickSearchItem[];
}

const STATIC_PAGES: QuickSearchItem[] = [
  { id: "page-home", type: "page", title: "Home", subtitle: "ScoreOS overview, architecture & setup guide", href: "/", meta: "Home" },
  { id: "page-dash", type: "page", title: "Dashboard", subtitle: "Subjects, upcoming exams, progress & recent study notes", href: "/dashboard", meta: "Page" },
  { id: "page-ws", type: "page", title: "My Workspace", subtitle: "Semesters, subjects & syllabus manager", href: "/workspace", meta: "Page" },
  { id: "page-lib", type: "page", title: "Document Library", subtitle: "Upload, inspect pages, chunks & assets", href: "/library", meta: "Page" },
  { id: "page-chat", type: "page", title: "AI Study Chat", subtitle: "Grounded Q&A with citations & @-mentions", href: "/chat", meta: "Page" },
  { id: "page-mod", type: "page", title: "Modules", subtitle: "Core & optional ScoreOS modules", href: "/modules", meta: "Page" },
  { id: "page-set-gen", type: "page", title: "Settings · General", subtitle: "Theme, base prompt & Stop All Processes", href: "/settings?tab=general", meta: "Settings" },
  { id: "page-set-prov", type: "page", title: "Settings · AI Providers", subtitle: "Models, fallbacks, Vision & embeddings", href: "/settings?tab=providers", meta: "Settings" },
  { id: "page-set-stor", type: "page", title: "Settings · Storage & Backups", subtitle: "SQLite, Qdrant, backups & reset", href: "/settings?tab=storage", meta: "Settings" },
  { id: "page-set-acad", type: "page", title: "Settings · Academic Preferences", subtitle: "Language, complexity & pace", href: "/settings?tab=academic", meta: "Settings" },
];

function ItemIcon({ type }: { type: QuickSearchItem["type"] }) {
  const cls = "h-4 w-4 shrink-0";
  switch (type) {
    case "page":
      return <Compass className={`${cls} text-[var(--accent-primary)]`} />;
    case "action":
      return <Zap className={`${cls} text-amber-500`} />;
    case "semester":
      return <Calendar className={`${cls} text-[var(--text-secondary)]`} />;
    case "subject":
      return <BookOpen className={`${cls} text-[var(--accent-primary)]`} />;
    case "unit":
      return <Layers className={`${cls} text-indigo-500`} />;
    case "topic":
      return <Hash className={`${cls} text-[var(--accent-secondary)]`} />;
    case "document":
      return <FileText className={`${cls} text-[var(--text-secondary)]`} />;
    case "content":
      return <Search className={`${cls} text-[var(--accent-primary)]`} />;
    case "conversation":
      return <MessageSquareText className={`${cls} text-[var(--accent-primary)]`} />;
    case "message":
      return <MessageSquare className={`${cls} text-[var(--accent-secondary)]`} />;
    case "provider":
      return <KeyRound className={`${cls} text-emerald-500`} />;
    case "module":
      return <Puzzle className={`${cls} text-violet-500`} />;
    case "backup":
      return <Archive className={`${cls} text-[var(--text-secondary)]`} />;
    default:
      return <FolderKanban className={`${cls} text-[var(--text-tertiary)]`} />;
  }
}

export function GlobalSearchModal() {
  const { searchOpen, setSearchOpen, theme, toggleTheme } = useAppStore();
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const navigate = useNavigate();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen(!searchOpen);
      } else if (e.key === "Escape" && searchOpen) {
        setSearchOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [searchOpen, setSearchOpen]);

  useEffect(() => {
    if (!searchOpen) {
      setQuery("");
      setActiveIndex(0);
    }
  }, [searchOpen]);

  const trimmed = query.trim();
  const { data } = useQuery({
    queryKey: ["quick-search", trimmed],
    queryFn: () => api.get<QuickSearchResponse>(`/search/quick?q=${encodeURIComponent(trimmed)}`),
    enabled: searchOpen && trimmed.length >= 1,
  });

  const staticActions: QuickSearchItem[] = useMemo(
    () => [
      { id: "act-new-chat", type: "action", title: "New AI Study Chat", subtitle: "Start a fresh grounded study session", href: "/chat", meta: "Action" },
      { id: "act-upload", type: "action", title: "Upload Study Documents", subtitle: "Open Document Library uploader", href: "/library?upload=1", meta: "Action" },
      { id: "act-new-subj", type: "action", title: "Create New Subject", subtitle: "Open Workspace to add a subject", href: "/workspace", meta: "Action" },
      { id: "act-theme", type: "action", title: theme === "dark" ? "Switch to Light Theme" : "Switch to Dark Theme", subtitle: "Toggle Porcelain Glass / Midnight Sapphire", href: "__toggle_theme__", meta: "Theme" },
      { id: "act-backup", type: "action", title: "Manage Local Backups", subtitle: "Create, download, or inspect ZIP backups", href: "/settings?tab=storage", meta: "Action" },
    ],
    [theme]
  );

  const groups: SearchGroup[] = useMemo(() => {
    if (!trimmed) {
      return [
        { label: "Quick Actions", items: staticActions },
        { label: "Pages & Settings", items: STATIC_PAGES },
      ];
    }

    const qLow = trimmed.toLowerCase();
    const matchedActions = staticActions.filter((a) =>
      `${a.title} ${a.subtitle ?? ""}`.toLowerCase().includes(qLow)
    );
    const matchedPages = STATIC_PAGES.filter((p) =>
      `${p.title} ${p.subtitle ?? ""}`.toLowerCase().includes(qLow)
    );

    const out: SearchGroup[] = [];
    const push = (label: string, items?: QuickSearchItem[]) => {
      if (items && items.length > 0) out.push({ label, items });
    };

    push("Quick Actions", matchedActions);
    push("Pages & Settings", matchedPages);
    push("Subjects", data?.subjects);
    push("Semesters", data?.semesters);
    push("Syllabus Units", data?.units);
    push("Syllabus Topics", data?.topics);
    push("Library Documents", data?.documents);
    push("Inside Your Notes", data?.content_hits);
    push("AI Chat Conversations", data?.conversations);
    push("Inside Chat Messages", data?.messages);
    push("AI Providers & Models", data?.providers);
    push("Modules", data?.modules);
    push("Local Backups", data?.backups);
    return out;
  }, [trimmed, staticActions, data]);

  const flatItems = useMemo(() => groups.flatMap((g) => g.items), [groups]);

  useEffect(() => {
    setActiveIndex(0);
  }, [trimmed, flatItems.length]);

  const activate = (item: QuickSearchItem) => {
    setSearchOpen(false);
    if (item.href === "__toggle_theme__") {
      toggleTheme();
      return;
    }
    navigate(item.href);
  };

  const handleInputKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (flatItems.length === 0) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((i) => (i + 1) % flatItems.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((i) => (i - 1 + flatItems.length) % flatItems.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      const target = flatItems[activeIndex];
      if (target) activate(target);
    }
  };

  let runningIdx = 0;

  return (
    <AnimatePresence>
      {searchOpen && (
        <div className="fixed inset-0 z-50 flex items-start justify-center pt-[10vh] px-4">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.14 }}
            onClick={() => setSearchOpen(false)}
            className="absolute inset-0 bg-[var(--surface-overlay)] backdrop-blur-[3px]"
          />
          <motion.div
            initial={{ opacity: 0, y: -10, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -8, scale: 0.98 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="relative w-full max-w-2xl surface-elevated rounded-[var(--radius-lg)] overflow-hidden"
          >
            <div className="flex items-center gap-3 border-b border-[var(--border-subtle)] px-4 h-12">
              <Search className="h-4 w-4 text-[var(--text-tertiary)] shrink-0" />
              <input
                autoFocus
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={handleInputKeyDown}
                placeholder="Search everything in ScoreOS: subjects, units, notes, chats, models, modules, backups…"
                className="no-focus-ring flex-1 bg-transparent text-[13.5px] text-[var(--text-primary)] placeholder:text-[var(--text-tertiary)] focus:outline-none"
              />
              <button
                onClick={() => setSearchOpen(false)}
                aria-label="Close search"
                className="rounded p-1 text-[var(--text-tertiary)] hover:bg-[var(--surface-subtle)] cursor-pointer"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="max-h-[430px] overflow-y-auto p-2">
              {flatItems.length === 0 ? (
                <p className="px-3 py-10 text-center text-[13px] text-[var(--text-tertiary)]">
                  No matches found across ScoreOS for “{query}”.
                </p>
              ) : (
                <div className="space-y-3 p-1">
                  {groups.map((group) => (
                    <div key={group.label}>
                      <p className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-tertiary)]">
                        {group.label}
                      </p>
                      <div className="space-y-0.5">
                        {group.items.map((item) => {
                          const myIdx = runningIdx++;
                          const selected = myIdx === activeIndex;
                          return (
                            <button
                              key={`${item.type}-${item.id}`}
                              onMouseEnter={() => setActiveIndex(myIdx)}
                              onClick={() => activate(item)}
                              className={`w-full flex items-center gap-3 rounded-[var(--radius-sm)] px-2.5 py-2 text-left cursor-pointer transition-colors ${
                                selected
                                  ? "bg-[var(--accent-primary-soft)] text-[var(--text-primary)]"
                                  : "hover:bg-[var(--surface-hover)]"
                              }`}
                            >
                              {item.href === "__toggle_theme__" ? (
                                theme === "dark" ? (
                                  <Sun className="h-4 w-4 text-amber-500 shrink-0" />
                                ) : (
                                  <Moon className="h-4 w-4 text-[var(--accent-primary)] shrink-0" />
                                )
                              ) : item.id === "act-upload" ? (
                                <Upload className="h-4 w-4 text-[var(--accent-primary)] shrink-0" />
                              ) : item.id === "act-new-chat" ? (
                                <Plus className="h-4 w-4 text-[var(--accent-secondary)] shrink-0" />
                              ) : (
                                <ItemIcon type={item.type} />
                              )}
                              <div className="min-w-0 flex-1">
                                <p className="truncate text-[13px] font-medium text-[var(--text-primary)]">
                                  {item.title}
                                </p>
                                {item.subtitle && (
                                  <p className="truncate text-[11px] text-[var(--text-tertiary)]">
                                    {item.type === "content" || item.type === "message" ? (
                                      <AcademicMarkdown inline content={item.subtitle} />
                                    ) : (
                                      item.subtitle
                                    )}
                                  </p>
                                )}
                              </div>
                              {item.meta && (
                                <span className="shrink-0 rounded bg-[var(--surface-subtle)] border border-[var(--border-subtle)] px-1.5 py-0.5 text-[10px] font-mono text-[var(--text-tertiary)]">
                                  {item.meta}
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] bg-[var(--surface-subtle)]/60 px-4 py-2 text-[11px] text-[var(--text-tertiary)]">
              <span>
                <kbd className="rounded border border-[var(--border-default)] px-1.5 py-0.5 bg-[var(--surface-elevated)]">↑↓</kbd> navigate ·{" "}
                <kbd className="rounded border border-[var(--border-default)] px-1.5 py-0.5 bg-[var(--surface-elevated)]">Enter</kbd> open ·{" "}
                <kbd className="rounded border border-[var(--border-default)] px-1.5 py-0.5 bg-[var(--surface-elevated)]">Esc</kbd> close
              </span>
              <span>Global ScoreOS Search</span>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
