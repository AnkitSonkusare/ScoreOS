import { create } from "zustand";

export type ThemeMode = "light" | "dark";

export interface ToastItem {
  id: string;
  title: string;
  description?: string;
  variant: "info" | "success" | "warning" | "error";
}

export interface ActiveBackendTask {
  id: string;
  kind: "upload" | "processing" | "chat" | "reindex" | "backup" | "pyq";
  title: string;
  filename?: string;
  stageKey: string;
  stageMessage: string;
  progress: number; // 0-100
  bytesLoaded?: number;
  bytesTotal?: number;
  warnings?: string[];
  error?: string | null;
  done?: boolean;
  startedAt?: number;
  finishedAt?: number;
  durationMs?: number;
  techMeta?: Record<string, string | number | undefined>;
}

interface AppState {
  theme: ThemeMode;
  sidebarCollapsed: boolean;
  mobileMenuOpen: boolean;
  searchOpen: boolean;
  toasts: ToastItem[];
  activeTask: ActiveBackendTask | null;
  processModalOpen: boolean;
  setTheme: (theme: ThemeMode) => void;
  toggleTheme: () => void;
  toggleSidebar: () => void;
  setMobileMenuOpen: (open: boolean) => void;
  setSearchOpen: (open: boolean) => void;
  pushToast: (toast: Omit<ToastItem, "id">) => void;
  dismissToast: (id: string) => void;
  setActiveTask: (task: ActiveBackendTask | null) => void;
  patchActiveTask: (patch: Partial<ActiveBackendTask>) => void;
  setProcessModalOpen: (open: boolean) => void;
}

const storedTheme = (typeof window !== "undefined" && localStorage.getItem("scoreos-theme")) as ThemeMode | null;
const initialTheme: ThemeMode = storedTheme === "dark" ? "dark" : "light";

function applyThemeClass(theme: ThemeMode) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.classList.add("theme-switching");
  if (theme === "dark") root.classList.add("dark");
  else root.classList.remove("dark");
  const fav = document.getElementById("app-favicon") as HTMLLinkElement | null;
  if (fav) {
    fav.href = theme === "dark" ? "/brand/favicon-dark.png" : "/brand/favicon-light.png";
  }
  void root.offsetHeight;
  window.requestAnimationFrame(() => {
    root.classList.remove("theme-switching");
  });
  try {
    localStorage.setItem("scoreos-theme", theme);
  } catch {
    // ignore storage errors
  }
}

applyThemeClass(initialTheme);

export const useAppStore = create<AppState>((set) => ({
  theme: initialTheme,
  sidebarCollapsed: true,
  mobileMenuOpen: false,
  searchOpen: false,
  toasts: [],
  activeTask: null,
  processModalOpen: false,
  setTheme: (theme) => {
    applyThemeClass(theme);
    set({ theme });
  },
  toggleTheme: () =>
    set((s) => {
      const next: ThemeMode = s.theme === "light" ? "dark" : "light";
      applyThemeClass(next);
      return { theme: next };
    }),
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
  setMobileMenuOpen: (open) => set({ mobileMenuOpen: open }),
  setSearchOpen: (open) => set({ searchOpen: open }),
  pushToast: (toast) => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    set((s) => ({ toasts: [...s.toasts.slice(-3), { ...toast, id }] }));
    window.setTimeout(() => {
      set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
    }, 4500);
  },
  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  setActiveTask: (task) =>
    set({
      activeTask: task
        ? {
            ...task,
            startedAt: task.startedAt ?? Date.now(),
            finishedAt: task.finishedAt ?? (task.done || task.error ? Date.now() : undefined),
          }
        : null,
    }),
  patchActiveTask: (patch) =>
    set((s) => {
      if (!s.activeTask) return { activeTask: null };
      const isFinishing = Boolean(patch.done || patch.error);
      return {
        activeTask: {
          ...s.activeTask,
          ...patch,
          startedAt: patch.startedAt ?? s.activeTask.startedAt ?? Date.now(),
          finishedAt:
            patch.finishedAt ??
            s.activeTask.finishedAt ??
            (isFinishing ? Date.now() : undefined),
        },
      };
    }),
  setProcessModalOpen: (open) => set({ processModalOpen: open }),
}));
