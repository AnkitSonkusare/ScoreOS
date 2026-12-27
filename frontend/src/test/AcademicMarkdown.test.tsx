import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import { AcademicMarkdown, normalizeAcademicMarkdown } from "@/components/common/AcademicMarkdown";
import type { Citation } from "@/types/api";

describe("AcademicMarkdown formatting hygiene", () => {
  it("renders GFM table containing Dirac ket and norm pipes inside inline math as a real HTML table", () => {
    const md = [
      "| Wavefunction ($\\psi$) | Qubit ($|\\psi\\rangle$) |",
      "|---|---|",
      "| Position ka function [3] | Two-state system |",
      "| Complex: real + imaginary [3] | Complex amplitudes $\\alpha, \\beta$ |",
      "| $|\\psi|^2$ = probability density [3] | $|\\alpha|^2, |\\beta|^2$ = probabilities |",
      "| $\\int|\\psi|^2 dx = 1$ [3] | $|\\alpha|^2 + |\\beta|^2 = 1$ |",
      "| Measurement → probabilistic [3] | Measurement → collapse to 0 or 1 |",
    ].join("\n");

    const cite: Citation = {
      id: "c3",
      citation_index: 3,
      document_id: "d1",
      chunk_id: "k1",
      filename: "quantum_notes.pdf",
      subject_name: "Quantum Computing",
      page_number: 4,
      section_title: "Wavefunction",
      excerpt: "Normalisation condition.",
      score: 0.9,
      source_type: "hybrid",
    };

    const { container } = render(<AcademicMarkdown content={md} citations={[cite]} />);
    const table = container.querySelector("table");
    expect(table).not.toBeNull();
    expect(container.querySelectorAll("thead th").length).toBe(2);
    expect(container.querySelectorAll("tbody tr").length).toBe(5);
    expect(container.querySelectorAll(".katex").length).toBeGreaterThanOrEqual(5);
    expect(container.querySelectorAll("button[aria-label^='Source 3:']").length).toBe(5);
    expect(container.textContent).not.toContain("|---|");
  });

  it("repairs collapsed single-line Markdown tables", () => {
    const collapsed = "| A | B | |---|---| | 1 | 2 | | 3 | 4 |";
    const { container } = render(<AcademicMarkdown content={collapsed} />);
    expect(container.querySelector("table")).not.toBeNull();
    expect(container.querySelectorAll("tbody tr").length).toBe(2);
  });

  it("hoists \\text{ [N]} citations outside display math blocks", () => {
    const raw = "$$v_p = \\frac{\\omega}{k}, \\qquad k = \\frac{2\\pi}{\\lambda} \\text{ [1]}$$";
    const norm = normalizeAcademicMarkdown(raw);
    expect(norm).toContain("$$\n");
    expect(norm).not.toMatch(/\$\$[\s\S]*\\text\{\s*\[1\]\s*\}[\s\S]*\$\$/);
    expect(norm.trim().endsWith("[1]")).toBe(true);
  });

  it("wraps bare LaTeX math environments and preserves fenced code blocks untouched", () => {
    const raw = [
      "\\begin{bmatrix} 1 & 0 \\\\ 0 & 1 \\end{bmatrix}",
      "",
      "```python",
      "| not a table |",
      "x = '$|a|$'",
      "```",
    ].join("\n");
    const norm = normalizeAcademicMarkdown(raw);
    expect(norm).toContain("$$\n\\begin{bmatrix}");
    expect(norm).toContain("| not a table |");
    expect(norm).toContain("x = '$|a|$'");
  });
});
