export type NotesQuality = "rich" | "available" | "thin" | "missing";

export interface CoachDataWarning {
  code: string;
  severity: "high" | "medium" | "low";
  message: string;
  action_label: string;
  paper_id: string | null;
  question_id: string | null;
  fix_kind: "edit_paper" | "fix_question";
}

export interface CoachTopicRecommendation {
  topic_id: string;
  topic_title: string;
  unit_id: string | null;
  unit_label: string | null;
  bucket: "must_master" | "blind_spot" | "already_safe";
  priority_score: number;
  papers_seen: number;
  papers_analyzed: number;
  marks_total: number;
  marks_share_pct: number;
  attempt_count: number;
  mastery_pct: number | null;
  dominant_mistake: string | null;
  notes_quality: NotesQuality;
  notes_files_count: number;
  notes_chunks_count: number;
  is_untested_syllabus: boolean;
  has_open_gap: boolean;
  reasons: string[];
  recommended_action: string;
}

export interface CoachStartHere {
  must_master: CoachTopicRecommendation[];
  blind_spots: CoachTopicRecommendation[];
  already_safe: CoachTopicRecommendation[];
  safe_gate_note: string;
}

export interface CoachUnitMarksItem {
  unit_id: string;
  unit_label: string;
  marks_total: number;
  marks_share_pct: number;
  question_count: number;
  papers_with_unit: number;
  notes_quality: NotesQuality;
  notes_files_count: number;
  notes_chunks_count: number;
}

export interface CoachMarksDistribution {
  headline: string;
  papers_analyzed: number;
  total_assessed_marks: number;
  has_optional_choice: boolean;
  choice_note: string | null;
  mapping_completeness_pct: number;
  unmapped_questions_count: number;
  units: CoachUnitMarksItem[];
}

export interface CoachWarningSource {
  question_id: string;
  paper_id: string;
  paper_label: string;
  question_number: string;
  sub_label: string | null;
  marks: number | null;
  cognitive_level: string;
  question_type: string;
  question_text: string;
}

export interface CoachExaminerWarning {
  id: string;
  kind: "depth_escalation" | "numerical_variation" | "format_shift" | "concept_combination";
  title: string;
  explanation: string;
  advice: string;
  topic_id: string | null;
  topic_title: string | null;
  unit_id: string | null;
  sources: CoachWarningSource[];
}

export interface CoachTimeBudget {
  has_paper_timing: boolean;
  recommended_minutes_per_mark: number | null;
  raw_minutes_per_mark: number | null;
  paper_reference: string | null;
  caveat: string | null;
  timed_attempts_count: number;
  min_attempts_required: number;
  pacing_unlocked: boolean;
  actual_avg_minutes_per_mark: number | null;
  delta_minutes_per_mark: number | null;
  pacing_feedback: string | null;
}

export interface CoachMistakeFix {
  category: string;
  label: string;
  count: number;
  advice: string;
  affected_topics: string[];
}

export interface CoachPersonalCoaching {
  total_attempts: number;
  min_attempts_required: number;
  coaching_unlocked: boolean;
  unlock_message: string;
  avg_score_pct: number | null;
  time_budget: CoachTimeBudget;
  mark_leaks: CoachMistakeFix[];
}

export interface PyqCoachResponse {
  subject_id: string | null;
  subject_name: string | null;
  summary: {
    papers_count: number;
    questions_count: number;
    repeats_count: number;
    days_until_exam: number | null;
    single_paper_mode: boolean;
    summary_line: string;
    repetition_note: string | null;
  };
  data_warnings: CoachDataWarning[];
  start_here: CoachStartHere;
  marks_live: CoachMarksDistribution;
  examiner_warnings: CoachExaminerWarning[];
  coaching: CoachPersonalCoaching;
  target_minutes_per_mark_by_paper: Record<string, number>;
}

export interface GamePlanPick {
  topic: string;
  why_it_matters: string;
  source_basis: "pyq_and_syllabus" | "syllabus_inference" | "weak_spot" | "blind_spot";
  action_tip: string;
}

export interface GamePlanResponse {
  subject_id: string;
  model_used: string;
  cached: boolean;
  single_paper_mode: boolean;
  verified_claims_ok: boolean;
  unverified_numbers: string[];
  headline: string;
  tonight_order: string[];
  important_topics: GamePlanPick[];
  watch_outs: string[];
  generated_at: string;
}
