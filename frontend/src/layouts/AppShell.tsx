import { useEffect, useRef } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import {
  Blocks,
  BookOpen,
  FolderKanban,
  LayoutDashboard,
  MessageSquareText,
  Settings,
  X,
} from "lucide-react";
import { BrandLogo } from "@/components/common/BrandLogo";
import { BackendActivityCenter } from "@/components/common/BackendActivityModal";
import { GlobalSearchModal } from "@/components/common/GlobalSearchModal";
import { TopLiquidDock, type NavItemSpec } from "@/components/common/TopLiquidDock";
import { ToastViewport } from "@/components/ui/ToastViewport";
import { api, createEventSocket } from "@/services/apiClient";
import { useAppStore } from "@/stores/useAppStore";
import type { DashboardSummary, SettingsResponse } from "@/types/api";
import { cn } from "@/utils/cn";

const PRIMARY_NAV: NavItemSpec[] = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard, shortcut: "1" },
  { to: "/workspace", label: "Workspace", icon: BookOpen, shortcut: "2" },
  { to: "/library", label: "Library", icon: FolderKanban, shortcut: "3" },
  { to: "/chat", label: "AI Chat", icon: MessageSquareText, shortcut: "4" },
];

const SYSTEM_NAV: NavItemSpec[] = [
  { to: "/modules", label: "Modules", icon: Blocks },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function AppShell() {
  const {
    theme,
    toggleTheme,
    mobileMenuOpen,
    setMobileMenuOpen,
    setSearchOpen,
    pushToast,
    setActiveTask,
  } = useAppStore();
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const { data: settingsData } = useQuery({
    queryKey: ["settings"],
    queryFn: () => api.get<SettingsResponse>("/settings"),
    staleTime: 60_000,
  });

  const { data: dashData } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api.get<DashboardSummary>("/dashboard/summary"),
    staleTime: 20_000,
  });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && mobileMenuOpen) {
        setMobileMenuOpen(false);
        return;
      }
      if (e.altKey && !e.ctrlKey && !e.metaKey) {
        const idx = Number(e.key) - 1;
        if (idx >= 0 && idx < PRIMARY_NAV.length) {
          e.preventDefault();
          navigate(PRIMARY_NAV[idx].to);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, mobileMenuOpen, setMobileMenuOpen]);

  const finishedJobIdsRef = useRef<Set<string>>(new Set());
  const lastInvalidateRef = useRef<number>(0);

  useEffect(() => {
    const disconnect = createEventSocket((evt) => {
      if (evt.type === "job.updated") {
        const docId = evt.payload.document_id as string | undefined;
        const jobId = String(evt.payload.job_id || docId || "job");
        const status = String(evt.payload.status || "processing");
        const isTerminalOrStart =
          status === "completed" || status === "failed" || status === "queued" || status === "processing";
        const nowTs = Date.now();
        if (isTerminalOrStart || nowTs - lastInvalidateRef.current > 3500) {
          lastInvalidateRef.current = nowTs;
          queryClient.invalidateQueries({ queryKey: ["documents"] });
          queryClient.invalidateQueries({ queryKey: ["jobs"] });
          queryClient.invalidateQueries({ queryKey: ["dashboard"] });
          if (docId) {
            queryClient.invalidateQueries({ queryKey: ["document", docId] });
          }
        }
        const progress = Number(evt.payload.progress || 15);
        const pageCurrent = evt.payload.page_current as number | undefined;
        const pageTotal = evt.payload.page_total as number | undefined;
        const embStatus = String(evt.payload.embedding_status || "");
        const engineLabel = String(evt.payload.engine_label || "Vision AI · FTS5");
        const durationMs =
          typeof evt.payload.duration_ms === "number" ? evt.payload.duration_ms : undefined;

        const currentTask = useAppStore.getState().activeTask;
        const preservedStart =
          currentTask && currentTask.id === jobId ? currentTask.startedAt : undefined;

        if (status === "completed") {
          finishedJobIdsRef.current.add(jobId);
          setActiveTask({
            id: jobId,
            kind: "processing",
            title: "Document ready!",
            filename: String(evt.payload.document_name || "Document"),
            stageKey: "completed",
            stageMessage: String(evt.payload.stage_message || "Ready for search and AI chat"),
            progress: 100,
            done: true,
            startedAt: preservedStart,
            durationMs,
            techMeta: {
              engine: engineLabel,
              embedding:
                embStatus === "completed"
                  ? "Qdrant vectors ready"
                  : "FTS5 only (no embedding model)",
            },
          });
          pushToast({
            title: "Document indexed",
            description: String(evt.payload.document_name || "Ready for search and AI chat"),
            variant: "success",
          });
        } else if (status === "failed") {
          finishedJobIdsRef.current.add(jobId);
          setActiveTask({
            id: jobId,
            kind: "processing",
            title: "Processing interrupted",
            filename: String(evt.payload.document_name || "Document"),
            stageKey: "extracting",
            stageMessage: "Could not finish processing",
            startedAt: preservedStart,
            durationMs,
            progress,
            error: String(evt.payload.error_message || "Check Library for details"),
            techMeta: {
              engine: engineLabel,
            },
          });
          pushToast({
            title: "Processing failed",
            description: String(evt.payload.error_message || evt.payload.document_name || "Check Library for details"),
            variant: "error",
          });
        } else {
          // Guard against out-of-order stale progress packets overwriting finished or further-ahead tasks
          if (finishedJobIdsRef.current.has(jobId)) return;
          if (
            currentTask?.id === jobId &&
            (currentTask.done || progress < currentTask.progress)
          ) {
            return;
          }
          setActiveTask({
            id: jobId,
            kind: "processing",
            title: "Processing your document",
            filename: String(evt.payload.document_name || "Document"),
            stageKey: status,
            stageMessage: String(evt.payload.stage_message || "Working in the background…"),
            progress,
            techMeta: {
              engine: engineLabel,
              pages: pageCurrent && pageTotal ? `${pageCurrent}/${pageTotal}` : undefined,
              embedding:
                embStatus === "completed" ? "Qdrant enabled" : "Keyword index (FTS5)",
            },
          });
        }
      } else if (evt.type === "pyq.updated") {
        queryClient.invalidateQueries({ queryKey: ["pyq-analytics"] });
        queryClient.invalidateQueries({ queryKey: ["pyq-papers"] });
        queryClient.invalidateQueries({ queryKey: ["pyq-questions"] });
        queryClient.invalidateQueries({ queryKey: ["documents"] });

        const jobId = String(evt.payload.job_id || "pyq-job");
        const stageKey = String(evt.payload.stage_key || "extract");
        const progress = Number(evt.payload.progress || 20);
        const done = Boolean(evt.payload.done);
        const error = evt.payload.error ? String(evt.payload.error) : null;
        const durationMs =
          typeof evt.payload.duration_ms === "number" ? evt.payload.duration_ms : undefined;
        const title = String(evt.payload.title || "PYQ Intelligence");
        const filename = evt.payload.filename ? String(evt.payload.filename) : undefined;
        const message = String(evt.payload.stage_message || "Processing PYQ paper…");
        const techMeta = (evt.payload.tech_meta as Record<string, string | number | undefined>) || {};

        const currentTask = useAppStore.getState().activeTask;
        const preservedStart =
          currentTask && currentTask.id === jobId ? currentTask.startedAt : undefined;

        if (error) {
          finishedJobIdsRef.current.add(jobId);
          setActiveTask({
            id: jobId,
            kind: "pyq",
            title: "PYQ import failed",
            filename,
            stageKey,
            stageMessage: message,
            progress,
            done: true,
            error,
            startedAt: preservedStart,
            durationMs,
            techMeta,
          });
        } else if (done) {
          finishedJobIdsRef.current.add(jobId);
          setActiveTask({
            id: jobId,
            kind: "pyq",
            title,
            filename,
            stageKey: "completed",
            stageMessage: message,
            progress: 100,
            done: true,
            startedAt: preservedStart,
            durationMs,
            techMeta,
          });
          if (evt.payload.paper_id) {
            pushToast({
              title: "PYQ paper ready",
              description: message,
              variant: "success",
            });
          }
        } else {
          if (finishedJobIdsRef.current.has(jobId)) return;
          setActiveTask({
            id: jobId,
            kind: "pyq",
            title,
            filename,
            stageKey,
            stageMessage: message,
            progress,
            startedAt: preservedStart,
            techMeta,
          });
        }
      }
    });
    return disconnect;
  }, [queryClient, pushToast, setActiveTask]);

  // Reconcile stuck processing pill against live backend job status
  useEffect(() => {
    const task = useAppStore.getState().activeTask;
    if (!task || task.kind !== "processing" || task.done || task.error || !dashData) return;
    const match = dashData.active_jobs.find((j) => j.id === task.id);
    if (match && match.status === "completed") {
      finishedJobIdsRef.current.add(match.id);
      setActiveTask({
        ...task,
        title: "Document ready!",
        stageKey: "completed",
        stageMessage: match.stage_message || "Indexed and ready in your vault.",
        progress: 100,
        done: true,
      });
    } else if (match && match.status === "failed") {
      finishedJobIdsRef.current.add(match.id);
      setActiveTask({
        ...task,
        title: "Processing interrupted",
        stageMessage: "Could not finish processing",
        error: match.error_message || "Check Library for details",
      });
    } else if (dashData.processing_documents_count === 0 && !match) {
      // No active job exists on server (e.g. backend restarted or finished while tab slept)
      setActiveTask(null);
    }
  }, [dashData, setActiveTask]);

  useEffect(() => {
    setMobileMenuOpen(false);
  }, [location.pathname, setMobileMenuOpen]);

  const userName = settingsData?.learner_profile.display_name || "Student";
  const initials =
    userName
      .split(/\s+/)
      .slice(0, 2)
      .map((p) => p[0]?.toUpperCase() || "")
      .join("") || "S";

  const isChatRoute = location.pathname.startsWith("/chat");

  const renderMobileLink = (item: NavItemSpec) => {
    const Icon = item.icon;
    return (
      <NavLink
        key={item.to}
        to={item.to}
        end={item.end}
        className={({ isActive }) =>
          cn(
            "flex items-center gap-3 rounded-[var(--radius-sm)] px-3 py-2.5 text-[13.5px] font-medium transition-colors",
            isActive
              ? "bg-[var(--surface-elevated)] border border-[var(--border-default)] text-[var(--text-primary)] shadow-[var(--shadow-xs)]"
              : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-hover)]/60 border border-transparent"
          )
        }
      >
        <Icon className="h-[17px] w-[17px] shrink-0" />
        <span>{item.label}</span>
      </NavLink>
    );
  };

  return (
    <div className="relative flex h-screen w-screen flex-col overflow-hidden">
      {/* Top Floating Liquid Glass Navigation Bar with Horizontal Dock Magnification */}
      <TopLiquidDock
        primaryNav={PRIMARY_NAV}
        systemNav={SYSTEM_NAV}
        activeJobsCount={dashData?.processing_documents_count ?? 0}
        theme={theme}
        onToggleTheme={toggleTheme}
        onOpenSearch={() => setSearchOpen(true)}
        onOpenMobileMenu={() => setMobileMenuOpen(true)}
        initials={initials}
        aiConfigured={!!dashData?.ai_chat_configured}
      />

      {/* Mobile Navigation Sheet */}
      <AnimatePresence>
        {mobileMenuOpen && (
          <div className="fixed inset-0 z-50 md:hidden flex justify-end">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setMobileMenuOpen(false)}
              className="absolute inset-0 bg-[var(--surface-overlay)] backdrop-blur-[4px]"
            />
            <motion.aside
              initial={{ x: 280 }}
              animate={{ x: 0 }}
              exit={{ x: 280 }}
              transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              className="relative w-68 h-full bg-[var(--bg-window)] border-l border-[var(--border-default)] flex flex-col shadow-[var(--shadow-lg)]"
            >
              <div className="flex h-16 items-center justify-between px-4 border-b border-[var(--border-subtle)]">
                <button
                  type="button"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    navigate("/");
                  }}
                  className="text-left cursor-pointer"
                  aria-label="ScoreOS Home"
                >
                  <BrandLogo />
                </button>
                <button
                  onClick={() => setMobileMenuOpen(false)}
                  aria-label="Close menu"
                  className="p-1.5 rounded-full text-[var(--text-secondary)] hover:bg-[var(--surface-subtle)]"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <nav className="flex-1 p-3 space-y-5">
                <div className="space-y-1">{PRIMARY_NAV.map(renderMobileLink)}</div>
                <div className="space-y-1 border-t border-[var(--border-subtle)] pt-4">
                  {SYSTEM_NAV.map(renderMobileLink)}
                </div>
              </nav>
            </motion.aside>
          </div>
        )}
      </AnimatePresence>

      {/* Edge-to-Edge Workspace Viewport — scrolls cleanly underneath the Liquid Glass bar */}
      <main
        className={cn(
          "flex-1 w-full",
          isChatRoute ? "overflow-hidden pt-[76px]" : "overflow-y-auto pt-[86px] pb-8"
        )}
      >
        <motion.div
          key={isChatRoute ? "/chat" : location.pathname}
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
          className="h-full"
        >
          <Outlet />
        </motion.div>
      </main>

      <GlobalSearchModal />
      <BackendActivityCenter />
      <ToastViewport />
    </div>
  );
}
