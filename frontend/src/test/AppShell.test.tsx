import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { BrandLogo } from "@/components/common/BrandLogo";
import { ProcessingStatusBadge } from "@/components/common/StatusIndicators";
import { ModulesPage } from "@/modules/modules-manager/ModulesPage";
import { formatBytes } from "@/utils/format";

describe("ScoreOS UI fundamentals", () => {
  it("renders BrandLogo identity", () => {
    render(<BrandLogo />);
    expect(screen.getByText("ScoreOS")).toBeInTheDocument();
    expect(screen.getByText("Academic OS")).toBeInTheDocument();
  });

  it("maps processing status accurately", () => {
    const { rerender } = render(<ProcessingStatusBadge status="completed" />);
    expect(screen.getByText("Indexed")).toBeInTheDocument();

    rerender(<ProcessingStatusBadge status="failed" />);
    expect(screen.getByText("Failed")).toBeInTheDocument();

    rerender(<ProcessingStatusBadge status="extracting" />);
    expect(screen.getByText("Extracting")).toBeInTheDocument();
  });

  it("formats byte sizes cleanly", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MB");
  });

  it("renders ModulesPage with core and planned modules from API", async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => [
        {
          id: "academic_workspace",
          name: "Academic Workspace",
          description: "Manage subjects and syllabi.",
          category: "core",
          phase: 1,
          version: "0.1.0",
          is_core: true,
          is_implemented: true,
          default_enabled: true,
          dependencies: [],
          routes: ["/workspace"],
          capabilities: ["subjects"],
          enabled: true,
          status_label: "Core · Active",
        },
        {
          id: "pyq_intelligence",
          name: "PYQ Intelligence",
          description: "Analyze previous-year papers.",
          category: "intelligence",
          phase: 3,
          version: "0.1.0",
          is_core: false,
          is_implemented: false,
          default_enabled: false,
          dependencies: ["document_library"],
          routes: ["/modules/pyq-intelligence"],
          capabilities: ["question_extraction"],
          enabled: false,
          status_label: "Planned · Phase 3",
        },
      ],
    }) as unknown as typeof fetch;

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <ModulesPage />
        </MemoryRouter>
      </QueryClientProvider>
    );

    expect(await screen.findByText("Academic Workspace")).toBeInTheDocument();
    expect(screen.getByText("Core · Active")).toBeInTheDocument();
    expect(screen.getByText("PYQ Intelligence")).toBeInTheDocument();
    expect(screen.getByText("Planned · Phase 3")).toBeInTheDocument();
  });
});
