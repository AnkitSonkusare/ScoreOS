import { lazy, Suspense } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { ErrorBoundary } from "@/components/common/ErrorBoundary";
import { AppShell } from "@/layouts/AppShell";

const HomePage = lazy(() =>
  import("@/modules/home/HomePage").then((m) => ({ default: m.HomePage }))
);
const DashboardPage = lazy(() =>
  import("@/modules/dashboard/DashboardPage").then((m) => ({ default: m.DashboardPage }))
);
const WorkspacePage = lazy(() =>
  import("@/modules/workspace/WorkspacePage").then((m) => ({ default: m.WorkspacePage }))
);
const SubjectDetailPage = lazy(() =>
  import("@/modules/workspace/SubjectDetailPage").then((m) => ({ default: m.SubjectDetailPage }))
);
const LibraryPage = lazy(() =>
  import("@/modules/library/LibraryPage").then((m) => ({ default: m.LibraryPage }))
);
const ChatPage = lazy(() =>
  import("@/modules/chat/ChatPage").then((m) => ({ default: m.ChatPage }))
);
const ModulesPage = lazy(() =>
  import("@/modules/modules-manager/ModulesPage").then((m) => ({ default: m.ModulesPage }))
);
const PyqModulePage = lazy(() =>
  import("@/modules/pyq/PyqModulePage").then((m) => ({ default: m.PyqModulePage }))
);
const SettingsPage = lazy(() =>
  import("@/modules/settings/SettingsPage").then((m) => ({ default: m.SettingsPage }))
);

function RouteLoadingState() {
  return (
    <div className="flex h-[55vh] w-full flex-col items-center justify-center gap-3 px-6 text-center">
      <div className="h-9 w-9 rounded-full border-2 border-[var(--border-default)] border-t-[var(--accent-primary)] animate-spin" />
      <p className="text-[12.5px] font-medium text-[var(--text-secondary)]">Loading view…</p>
    </div>
  );
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 10_000,
    },
  },
});

export default function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <Suspense fallback={<RouteLoadingState />}>
            <Routes>
              <Route element={<AppShell />}>
                <Route path="/" element={<HomePage />} />
                <Route path="/home" element={<Navigate to="/" replace />} />
                <Route path="/dashboard" element={<DashboardPage />} />
                <Route path="/workspace" element={<WorkspacePage />} />
                <Route path="/workspace/:subjectId" element={<SubjectDetailPage />} />
                <Route path="/library" element={<LibraryPage />} />
                <Route path="/learn" element={<Navigate to="/workspace" replace />} />
                <Route path="/chat" element={<ChatPage />} />
                <Route path="/chat/:conversationId" element={<ChatPage />} />
                <Route path="/modules" element={<ModulesPage />} />
                <Route path="/modules/pyq-intelligence" element={<PyqModulePage />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Route>
            </Routes>
          </Suspense>
        </BrowserRouter>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
