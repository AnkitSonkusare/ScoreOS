import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { BookOpen, FileText, Hash, Search, X } from "lucide-react";
import { api } from "@/services/apiClient";
import type { QuickSearchResponse } from "@/types/api";
import { useAppStore } from "@/stores/useAppStore";

export function GlobalSearchModal() {
  const { searchOpen, setSearchOpen } = useAppStore();
  const [query, setQuery] = useState("");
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
    if (!searchOpen) setQuery("");
  }, [searchOpen]);

  const { data } = useQuery({
    queryKey: ["quick-search", query],
    queryFn: () => api.get<QuickSearchResponse>(`/search/quick?q=${encodeURIComponent(query)}`),
    enabled: searchOpen && query.trim().length >= 1,
  });

  const go = (href: string) => {
    setSearchOpen(false);
    navigate(href);
  };

  const contentHits = data?.content_hits ?? [];
  const hasResults =
    data &&
    (data.subjects.length > 0 ||
      data.topics.length > 0 ||
      data.documents.length > 0 ||
      contentHits.length > 0);

  return (
    <AnimatePresence>
      {searchOpen && (
        <div className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh] px-4">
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
            className="relative w-full max-w-xl surface-elevated rounded-[var(--radius-lg)] overflow-hidden"
          >
            <div className="flex items-center gap-3 border-b border-[var(--border-subtle)] px-4 h-12">
              <Search className="h-4 w-4 text-[var(--text-tertiary)] shrink-0" />
              <input
                autoFocus
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search subjects, syllabus topics, or uploaded documents…"
                className="no-focus-ring flex-1 bg-transparent text-[14px] text-[var(--text-primary)] placeholder:text-[var(--text-tertiary)] focus:outline-none"
              />
              <button
                onClick={() => setSearchOpen(false)}
                className="rounded p-1 text-[var(--text-tertiary)] hover:bg-[var(--surface-subtle)] cursor-pointer"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="max-h-[380px] overflow-y-auto p-2">
              {query.trim().length === 0 ? (
                <div className="px-3 py-6 text-center">
                  <p className="text-[13px] text-[var(--text-secondary)]">
                    Type to search across your local academic workspace.
                  </p>
                  <div className="mt-4 flex flex-wrap justify-center gap-2">
                    {[
                      { label: "Open Dashboard", href: "/" },
                      { label: "My Workspace", href: "/workspace" },
                      { label: "Document Library", href: "/library" },
                      { label: "AI Study Chat", href: "/chat" },
                      { label: "Settings", href: "/settings" },
                    ].map((s) => (
                      <button
                        key={s.href}
                        onClick={() => go(s.href)}
                        className="rounded-full border border-[var(--border-default)] bg-[var(--surface-subtle)] px-3 py-1 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-hover)] cursor-pointer transition-colors"
                      >
                        {s.label}
                      </button>
                    ))}
                  </div>
                </div>
              ) : !hasResults ? (
                <p className="px-3 py-8 text-center text-[13px] text-[var(--text-tertiary)]">
                  No matches found for “{query}”.
                </p>
              ) : (
                <div className="space-y-3 p-1">
                  {data.subjects.length > 0 && (
                    <div>
                      <p className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-tertiary)]">
                        Subjects
                      </p>
                      {data.subjects.map((item) => (
                        <button
                          key={item.id}
                          onClick={() => go(item.href)}
                          className="w-full flex items-center gap-3 rounded-[var(--radius-sm)] px-2.5 py-2 text-left hover:bg-[var(--surface-hover)] cursor-pointer"
                        >
                          <BookOpen className="h-4 w-4 text-[var(--accent-primary)] shrink-0" />
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-[13px] font-medium text-[var(--text-primary)]">{item.title}</p>
                            <p className="truncate text-[11px] text-[var(--text-tertiary)]">{item.subtitle}</p>
                          </div>
                        </button>
                      ))}
                    </div>
                  )}
                  {data.topics.length > 0 && (
                    <div>
                      <p className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-tertiary)]">
                        Syllabus Topics
                      </p>
                      {data.topics.map((item) => (
                        <button
                          key={item.id}
                          onClick={() => go(item.href)}
                          className="w-full flex items-center gap-3 rounded-[var(--radius-sm)] px-2.5 py-2 text-left hover:bg-[var(--surface-hover)] cursor-pointer"
                        >
                          <Hash className="h-4 w-4 text-[var(--accent-secondary)] shrink-0" />
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-[13px] font-medium text-[var(--text-primary)]">{item.title}</p>
                            <p className="truncate text-[11px] text-[var(--text-tertiary)]">{item.subtitle}</p>
                          </div>
                        </button>
                      ))}
                    </div>
                  )}
                  {data.documents.length > 0 && (
                    <div>
                      <p className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-tertiary)]">
                        Library Documents
                      </p>
                      {data.documents.map((item) => (
                        <button
                          key={item.id}
                          onClick={() => go(item.href)}
                          className="w-full flex items-center gap-3 rounded-[var(--radius-sm)] px-2.5 py-2 text-left hover:bg-[var(--surface-hover)] cursor-pointer"
                        >
                          <FileText className="h-4 w-4 text-[var(--text-secondary)] shrink-0" />
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-[13px] font-medium text-[var(--text-primary)]">{item.title}</p>
                            <p className="truncate text-[11px] text-[var(--text-tertiary)]">{item.subtitle}</p>
                          </div>
                          <span className="text-[10px] font-mono uppercase text-[var(--text-tertiary)]">{item.meta}</span>
                        </button>
                      ))}
                    </div>
                  )}
                  {contentHits.length > 0 && (
                    <div>
                      <p className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-tertiary)]">
                        Inside Your Notes
                      </p>
                      {contentHits.map((item) => (
                        <button
                          key={item.id}
                          onClick={() => go(item.href)}
                          className="w-full flex items-start gap-3 rounded-[var(--radius-sm)] px-2.5 py-2 text-left hover:bg-[var(--surface-hover)] cursor-pointer"
                        >
                          <Search className="mt-0.5 h-3.5 w-3.5 text-[var(--accent-primary)] shrink-0" />
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-[12.5px] font-medium text-[var(--text-primary)]">{item.title}</p>
                            {item.subtitle && (
                              <p className="line-clamp-2 text-[11px] leading-snug text-[var(--text-tertiary)]">{item.subtitle}</p>
                            )}
                          </div>
                          {item.meta && (
                            <span className="shrink-0 rounded bg-[var(--surface-subtle)] border border-[var(--border-subtle)] px-1.5 py-0.5 text-[10px] font-mono text-[var(--text-tertiary)]">
                              {item.meta}
                            </span>
                          )}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
            <div className="flex items-center justify-between border-t border-[var(--border-subtle)] bg-[var(--surface-subtle)]/60 px-4 py-2 text-[11px] text-[var(--text-tertiary)]">
              <span>Press <kbd className="rounded border border-[var(--border-default)] px-1.5 py-0.5 bg-[var(--surface-elevated)]">Esc</kbd> to close</span>
              <span>Local-first search</span>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
