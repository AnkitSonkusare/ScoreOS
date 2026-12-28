export type PyqQuestionType =
  | "mcq"
  | "definition"
  | "short_answer"
  | "long_answer"
  | "numerical"
  | "derivation"
  | "diagram"
  | "comparison"
  | "case_based"
  | "programming"
  | "explanation";

export type PyqDifficulty = "easy" | "medium" | "hard";
export type PyqCognitive = "remember" | "understand" | "apply" | "analyze";
export type PyqSelfRating = "got_it" | "partial" | "missed";

export interface PyqQuestionDraft {
  question_number: string;
  sub_label?: string | null;
  section?: string | null;
  page_number?: number | null;
  question_text: string;
  marks?: number | null;
  question_type: PyqQuestionType;
  difficulty: PyqDifficulty;
  cognitive_level: PyqCognitive;
  unit_id?: string | null;
  topic_id?: string | null;
  solution_notes?: string | null;
}

export interface PyqAuditIssue {
  severity: "error" | "warning" | "info";
  code: string;
  message: string;
  question_index?: number | null;
  auto_fixable?: boolean;
}

export interface PyqDraftOut {
  subject_id: string;
  document_id?: string | null;
  document_name?: string | null;
  title: string;
  exam_name?: string | null;
  exam_year?: number | null;
  semester_label?: string | null;
  total_marks?: number | null;
  duration_minutes?: number | null;
  instructions?: string | null;
  raw_text: string;
  parser_used: string;
  auto_refined?: boolean;
  warnings: string[];
  audit_issues?: PyqAuditIssue[];
  auto_fixes?: string[];
  questions: PyqQuestionDraft[];
}

export interface PyqAuditResponse {
  draft: PyqDraftOut;
  fixes_applied: string[];
  merges_done: number;
}

export interface PyqPaperItem {
  id: string;
  subject_id: string;
  subject_name: string | null;
  document_id: string | null;
  document_name: string | null;
  title: string;
  paper_label?: string | null;
  exam_name: string | null;
  exam_year: number | null;
  semester_label: string | null;
  total_marks: number | null;
  duration_minutes: number | null;
  instructions: string | null;
  status: string;
  parser_used: string;
  question_count: number;
  embedded_count: number;
  extracted_marks_sum?: number;
  printed_marks_sum?: number;
  attemptable_marks?: number | null;
  has_optional_choices?: boolean;
  marks_status?: "exact" | "with_choices" | "incomplete" | "mismatch" | "unknown";
  choice_summary?: string | null;
  audit_issue_count?: number;
  audit_issues?: PyqAuditIssue[];
  verification_status?: string;
  completeness_score?: number | null;
  completeness_issues?: string[];
  verified_question_count?: number;
  needs_review_count?: number;
  created_at: string;
  updated_at: string;
}

export interface PyqQuestionItem {
  id: string;
  paper_id: string;
  paper_title: string | null;
  paper_label?: string | null;
  exam_name: string | null;
  exam_year: number | null;
  document_id: string | null;
  subject_id: string;
  subject_name: string | null;
  unit_id: string | null;
  unit_label: string | null;
  topic_id: string | null;
  topic_title: string | null;
  cluster_id: string | null;
  repeat_count: number;
  match_type: "exact" | "near_duplicate" | "conceptual" | "same_type" | null;
  question_number: string;
  sub_label: string | null;
  section: string | null;
  page_number: number | null;
  question_text: string;
  marks: number | null;
  question_type: PyqQuestionType;
  difficulty: PyqDifficulty;
  cognitive_level: PyqCognitive;
  origin: string;
  solution_notes: string | null;
  is_flagged_revision: boolean;
  is_embedded: boolean;
  missed_count: number;
  attempt_count: number;
  last_rating: PyqSelfRating | null;
  review_status?: string;
  extraction_confidence?: number | null;
  field_warnings?: string[];
  mapped_topics?: {
    id: string;
    unit_id: string | null;
    unit_label: string | null;
    topic_id: string | null;
    topic_title: string | null;
    subtopic_id: string | null;
    subtopic_title: string | null;
    is_primary: boolean;
    confidence: number;
    mapping_source: string;
  }[];
  created_at: string;
}

export interface PyqClusterEvidenceItem {
  question_id: string;
  paper_id: string;
  paper_title: string;
  paper_label?: string | null;
  exam_name?: string | null;
  exam_year: number | null;
  question_number: string;
  sub_label: string | null;
  marks: number | null;
  page_number: number | null;
  document_id: string | null;
  question_text: string;
}

export interface PyqTopicOverlapItem {
  topic_id: string;
  topic_title: string;
  unit_label: string | null;
  distinct_papers_count: number;
  total_marks: number;
  appearances: {
    question_id: string;
    paper_id: string;
    paper_label: string;
    question_number: string;
    sub_label: string | null;
    marks: number | null;
  }[];
}

export interface PyqPaperStat {
  paper_id: string;
  paper_label: string;
  paper_title: string;
  question_count: number;
  total_marks: number;
}

export interface PyqClusterItem {
  id: string;
  subject_id: string;
  subject_name: string | null;
  canonical_question: string;
  match_type: "exact" | "near_duplicate" | "conceptual" | "same_type";
  occurrence_count: number;
  distinct_papers_count?: number;
  year_span: string | null;
  total_marks_seen: number;
  questions: PyqClusterEvidenceItem[];
}

export interface PyqAnalyticsResponse {
  subject_id: string | null;
  papers_count: number;
  questions_count: number;
  embedded_count: number;
  repeated_clusters_count: number;
  same_question_clusters_count?: number;
  same_type_clusters_count?: number;
  repeated_questions_count: number;
  flagged_count: number;
  untested_topics_count: number;
  priority_note: string;
  by_unit: { unit_id: string | null; unit_label: string; question_count: number; total_marks: number }[];
  by_year: { year: string; question_count: number; total_marks: number }[];
  by_paper?: PyqPaperStat[];
  by_type: { question_type: string; label: string; count: number; total_marks: number }[];
  top_topics: {
    topic_id: string | null;
    topic_title: string;
    unit_label: string | null;
    question_count: number;
    total_marks: number;
    latest_year: number | null;
    repeat_hits: number;
    has_open_gap: boolean;
    priority_score: number;
  }[];
  repeated_topics?: PyqTopicOverlapItem[];
  untested_topics: {
    topic_id: string;
    topic_title: string;
    unit_id: string;
    unit_label: string;
  }[];
  clusters: PyqClusterItem[];
}
