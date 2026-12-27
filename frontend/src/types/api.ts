export interface Semester {
  id: string;
  name: string;
  academic_year: string | null;
  is_current: boolean;
  sort_order: number;
  subject_count: number;
  created_at: string;
  updated_at: string;
}

export type SubjectColorToken =
  | "cobalt"
  | "teal"
  | "slate"
  | "emerald"
  | "amber"
  | "rose"
  | "indigo";

export type TopicStatus = "not_started" | "in_progress" | "completed" | "needs_revision";

export interface SyllabusTopic {
  id: string;
  subject_id: string;
  unit_id: string;
  parent_topic_id: string | null;
  title: string;
  description: string | null;
  status: TopicStatus;
  sort_order: number;
  document_count: number;
  last_studied_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SyllabusUnit {
  id: string;
  subject_id: string;
  unit_number: number;
  title: string;
  description: string | null;
  weightage: number | null;
  sort_order: number;
  topics: SyllabusTopic[];
  created_at: string;
  updated_at: string;
}

export interface Subject {
  id: string;
  semester_id: string | null;
  semester_name: string | null;
  name: string;
  code: string | null;
  description: string | null;
  color_token: SubjectColorToken;
  credits: number | null;
  max_marks: number | null;
  internal_marks_max: number | null;
  external_marks_max: number | null;
  exam_date: string | null;
  exam_info: string | null;
  target_marks: number | null;
  unit_count: number;
  topic_count: number;
  completed_topic_count: number;
  document_count: number;
  indexed_document_count: number;
  last_accessed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SubjectDetail extends Subject {
  units: SyllabusUnit[];
}

export interface DocumentItem {
  id: string;
  subject_id: string | null;
  subject_name: string | null;
  unit_id: string | null;
  topic_id: string | null;
  original_filename: string;
  mime_type: string;
  file_ext: string;
  file_size: number;
  sha256_hash: string;
  category: string;
  page_count: number;
  word_count: number;
  chunk_count: number;
  asset_count: number;
  status: string;
  progress: number;
  embedding_status: string;
  vision_used: boolean;
  vision_engine: string | null;
  error_message: string | null;
  warnings: string[];
  metadata: Record<string, unknown>;
  uploaded_at: string;
  processed_at: string | null;
  processing_ms?: number | null;
  updated_at: string;
}

export interface DocumentListResponse {
  items: DocumentItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface DocumentUploadResponse {
  results: {
    filename: string;
    status: "accepted" | "duplicate" | "rejected";
    document: DocumentItem | null;
    duplicate_of_id: string | null;
    message: string | null;
  }[];
  accepted_count: number;
  duplicate_count: number;
  rejected_count: number;
}

export interface DocumentPageItem {
  id: string;
  page_number: number;
  text_content: string;
  tables: { index: number; rows: number; markdown: string }[];
  preview_url: string | null;
  extraction_method: string;
  confidence: number | null;
  has_images: boolean;
  has_tables: boolean;
  duration_ms?: number | null;
  error_message: string | null;
}

export interface DocumentChunkItem {
  id: string;
  page_number: number | null;
  chunk_index: number;
  section_title: string | null;
  chunk_type: string;
  content: string;
  token_estimate: number;
  is_embedded: boolean;
  embedding_model: string | null;
}

export interface DocumentAssetItem {
  id: string;
  page_number: number | null;
  asset_type: string;
  mime_type: string;
  width: number | null;
  height: number | null;
  caption: string | null;
  url: string;
}

export interface ProcessingJob {
  id: string;
  document_id: string;
  document_name: string | null;
  job_type: string;
  status: string;
  progress: number;
  stage_message: string | null;
  error_message: string | null;
  attempts: number;
  started_at: string | null;
  completed_at: string | null;
  duration_ms?: number | null;
  created_at: string;
  updated_at: string;
}

export interface RetrievedChunk {
  chunk_id: string;
  document_id: string;
  filename: string;
  subject_id: string | null;
  subject_name: string | null;
  unit_id: string | null;
  topic_id: string | null;
  page_number: number | null;
  section_title: string | null;
  chunk_type: string;
  content: string;
  excerpt: string;
  score: number;
  keyword_score: number | null;
  vector_score: number | null;
  source_type: "hybrid" | "vector" | "keyword";
}

export interface RetrievalInfo {
  mode_used: "hybrid" | "fts5_only" | "vector_only" | "none";
  semantic_available: boolean;
  semantic_reason: string | null;
  total_candidates: number;
  returned_count: number;
}

export interface SearchResponse {
  query: string;
  results: RetrievedChunk[];
  retrieval_info: RetrievalInfo;
}

export type QuickSearchItemType =
  | "page"
  | "action"
  | "semester"
  | "subject"
  | "unit"
  | "topic"
  | "document"
  | "content"
  | "conversation"
  | "message"
  | "provider"
  | "module"
  | "backup";

export interface QuickSearchItem {
  id: string;
  type: QuickSearchItemType;
  title: string;
  subtitle: string | null;
  href: string;
  meta: string | null;
}

export interface QuickSearchResponse {
  query: string;
  semesters?: QuickSearchItem[];
  subjects: QuickSearchItem[];
  units?: QuickSearchItem[];
  topics: QuickSearchItem[];
  documents: QuickSearchItem[];
  content_hits?: QuickSearchItem[];
  conversations?: QuickSearchItem[];
  messages?: QuickSearchItem[];
  providers?: QuickSearchItem[];
  modules?: QuickSearchItem[];
  backups?: QuickSearchItem[];
}

export type ProviderType =
  | "local_fastembed"
  | "openai"
  | "anthropic"
  | "gemini"
  | "groq"
  | "openrouter"
  | "deepseek"
  | "mistral"
  | "nvidia_nim"
  | "ollama"
  | "lm_studio"
  | "openai_compatible";

export interface AIProvider {
  id: string;
  name: string;
  provider_type: ProviderType;
  base_url: string;
  has_api_key: boolean;
  api_key_hint: string | null;
  chat_model: string | null;
  image_model: string | null;
  embedding_model: string | null;
  temperature: number;
  max_tokens: number;
  timeout_seconds: number;
  is_default_chat: boolean;
  is_default_image: boolean;
  is_default_embedding: boolean;
  is_local: boolean;
  is_enabled: boolean;
  last_status: "untested" | "connected" | "error";
  last_error: string | null;
  last_tested_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SlotRouting {
  role: "text" | "image" | "embedding";
  provider_id: string | null;
  provider_name: string | null;
  model: string | null;
  is_local: boolean;
  fallback_label: string | null;
  fallback_provider_id?: string | null;
  fallback_provider_name?: string | null;
  fallback_model?: string | null;
  status: "configured" | "local_fallback" | "fallback_to_text" | "unconfigured";
}

export interface ProviderRoutingSummary {
  text: SlotRouting;
  image: SlotRouting;
  embedding: SlotRouting;
  local_embedding_available: boolean;
  local_embedding_cached: boolean;
  local_embedding_model: string;
}

export interface ProviderTestResult {
  ok: boolean;
  status: "connected" | "error";
  message: string;
  latency_ms: number | null;
  models_found: number;
  chat_ok: boolean | null;
  image_ok: boolean | null;
  embedding_ok: boolean | null;
}

export interface Citation {
  id: string;
  citation_index: number;
  document_id: string | null;
  chunk_id: string | null;
  filename: string;
  subject_name: string | null;
  page_number: number | null;
  section_title: string | null;
  excerpt: string;
  score: number | null;
  source_type: string;
}

export interface MessageAttachment {
  id: string;
  filename: string;
  mime_type: string;
  is_image: boolean;
  url: string;
}

export interface MessageRefItem {
  kind: "document" | "subject" | "unit" | "topic";
  id: string;
  label: string;
  origin: "uploaded" | "tagged";
  meta?: string | null;
  href?: string | null;
}

export interface ChatMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  retrieval_mode: string | null;
  retrieval_count: number;
  model_used: string | null;
  provider_name: string | null;
  insufficient_context: boolean;
  error_message: string | null;
  duration_ms?: number | null;
  citations: Citation[];
  attachments: MessageAttachment[];
  refs?: MessageRefItem[];
  created_at: string;
}

export interface Conversation {
  id: string;
  title: string;
  scope_type: "library" | "subject" | "unit" | "topic";
  subject_id: string | null;
  subject_name: string | null;
  unit_id: string | null;
  unit_title: string | null;
  topic_id: string | null;
  topic_title: string | null;
  is_pinned?: boolean;
  teaching_mode?: TeachingMode;
  session_language?: string | null;
  summary_text?: string | null;
  summary_msg_count?: number;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: ChatMessage[];
  exam_hint?: string | null;
  open_gaps_count?: number;
}

export interface ModuleManifestItem {
  id: string;
  name: string;
  description: string;
  category: "core" | "intelligence" | "assessment" | "analytics" | "productivity";
  phase: number;
  version: string;
  is_core: boolean;
  is_implemented: boolean;
  default_enabled: boolean;
  dependencies: string[];
  routes: string[];
  capabilities: string[];
  enabled: boolean;
  status_label: string;
}

export interface GeneralSettings {
  theme: "light" | "dark" | "system";
  compact_mode: boolean;
  base_system_prompt: string;
  onboarding_completed: boolean;
}

export interface LearnerProfile {
  display_name: string;
  preferred_language: string;
  secondary_language: string | null;
  english_proficiency?: "basic" | "comfortable" | "fluent";
  existing_knowledge_level?: "new_to_subject" | "mixed" | "strong";
  explanation_complexity: "beginner" | "intermediate" | "advanced" | "exam_focused";
  learning_pace: "slow" | "balanced" | "fast";
  teaching_style: "concise" | "detailed" | "step_by_step" | "socratic" | "examples_first";
  exam_orientation: "conceptual" | "balanced" | "marks_focused";
  default_teaching_mode?: TeachingMode;
  academic_goals?: string | null;
  subject_interests?: string | null;
  global_target_marks?: number | null;
  adaptive_enabled?: boolean;
  auto_exam_urgency?: boolean;
  llm_gap_extractor_enabled?: boolean;
  updated_at?: string;
}

export type TeachingMode =
  | "auto"
  | "concept"
  | "exam"
  | "deep"
  | "revision"
  | "numerical"
  | "doubt"
  | "visual"
  | "socratic";

export interface SubjectLearningProfile {
  id: string;
  subject_id: string;
  subject_name: string | null;
  preferred_language: string | null;
  explanation_complexity: "beginner" | "intermediate" | "advanced" | "exam_focused" | null;
  learning_pace: "slow" | "balanced" | "fast" | null;
  teaching_style: "concise" | "detailed" | "step_by_step" | "socratic" | "examples_first" | null;
  exam_orientation: "conceptual" | "balanced" | "marks_focused" | null;
  default_teaching_mode: TeachingMode | null;
  notes: string | null;
  updated_at: string;
}

export interface KnowledgeGapItem {
  id: string;
  subject_id: string | null;
  subject_name: string | null;
  unit_id: string | null;
  topic_id: string | null;
  topic_title: string | null;
  gap_type: "understanding" | "notes_missing";
  concept: string;
  description: string | null;
  source: string;
  severity: "low" | "medium" | "high";
  status: "open" | "improving" | "resolved" | "dismissed";
  hit_count: number;
  last_seen_at: string;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AdaptationSuggestionItem {
  id: string;
  subject_id: string | null;
  subject_name: string | null;
  target_field: string;
  suggested_value: string;
  current_value: string | null;
  reason: string;
  evidence_count: number;
  status: "pending" | "applied" | "dismissed";
  created_at: string;
}

export interface SignalCountItem {
  signal_type: string;
  label: string;
  count: number;
  category: "positive" | "pace" | "style" | "confusion" | "quiz" | "navigation";
}

export interface ObservedPreferenceInsight {
  dimension: string;
  top_signal: string;
  score_pct: number;
  evidence_count: number;
}

export interface AdaptiveOverview {
  profile: LearnerProfile;
  subject_profiles: SubjectLearningProfile[];
  pending_suggestions: AdaptationSuggestionItem[];
  open_gaps_count: number;
  notes_gaps_count: number;
  resolved_gaps_count: number;
  total_signals_30d: number;
  signal_counts: SignalCountItem[];
  observed_insights: ObservedPreferenceInsight[];
  prompt_preview: string;
  prompt_token_estimate: number;
  active_exam_hint: string | null;
  preview_subject_id: string | null;
  preview_subject_name: string | null;
}

export interface UsageHistoryItem {
  id: string;
  purpose: string;
  label: string;
  provider_name: string;
  model: string;
  is_local: boolean;
  subject_name: string | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  tokens_estimated: boolean;
  duration_ms: number;
  created_at: string;
}

export interface UsageStatsResponse {
  window_days: number;
  total_tokens: number;
  input_tokens: number;
  output_tokens: number;
  exact_token_calls: number;
  estimated_token_calls: number;
  total_ai_calls: number;
  total_ai_latency_ms: number;
  avg_chat_latency_ms: number;
  total_doc_processing_ms: number;
  conversations_count: number;
  user_messages_count: number;
  assistant_messages_count: number;
  documents_count: number;
  pages_parsed_count: number;
  by_purpose: {
    purpose: string;
    label: string;
    calls: number;
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    estimated_calls: number;
    duration_ms: number;
  }[];
  by_model: {
    provider_name: string;
    model: string;
    is_local: boolean;
    calls: number;
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    avg_duration_ms: number;
    estimated_calls: number;
  }[];
  by_subject: {
    subject_id: string | null;
    subject_name: string;
    total_tokens: number;
    messages_count: number;
    conversations_count: number;
    open_gaps_count: number;
  }[];
  daily_series: {
    date: string;
    tokens: number;
    ai_calls: number;
  }[];
  recent_history: UsageHistoryItem[];
}

export interface SettingsResponse {
  general: GeneralSettings;
  learner_profile: LearnerProfile;
}

export interface ActivityItem {
  id: string;
  event_type: string;
  entity_type: string | null;
  entity_id: string | null;
  subject_id: string | null;
  title: string;
  detail: string | null;
  created_at: string;
}

export interface StorageStats {
  data_dir: string;
  database_path: string;
  uploads_dir: string;
  qdrant_dir: string;
  backups_dir: string;
  database_bytes: number;
  uploads_bytes: number;
  assets_bytes: number;
  qdrant_bytes: number;
  backups_bytes: number;
  total_bytes: number;
  subjects_count: number;
  documents_count: number;
  chunks_count: number;
  embedded_chunks_count: number;
  vector_store_status: string;
  local_embedding_available?: boolean;
  local_embedding_cached?: boolean;
}

export interface BackupItem {
  filename: string;
  size_bytes: number;
  created_at: string;
  download_url: string;
}

export interface DashboardSummary {
  subjects_count: number;
  documents_count: number;
  indexed_documents_count: number;
  processing_documents_count: number;
  failed_documents_count: number;
  topics_count: number;
  completed_topics_count: number;
  chunks_count: number;
  embedded_chunks_count: number;
  current_semester: { id: string; name: string; academic_year: string | null } | null;
  recent_subjects: Subject[];
  recent_documents: DocumentItem[];
  active_jobs: ProcessingJob[];
  recent_activity: ActivityItem[];
  doc_type_breakdown: { file_ext: string; count: number }[];
  ai_chat_configured: boolean;
  ai_chat_provider_name: string | null;
  ai_chat_model: string | null;
  embedding_configured: boolean;
  embedding_provider_name: string | null;
  embedding_model: string | null;
}

export interface HealthInfo {
  status: string;
  app: string;
  version: string;
  database_ok: boolean;
  vector_store_status: string;
}

export interface SyllabusUnitDraft {
  unit_number: number;
  title: string;
  description?: string | null;
  weightage?: number | null;
  topics: string[];
}

export interface SyllabusDraftOut {
  subject_id?: string | null;
  subject_name: string;
  code?: string | null;
  semester_id?: string | null;
  credits?: number | null;
  max_marks?: number | null;
  internal_marks_max?: number | null;
  external_marks_max?: number | null;
  exam_info?: string | null;
  description?: string | null;
  document_id?: string | null;
  document_name?: string | null;
  document_status?: string | null;
  parser_used: string;
  warnings: string[];
  units: SyllabusUnitDraft[];
}

export interface SyllabusCommitResult {
  subject_id: string;
  subject_name: string;
  created_subject: boolean;
  units_added: number;
  topics_added: number;
  document_id?: string | null;
}
