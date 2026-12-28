export type ReviewStatus = "needs_review" | "verified" | "flagged" | "rejected";
export type DataSufficiency = "insufficient_data" | "limited" | "moderate" | "strong";
export type Trajectory = "rising" | "consistent" | "cooling" | "one_off" | "insufficient_data";
export type PrepPriority = "High" | "Medium" | "Low";
export type MistakeCategory =
  | "conceptual"
  | "formula"
  | "calculation"
  | "incomplete_answer"
  | "missing_keywords"
  | "poor_presentation"
  | "time_management";

export const MISTAKE_OPTIONS: { value: MistakeCategory; label: string }[] = [
  { value: "conceptual", label: "Conceptual mistake" },
  { value: "formula", label: "Formula mistake" },
  { value: "calculation", label: "Calculation mistake" },
  { value: "incomplete_answer", label: "Incomplete answer" },
  { value: "missing_keywords", label: "Missing keywords" },
  { value: "poor_presentation", label: "Poor presentation" },
  { value: "time_management", label: "Time management" },
];

export interface PyqTopicMapping {
  id: string;
  question_id: string;
  unit_id: string | null;
  unit_label: string | null;
  topic_id: string | null;
  topic_title: string | null;
  subtopic_id: string | null;
  subtopic_title: string | null;
  is_primary: boolean;
  confidence: number;
  mapping_source: "auto" | "manual";
}

export interface PyqMappingHistoryItem {
  id: string;
  question_id: string;
  action: string;
  unit_id: string | null;
  topic_id: string | null;
  topic_title: string | null;
  subtopic_id: string | null;
  subtopic_title: string | null;
  source: string;
  note: string | null;
  created_at: string;
}

export interface PyqReviewQueueItem {
  id: string;
  paper_id: string;
  paper_label: string;
  document_id: string | null;
  document_name: string | null;
  exam_year: number | null;
  question_number: string;
  sub_label: string | null;
  section: string | null;
  page_number: number | null;
  preview_url: string | null;
  question_text: string;
  raw_excerpt: string | null;
  marks: number | null;
  question_type: string;
  difficulty: string;
  cognitive_level: string;
  review_status: ReviewStatus;
  extraction_confidence: number;
  field_confidence: Record<string, number>;
  field_warnings: string[];
  unit_id: string | null;
  topic_id: string | null;
  mapped_topics: PyqTopicMapping[];
}

export interface PyqPaperVerification {
  paper_id: string;
  paper_label: string;
  verification_status: "needs_review" | "verified" | "incomplete" | "flagged";
  completeness_score: number;
  total_questions: number;
  verified_questions: number;
  needs_review_questions: number;
  flagged_questions: number;
  extracted_marks_sum: number;
  total_marks: number | null;
  issues: string[];
}

export interface PyqDuplicatePair {
  id: string;
  match_type: "exact" | "near_duplicate" | "conceptual";
  lexical_score: number;
  semantic_score: number | null;
  combined_score: number;
  shared_terms: string[];
  question_a: {
    question_id: string;
    paper_id: string;
    paper_label: string;
    document_id: string | null;
    exam_year: number | null;
    page_number: number | null;
    question_number: string;
    sub_label: string | null;
    marks: number | null;
    question_text: string;
  };
  question_b: {
    question_id: string;
    paper_id: string;
    paper_label: string;
    document_id: string | null;
    exam_year: number | null;
    page_number: number | null;
    question_number: string;
    sub_label: string | null;
    marks: number | null;
    question_text: string;
  };
}

export interface PyqCoverageItem {
  topic_id: string;
  topic_title: string;
  unit_id: string | null;
  unit_label: string | null;
  parent_topic_id: string | null;
  in_pyq: boolean;
  in_resources: boolean;
  pyq_appearances: number;
  pyq_marks_total: number;
  resource_chunks: number;
  bucket: "tested_and_covered" | "tested_missing_resources" | "covered_untested" | "missing_both";
}

export interface PyqUnitCoverage {
  unit_id: string;
  unit_label: string;
  syllabus_topics: number;
  pyq_topics: number;
  resource_topics: number;
  missing_in_resources: PyqCoverageItem[];
  in_resources_untested: PyqCoverageItem[];
  tested_and_covered: PyqCoverageItem[];
  missing_both: PyqCoverageItem[];
}

export interface PyqMarksBucket {
  label: string;
  count: number;
  total_marks: number;
}

export interface PyqEvolutionStep {
  question_id: string;
  paper_id: string;
  paper_label: string;
  exam_year: number | null;
  question_number: string;
  sub_label: string | null;
  marks: number | null;
  question_type: string;
  cognitive_level: string;
  command_word: string | null;
  question_text: string;
}

export interface PyqEvolutionChain {
  topic_id: string;
  topic_title: string;
  unit_label: string | null;
  pattern_kind:
    | "depth_escalation"
    | "marks_shift"
    | "format_shift"
    | "numerical_variation"
    | "concept_combination"
    | "reworded_repeat"
    | "recurring_concept";
  summary: string;
  distinct_papers: number;
  steps: PyqEvolutionStep[];
}

export interface PyqSetterPatterns {
  data_sufficiency: DataSufficiency;
  papers_analyzed: number;
  questions_analyzed: number;
  note: string;
  command_words: { word: string; count: number }[];
  question_types: { type: string; label: string; count: number }[];
  marks_buckets: PyqMarksBucket[];
  theory_pct: number;
  numerical_applied_pct: number;
  difficulty_distribution: { level: string; count: number }[];
  cognitive_distribution: { level: string; count: number }[];
  combined_topics: {
    topic_a_title: string;
    topic_b_title: string;
    co_occurrence_count: number;
    paper_labels: string[];
  }[];
  choice_pattern_papers: number;
  sections_seen: string[];
}

export interface PyqTopicTrend {
  topic_id: string;
  topic_title: string;
  unit_label: string | null;
  trajectory: Trajectory;
  appearances: number;
  distinct_papers: number;
  years_observed: number[];
  total_marks: number;
  avg_marks: number;
  early_marks: number | null;
  recent_marks: number | null;
  rationale: string;
}

export interface PyqTrends {
  data_sufficiency: DataSufficiency;
  papers_analyzed: number;
  years_span: number[];
  note: string;
  topic_trends: PyqTopicTrend[];
  type_shifts_by_year: Record<string, Record<string, number>>;
  marks_matrix: {
    topic_id: string;
    topic_title: string;
    by_year: Record<string, number>;
    marks_by_year: Record<string, number>;
  }[];
  evolution_chains: PyqEvolutionChain[];
  setter_patterns: PyqSetterPatterns;
}

export interface PyqPerformanceSummary {
  total_attempts: number;
  unique_questions_attempted: number;
  avg_score_pct: number | null;
  avg_time_seconds: number | null;
  avg_confidence: number | null;
  mistake_breakdown: { category: string; label: string; count: number; share_pct: number }[];
  topic_mastery: {
    topic_id: string;
    topic_title: string;
    unit_label: string | null;
    attempts: number;
    mastery_pct: number;
    dominant_mistake: string | null;
    dominant_mistake_label: string | null;
    avg_time_seconds: number | null;
  }[];
  personalized_insights: string[];
}

export interface PyqPredictionEvidence {
  papers_analyzed: number;
  appearances: number;
  distinct_papers: number;
  years_observed: number[];
  marks_distribution: number[];
  confidence_level: "insufficient_data" | "low" | "medium" | "high";
  missing_data_note: string | null;
}

export interface PyqTopicStrategyItem {
  topic_id: string;
  topic_title: string;
  unit_label: string | null;
  historical_probability: number | null;
  historical_label: string;
  trend_estimate: Trajectory;
  trend_note: string;
  preparation_priority: PrepPriority;
  priority_score: number;
  reason: string;
  recommended_action: string;
  mastery_pct: number | null;
  dominant_mistake: string | null;
  in_resources: boolean;
  is_untested_syllabus: boolean;
  evidence: PyqPredictionEvidence;
}

export interface PyqStrategy {
  subject_id: string | null;
  days_until_exam: number | null;
  available_study_hours: number | null;
  data_sufficiency: DataSufficiency;
  sufficiency_note: string;
  items: PyqTopicStrategyItem[];
}

export interface PyqExamIntelligenceBrief {
  subject_id: string;
  data_hash: string;
  model_used: string;
  cached: boolean;
  verified_claims_ok: boolean;
  unverified_numbers: string[];
  data_sufficiency: string;
  headline: string;
  five_question_brief: Record<string, string>;
  cards: {
    title: string;
    detail: string;
    cited_refs: string[];
    category: "asked" | "pattern" | "coverage" | "weakness" | "action";
  }[];
  generated_at: string;
}

export interface PyqIntelligenceOverview {
  subject_id: string | null;
  analytics_version: number;
  verified_only: boolean;
  data_hash: string;
  papers_count: number;
  verified_papers_count: number;
  questions_count: number;
  verified_questions_count: number;
  needs_review_count: number;
  duplicate_pairs_count: number;
  coverage_summary: Record<string, number>;
  unit_coverage: PyqUnitCoverage[];
  marks_buckets: PyqMarksBucket[];
  duplicates: PyqDuplicatePair[];
  trends: PyqTrends;
  performance: PyqPerformanceSummary;
  strategy: PyqStrategy;
}
