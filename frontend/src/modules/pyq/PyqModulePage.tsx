import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Select } from "@/components/ui/FormControls";
import { PyqIntelligenceView } from "@/modules/pyq/PyqIntelligenceView";
import { api } from "@/services/apiClient";
import type { Subject } from "@/types/api";

export function PyqModulePage() {
  const [selectedSubjectId, setSelectedSubjectId] = useState("");
  const { data: subjects = [] } = useQuery({
    queryKey: ["subjects"],
    queryFn: () => api.get<Subject[]>("/subjects"),
  });

  return (
    <div className="mx-auto max-w-[1260px] px-6 sm:px-8 py-7 space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.08em] text-[var(--text-tertiary)]">
            ScoreOS · Exam Preparation Command Center
          </p>
          <h2 className="mt-1 font-[var(--font-display)] text-[26px] font-semibold tracking-[-0.03em] text-[var(--text-primary)]">
            PYQ Exam Coach
          </h2>
          <p className="mt-1 text-[13px] text-[var(--text-secondary)] max-w-2xl">
            Clear guidance on what to study next, what keeps repeating, how examiners twist questions, and where to fix weak spots.
          </p>
        </div>

        <Select
          aria-label="Filter subject"
          value={selectedSubjectId}
          onChange={(e) => setSelectedSubjectId(e.target.value)}
          className="h-9 w-[290px] max-w-full"
        >
          <option value="">All subjects</option>
          {subjects.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </Select>
      </div>

      <PyqIntelligenceView subjectId={selectedSubjectId || undefined} />
    </div>
  );
}
