export type BlueprintType = "product_ad" | "talking_head" | "short_drama" | "viral_ab";
export type TargetPlatform = "douyin" | "xiaohongshu" | "wechat_channels" | "bilibili" | "youtube";
export type AspectRatio = "9:16" | "16:9" | "1:1";
export type ProjectStage =
  | "INTAKE"
  | "BIBLE_LOCKED"
  | "SCRIPT_APPROVED"
  | "AUDIO_LOCKED"
  | "ANIMATIC_REVIEW"
  | "SHOT_PRODUCTION"
  | "POST_COMPOSE"
  | "QC_GATE"
  | "CLIENT_DELIVERY"
  | "ARCHIVED";

export type BibleAssetType = "character" | "product" | "scene" | "voice" | "style_lut" | "brand_kit";
export type AdapterType = "llm" | "vision" | "image" | "video" | "tts" | "sfx" | "bgm" | "manual";
export type OrderStatus = "pending" | "deposit_paid" | "in_production" | "reviewing" | "settled" | "cancelled";
export type LicenseStatus = "owned" | "client_authorized" | "commercial_purchased" | "cc0" | "unverified";
export type StorageMode = "cas_copy" | "local_mount" | "generated";
export type MediaKind = "video" | "image" | "audio" | "document";
export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";

export interface HealthResponse {
  status: "ok" | "degraded";
  app_name: string;
  app_version: string;
  storage_dir: string;
  database: {
    journal_mode: string;
    foreign_keys: boolean;
    busy_timeout_ms: number;
    alembic_revision: string | null;
    domain_table_count: number;
    domain_tables: string[];
  };
  toolchain: {
    python: string;
    ffmpeg_available: boolean;
    ffprobe_available: boolean;
    ffmpeg_path: string | null;
    ffprobe_path: string | null;
    gpu: {
      available: boolean;
      name?: string;
      vram_total_mib?: number;
      vram_free_mib?: number;
      driver_version?: string;
      detail?: string;
    };
    job_queue: JobQueueStatus;
  };
}

export interface SeriesItem {
  id: string;
  title: string;
  blueprint_type: BlueprintType;
  world_bible: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ProjectItem {
  id: string;
  series_id: string | null;
  episode_no: number | null;
  title: string;
  blueprint_type: BlueprintType;
  intake_source: string;
  target_platform: TargetPlatform;
  aspect_ratio: AspectRatio;
  target_duration_ms: number;
  goal: string;
  brief_text: string;
  stage: ProjectStage;
  animatic_locked: boolean;
  budget_cap_cny: number;
  max_free_revisions: number;
  revision_count: number;
  over_free_revisions: boolean;
  active_plan_version_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface BibleAssetItem {
  id: string;
  series_id: string | null;
  project_id: string | null;
  asset_type: BibleAssetType;
  name: string;
  canonical_prompt: string;
  anchor_media_ids: string[];
  voice_profile: Record<string, unknown>;
  ocr_required_texts: string[];
  locked: boolean;
  created_at: string;
  updated_at: string;
}

export interface BudgetSnapshot {
  project_id: string;
  budget_cap_cny: number;
  spent_cny: number;
  reserved_cny: number;
  retry_cost_cny: number;
  wasted_take_cny: number;
  remaining_cny: number;
  usage_pct: number;
  warning_80pct: boolean;
  circuit_broken_100pct: boolean;
  ledger_count: number;
}

export interface CostLedgerItem {
  id: string;
  project_id: string;
  job_id: string | null;
  stage: string;
  adapter_type: AdapterType;
  provider: string;
  model_name: string;
  usage_units: number;
  unit_name: string;
  amount_cny: number;
  is_retry: boolean;
  created_at: string;
}

export interface ComplianceGate {
  project_id: string;
  watermark_enforced: boolean;
  master_export_allowed: boolean;
  total_referenced_media: number;
  blocked_items: Array<{
    media_id: string;
    original_name: string;
    license_status: LicenseStatus;
    license_expires_at: string | null;
    reason: string;
  }>;
}

export interface MediaFileItem {
  id: string;
  sha256: string;
  original_name: string;
  storage_mode: StorageMode;
  abs_path: string;
  mime_type: string;
  size_bytes: number;
  duration_ms: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  license_status: LicenseStatus;
  license_holder: string | null;
  license_expires_at: string | null;
  metadata: Record<string, unknown>;
  has_thumbnail: boolean;
  stream_url: string;
  thumbnail_url: string | null;
  download_url: string;
  created_at: string;
}

export interface ClientOrderItem {
  id: string;
  project_id: string;
  client_name: string;
  quote_cny: number;
  deposit_cny: number;
  status: OrderStatus;
  review_token: string | null;
  financials: {
    quote_cny: number;
    deposit_cny: number;
    spent_cny: number;
    wasted_take_cny: number;
    gross_profit_cny: number;
    gross_margin_pct: number;
    compute_cost_ratio_pct: number;
  };
  created_at: string;
  updated_at: string;
}

export interface JobItem {
  id: string;
  project_id: string | null;
  job_type: string;
  requires_local_gpu: boolean;
  status: JobStatus;
  progress_pct: number;
  payload: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error_message: string | null;
  retry_count: number;
  events_url: string;
  created_at: string;
  updated_at: string;
}

export interface JobQueueStatus {
  running: boolean;
  cpu_concurrency_limit: number;
  gpu_concurrency_limit: number;
  active_gpu_job_id: string | null;
  gpu_peak_concurrency_observed: number;
  active_task_count: number;
  recovered_on_startup: number;
  queued_gpu: number;
  queued_cpu: number;
  counts_by_status: Record<JobStatus, number>;
  registered_job_types: string[];
}

export interface JobSseEvent {
  seq: number;
  event: string;
  job_id: string;
  project_id: string | null;
  status: JobStatus;
  progress_pct: number;
  message: string;
  payload: Record<string, unknown>;
  timestamp: string;
}

export type ProviderSlot = "llm" | "vision" | "image" | "video" | "tts" | "music_sfx";
export type RoutingStrategy = "local_first" | "stable" | "price" | "speed" | "quality";

export interface ProviderPreset {
  provider: string;
  label: string;
  base_url: string;
  model_name: string;
}

export interface ProviderSlotInfo {
  slot: ProviderSlot;
  slot_label: string;
  provider: string;
  model_name: string;
  base_url: string;
  has_api_key: boolean;
  api_key_masked: string | null;
  enabled: boolean;
  is_mock: boolean;
  is_overridden: boolean;
  notes: string;
  routing_strategy: RoutingStrategy;
  routing_strategy_label: string;
  available_strategies: Array<{ id: RoutingStrategy; label: string }>;
  pricing: {
    unit_name: string;
    input_cny_per_1k: number;
    output_cny_per_1k: number;
    unit_cny: number;
    min_charge_cny: number;
    is_local_free: boolean;
  };
  presets: ProviderPreset[];
}

export interface ProvidersOverview {
  slots: ProviderSlotInfo[];
  total_reserved_cny: number;
  active_reservations: number;
  config_file: string;
}

export interface ProviderPingResponse {
  ok: boolean;
  slot: ProviderSlot;
  provider: string;
  model_name: string;
  latency_ms: number;
  message: string;
  is_mock: boolean;
  details: Record<string, unknown>;
}

export interface ProviderSandboxProbeResponse {
  slot: ProviderSlot;
  output: Record<string, unknown>;
  ledger_entries: CostLedgerItem[];
  budget: BudgetSnapshot;
}

export interface ProviderEstimateResponse {
  slot: ProviderSlot;
  provider: string;
  model_name: string;
  routing_strategy: RoutingStrategy;
  estimated_cny: number;
  max_cny: number;
  is_local_free: boolean;
  unit_breakdown: string;
  strategy_note: string;
}

export type SkillScope = "video" | "image" | "audio" | "director" | "script" | "compliance";

export interface SkillRecipeItem {
  id: string;
  name: string;
  summary: string;
  scope: SkillScope;
  category: string;
  recommended_model: string;
  body_markdown: string;
  tags: string[];
  builtin: boolean;
  usage_count: number;
  created_at: string;
}

export interface SkillsListResponse {
  total: number;
  items: SkillRecipeItem[];
}

export interface SilenceSegment {
  start_ms: number;
  end_ms: number;
  duration_ms: number;
}

export interface AudioCadenceMetrics {
  has_audio: boolean;
  integrated_lufs: number | null;
  loudness_range_lu: number | null;
  true_peak_dbfs: number | null;
  silence_segments: SilenceSegment[];
  speech_activity_segments: SilenceSegment[];
  speech_ratio_pct: number;
  audio_rhythm_label: string;
}

export interface HookAnalysis {
  window_ms: number;
  cuts_in_hook: number;
  first_cut_ms: number | null;
  hook_intensity: "high" | "medium" | "low";
  hook_summary: string;
  recommended_hook_formula: string;
}

export interface ReferenceBeatDetail {
  beat_index: number;
  start_ms: number;
  end_ms: number;
  duration_ms: number;
  cut_type: "hard_cut" | "virtual_cadence";
  shot_scale: string;
  camera_motion: string;
  visual_focus: string;
  emotion_beat: string;
  in_hook_window: boolean;
  has_frame_thumb: boolean;
  frame_url: string | null;
}

export interface ShotDurationHistogram {
  ultra_fast_under_1500ms: number;
  fast_1500_3000ms: number;
  standard_3000_5000ms: number;
  slow_over_5000ms: number;
}

export interface ReferenceVideoMeta {
  duration_ms: number;
  width: number | null;
  height: number | null;
  resolution: string;
  fps: number;
  aspect_ratio_label: string;
  has_audio: boolean;
  video_codec: string | null;
  audio_codec: string | null;
}

export interface VideoStructureDNA {
  duration_ms: number;
  resolution: string;
  fps: number;
  hook_window_ms: number;
  hook_summary: string;
  pacing_style: string;
  average_shot_ms: number;
  scene_beats: Array<{
    beat_index: number;
    start_ms: number;
    end_ms: number;
    shot_scale: string;
    camera_motion: string;
    visual_focus: string;
    emotion_beat: string;
  }>;
  visual_keywords: string[];
  audio_notes: string;
}

export interface ReferenceAnalysisResult {
  analysis_id: string;
  project_id: string;
  media_id: string;
  media_name: string;
  analyzed_at: string;
  provider: string;
  model_name: string;
  is_mock: boolean;
  cost_cny: number;
  ledger_ids: string[];
  scene_cut_threshold: number;
  video_meta: ReferenceVideoMeta;
  hard_cut_count: number;
  total_beats: number;
  cuts_per_minute: number;
  average_shot_ms: number;
  min_shot_ms: number;
  max_shot_ms: number;
  shot_duration_histogram: ShotDurationHistogram;
  hook: HookAnalysis;
  audio_cadence: AudioCadenceMetrics;
  dna: VideoStructureDNA;
  beats: ReferenceBeatDetail[];
  brief_injection_snippet: string;
}

export interface ReferenceAnalysisQueuedResponse {
  analysis_id: string;
  job_id: string;
  project_id: string;
  media_id: string;
  media_name: string;
  status: string;
  estimated_cost_cny: number;
  provider: string;
  model_name: string;
  is_mock: boolean;
  sse_url: string;
}

export interface ReferenceAnalysisRecord {
  analysis_id: string;
  job_id: string;
  project_id: string;
  media_id: string;
  status: string;
  progress_pct: number;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  result: ReferenceAnalysisResult | null;
}

// Phase 2 Step 2.3: 3 Experts, Ad-Law Radar, Immutable PlanVersion & 10-Rule Shootability Linter
export interface AdLawWarningItem {
  rule_code: string;
  severity: "ERROR" | "WARN";
  category: string;
  category_label: string;
  matched_text: string;
  start_offset: number;
  end_offset: number;
  context_snippet: string;
  reason: string;
  suggested_replacement: string;
}

export interface CostTierEstimateItem {
  tier_id: "economy_4080_upscale" | "standard_1080p_hybrid" | "flagship_4k_hero";
  label: string;
  estimated_shots: number;
  estimated_cost_cny: number;
  estimated_margin_pct: number | null;
  recommended: boolean;
  pipeline_summary: string;
}

export interface StrategistDiagnosis {
  core_selling_points: string[];
  target_audience: string;
  hook_strategy: string;
  gap_questions: string[];
  cost_tiers: CostTierEstimateItem[];
  reference_dna_applied: boolean;
  provider: string;
  model_name: string;
  cost_cny: number;
}

export interface CreativeDirectionItem {
  direction_index: number;
  style_tag: string;
  title: string;
  hook_3s: string;
  narrative_arc: string;
  visual_tone: string;
  cta_line: string;
}

export interface PlanVersionItem {
  id: string;
  project_id: string;
  version_no: number;
  direction_index: number;
  directions: CreativeDirectionItem[];
  script_text: string;
  ad_law_warnings: AdLawWarningItem[];
  ad_law_error_count: number;
  shot_count: number;
  is_active: boolean;
  created_by: string;
  created_at: string;
}

export interface LintIssueItem {
  rule_id: string;
  severity: "ERROR" | "WARN";
  shot_index: number | null;
  shot_id: string | null;
  title: string;
  detail: string;
  auto_fixable: boolean;
  suggested_fix: string;
}

export interface RuleCatalogSummaryItem {
  rule_id: string;
  severity: "ERROR" | "WARN";
  title: string;
  hit_count: number;
  passed: boolean;
}

export interface ShootabilityLintReport {
  passed: boolean;
  error_count: number;
  warning_count: number;
  total_shots: number;
  total_duration_ms: number;
  target_duration_ms: number;
  duration_delta_ms: number;
  issues: LintIssueItem[];
  rule_matrix: RuleCatalogSummaryItem[];
}

export interface ShotItem {
  id: string;
  plan_version_id: string;
  order_index: number;
  beat_label: string;
  start_ms: number;
  duration_ms: number;
  shot_size: string;
  camera_motion: string;
  visual_desc: string;
  narration_text: string;
  bible_asset_ids: string[];
  model_prompts: Record<string, string>;
  lint_warnings: LintIssueItem[];
  qc_status: string;
}

export interface ShotSpecInputItem {
  id?: string | null;
  order_index?: number;
  beat_label: string;
  start_ms?: number;
  duration_ms: number;
  shot_size: string;
  camera_motion: string;
  visual_desc: string;
  narration_text?: string;
  bible_asset_ids?: string[];
  model_prompts?: Record<string, string>;
}

export interface LintPreviewResponse {
  ad_law_warnings: AdLawWarningItem[];
  lint_report_before: ShootabilityLintReport;
  fixed_shots: ShotSpecInputItem[] | null;
  lint_report_after: ShootabilityLintReport | null;
  fix_actions: string[];
}

// Phase 2 Step 2.4: Audio-Locked Forced Alignment & Interactive Atomic Shot Editor
export interface WordAlignmentTokenItem {
  index: number;
  word: string;
  start_ms: number;
  end_ms: number;
  confidence: number;
}

export interface SentenceAlignmentItem {
  sentence_index: number;
  text: string;
  start_ms: number;
  end_ms: number;
  duration_ms: number;
  word_count: number;
}

export interface BgmTrackMetaItem {
  media_id: string;
  original_name: string;
  duration_ms: number;
  stream_url: string;
  mood: string;
}

export interface AudioAlignmentPayload {
  engine: string;
  source_mode: "ai_tts" | "uploaded_voice";
  voice_id: string;
  speed: number;
  audio_master_media_id: string;
  audio_master_name: string;
  audio_stream_url: string;
  audio_duration_ms: number;
  integrated_lufs: number | null;
  speech_ratio_pct: number;
  bgm: BgmTrackMetaItem | null;
  spoken_text: string;
  sentences: SentenceAlignmentItem[];
  words: WordAlignmentTokenItem[];
  shots_total_duration_ms: number;
  sync_delta_ms: number;
  aligned_at: string;
}

export interface ShotMutationResponse {
  plan_version_id: string;
  shots: ShotItem[];
  lint_report: ShootabilityLintReport;
  sync_delta_ms: number | null;
}

// Phase 2 Step 2.5: Keyframes, Animatic MP4 Renderer & Platform Safe Zone Player
export interface PlatformSafeZoneSpec {
  platform: "douyin" | "wechat_channels" | "xiaohongshu" | "youtube";
  label: string;
  top_blocked_end: number;
  bottom_blocked_start: number;
  left_blocked_end: number;
  right_blocked_start: number;
  subtitle_y_start: number;
  subtitle_y_end: number;
  notes: string;
}

export interface SubtitleCueItem {
  shot_index: number;
  shot_id: string;
  start_ms: number;
  end_ms: number;
  text: string;
  shot_size: string;
  camera_motion: string;
  beat_label: string;
}

export interface KeyframeArtifactItem {
  shot_index: number;
  shot_id: string;
  media_id: string;
  stream_url: string;
  beat_label: string;
  duration_ms: number;
  camera_motion: string;
}

export interface AnimaticRenderResult {
  render_id: string;
  project_id: string;
  plan_version_id: string;
  rendered_at: string;
  video_media_id: string;
  video_stream_url: string;
  video_duration_ms: number;
  audio_duration_ms: number | null;
  sync_delta_ms: number;
  width: number;
  height: number;
  fps: number;
  encoder: string;
  has_audio: boolean;
  has_bgm: boolean;
  shot_count: number;
  black_frame_count: number;
  render_elapsed_ms: number;
  total_cost_cny: number;
  ledger_ids: string[];
  srt_text: string;
  subtitle_cues: SubtitleCueItem[];
  keyframes: KeyframeArtifactItem[];
  safe_zone: PlatformSafeZoneSpec;
  visual_source?: string;
  is_mock_visual?: boolean;
  image_provider?: string;
  image_model?: string;
  tts_engine?: string;
  audio_channels?: number;
}

export interface AnimaticRenderRecord {
  render_id: string;
  job_id: string;
  project_id: string;
  plan_version_id: string;
  status: string;
  progress_pct: number;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  result: AnimaticRenderResult | null;
}

export interface AnimaticOverviewResponse {
  project_id: string;
  animatic_locked: boolean;
  safe_zones: Record<string, PlatformSafeZoneSpec>;
  records: AnimaticRenderRecord[];
}

export interface GPUHardwareSnapshot {
  available: boolean;
  name: string;
  vram_total_mib: number;
  vram_used_mib: number;
  vram_free_mib: number;
  safe_usable_mib: number;
  free_gb: number;
  total_gb: number;
  used_gb: number;
  safe_usable_gb: number;
  utilization_gpu_pct: number | null;
  temperature_c: number | null;
  driver_version: string | null;
  source: string;
  probed_at: string;
}

export interface LocalModelVRAMBudgetItem {
  family: string;
  label: string;
  typical_pipeline: string;
  required_vram_gb: number;
  peak_vram_gb: number;
  exclusive: boolean;
  uses_comfyui: boolean;
}

export interface VRAMLeaseAuditEventItem {
  event_id: string;
  event_type: string;
  model_family: string;
  job_id: string | null;
  required_vram_gb: number;
  vram_free_before_mib: number;
  vram_free_after_mib: number;
  wait_ms: number;
  hold_ms: number;
  detail: string;
  timestamp: string;
}

export interface GPUStudioStatusResponse {
  hardware: GPUHardwareSnapshot;
  dwm_reserve_gb: number;
  gpu_concurrency_limit: number;
  current_concurrency: number;
  peak_concurrency_observed: number;
  active_lease: {
    lease_id: string;
    job_id: string | null;
    model_family: string;
    required_vram_gb: number;
    elapsed_ms: number;
  } | null;
  last_model_family: string | null;
  total_leases_granted: number;
  total_teardowns: number;
  total_oom_guard_blocks: number;
  idle_unload_sec: number;
  model_budgets: LocalModelVRAMBudgetItem[];
  recent_events: VRAMLeaseAuditEventItem[];
  comfyui: {
    online: boolean;
    base_url: string;
    latency_ms: number;
    message: string;
  };
  job_queue: {
    gpu_concurrency_limit: number;
    active_gpu_job_id: string | null;
    queued_gpu: number;
    gpu_peak_concurrency_observed: number;
  };
}

export interface ComfyWorkflowTemplateItem {
  template_id: "flux_keyframe" | "pulid_face_lock" | "iclight_product_relight";
  title: string;
  model_family: string;
  required_vram_gb: number;
  requires_anchor_image: boolean;
  summary: string;
  key_nodes: string[];
  default_steps: number;
  default_cfg: number;
}

export interface ComfyTemplatesResponse {
  templates: ComfyWorkflowTemplateItem[];
  lighting_presets: Array<{ id: string; label: string; prompt_suffix: string }>;
  preview_template_id: string;
  preview_workflow_graph: Record<string, unknown>;
}

export interface ComfyRenderJobResult {
  template_id: string;
  model_family: string;
  execution_backend: "comfyui_live" | "local_photometric_studio";
  output_path: string;
  media_id: string;
  stream_url: string;
  anchor_media_id?: string | null;
  anchor_stream_url?: string | null;
  width: number;
  height: number;
  elapsed_ms: number;
  marginal_cost_cny: number;
  vram_free_before_mib: number;
  vram_free_after_mib: number;
  teardown_executed: boolean;
  lighting_preset: string;
  workflow_node_count: number;
  workflow_graph: Record<string, unknown>;
}

export type VideoTier = "draft_720p" | "standard_1080p" | "hero_4k";

export interface ShotTakeItem {
  id: string;
  shot_id: string;
  take_no: number;
  provider: string;
  model_name: string;
  tier: VideoTier;
  seed: number | null;
  raw_media_id: string | null;
  raw_stream_url: string | null;
  upscaled_media_id: string | null;
  upscaled_stream_url: string | null;
  consistency_score: number | null;
  cost_cny: number;
  is_selected: boolean;
  is_wasted: boolean;
  has_first_frame: boolean;
  has_last_frame: boolean;
  duration_ms: number | null;
  width: number | null;
  height: number | null;
  created_at: string;
}

export interface FactoryShotItem {
  shot_id: string;
  order_index: number;
  beat_label: string;
  start_ms: number;
  duration_ms: number;
  shot_size: string;
  camera_motion: string;
  visual_desc: string;
  narration_text: string;
  keyframe_media_id: string | null;
  keyframe_stream_url: string | null;
  endframe_media_id: string | null;
  endframe_stream_url: string | null;
  selected_take_id: string | null;
  model_prompts: Record<string, string>;
  takes: ShotTakeItem[];
}

export interface WasteAnalyticsSummary {
  total_shots: number;
  selected_shots_count: number;
  total_takes: number;
  selected_takes_count: number;
  wasted_takes_count: number;
  pending_takes_count: number;
  total_video_cost_cny: number;
  selected_cost_cny: number;
  wasted_cost_cny: number;
  waste_rate_pct: number;
}

export interface VideoFactoryOverviewResponse {
  project_id: string;
  animatic_locked: boolean;
  active_plan_version_id: string | null;
  video_provider: string;
  video_model: string;
  video_is_mock: boolean;
  shots: FactoryShotItem[];
  waste_summary: WasteAnalyticsSummary;
}

export interface BudgetOverrideRecordItem {
  override_id: string;
  project_id: string;
  previous_cap_cny: number;
  new_cap_cny: number;
  delta_cny: number;
  spent_at_override_cny: number;
  reason: string;
  signed_by: string;
  signed_at: string;
  signature_sha256: string;
}

export interface BudgetCircuitBreakerReport {
  snapshot: BudgetSnapshot;
  status_level: "healthy" | "warning_80" | "circuit_broken";
  status_label: string;
  warning_threshold_pct: number;
  default_quote_ratio_pct: number;
  default_25pct_cap_cny: number | null;
  breakdown_by_adapter: Array<{
    adapter_type: string;
    amount_cny: number;
    share_pct: number;
  }>;
  order_financials: {
    quote_cny: number;
    deposit_cny: number;
    spent_cny: number;
    wasted_take_cny: number;
    gross_profit_cny: number;
    gross_margin_pct: number;
    compute_cost_ratio_pct: number;
  } | null;
  overrides: BudgetOverrideRecordItem[];
}

export type LutPresetId =
  | "obsidian_gold_cinema"
  | "kodak_2383_warm"
  | "teal_orange_blockbuster"
  | "clean_neutral_commercial";

export type UpscaleInterpMode = "mci_optical_flow" | "blend_smooth";
export type UpscaleCodec = "h264_nvenc" | "hevc_nvenc";

export interface CinemaLutPresetItem {
  id: LutPresetId;
  label: string;
  subtitle: string;
  palette_hex: string[];
  default_grain: number;
  default_cas: number;
}

export interface UpscaleCapabilitiesItem {
  ffmpeg_available: boolean;
  ffmpeg_path: string | null;
  h264_nvenc_available: boolean;
  hevc_nvenc_available: boolean;
  realesrgan_cli_available: boolean;
  rife_cli_available: boolean;
  active_upscale_engine: string;
  active_interp_engine: string;
  active_encoder: string;
  gpu_name: string;
  gpu_vram_free_gb: number;
  gpu_vram_total_gb: number;
  gpu_safe_cap_gb: number;
}

export interface UpscaleTakeItem {
  shot_id: string;
  order_index: number;
  beat_label: string;
  shot_size: string;
  camera_motion: string;
  duration_ms: number;
  selected_take_id: string | null;
  take_no: number | null;
  provider: string | null;
  model_name: string | null;
  tier: string | null;
  raw_media_id: string | null;
  raw_stream_url: string | null;
  raw_width: number | null;
  raw_height: number | null;
  raw_fps: number | null;
  raw_duration_ms: number | null;
  raw_size_bytes: number | null;
  upscaled_media_id: string | null;
  upscaled_stream_url: string | null;
  upscaled_download_url: string | null;
  upscaled_width: number | null;
  upscaled_height: number | null;
  upscaled_fps: number | null;
  upscaled_duration_ms: number | null;
  upscaled_size_bytes: number | null;
  upscaled_bitrate_mbps: number | null;
  upscaled_codec: string | null;
  lut_preset: string | null;
  lut_label: string | null;
  grain_strength: number | null;
  cas_strength: number | null;
  upscale_engine: string | null;
  interp_engine: string | null;
  black_frame_count: number | null;
  ffprobe_verified: boolean;
  marginal_cloud_cost_cny: number;
  estimated_cloud_savings_cny: number;
  upscaled_at: string | null;
}

export interface UpscaleFactoryOverviewResponse {
  project_id: string;
  aspect_ratio: string;
  animatic_locked: boolean;
  active_plan_version_id: string | null;
  capabilities: UpscaleCapabilitiesItem;
  lut_presets: CinemaLutPresetItem[];
  total_shots: number;
  selected_shots_count: number;
  upscaled_shots_count: number;
  marginal_cloud_cost_cny: number;
  estimated_total_cloud_savings_cny: number;
  items: UpscaleTakeItem[];
}

export type SfxPresetId =
  | "cinematic_whoosh"
  | "metallic_light_blade"
  | "espresso_steam_hiss"
  | "camera_shutter_click"
  | "sub_bass_impact";

export interface SfxPresetItem {
  id: SfxPresetId;
  label: string;
  duration_ms: number;
  description: string;
}

export interface TimelineClipIRItem {
  clip_id: string;
  track_id: "V1" | "V2" | "V3" | "A1" | "A2" | "A3";
  label: string;
  timeline_start_ms: number;
  duration_ms: number;
  source_in_ms: number;
  source_out_ms: number;
  shot_id: string | null;
  media_id: string | null;
  media_path: string | null;
  stream_url: string | null;
  source_kind: string | null;
  text: string | null;
  style_preset: string | null;
  safe_zone_y_norm: number | null;
  safe_zone_verified: boolean | null;
  sfx_preset: string | null;
  gain_db: number;
  transition_out: { type: string; duration_ms: number } | null;
  metadata: Record<string, unknown>;
}

export interface TimelineTrackIRItem {
  id: "V1" | "V2" | "V3" | "A1" | "A2" | "A3";
  name: string;
  kind: string;
  gain_db: number;
  muted: boolean;
  duck_under_track: string | null;
  duck_target_db: number | null;
  clips: TimelineClipIRItem[];
}

export interface AudioMixConfigItem {
  a1_dialogue_gain_db: number;
  a2_sfx_gain_db: number;
  a3_bgm_gain_db: number;
  sidechain_enabled: boolean;
  duck_target_db: number;
  sidechain_threshold: number;
  sidechain_ratio: number;
  sidechain_attack_ms: number;
  sidechain_release_ms: number;
  target_lufs: number;
  target_true_peak_dbtp: number;
  target_lra: number;
}

export interface AudioLoudnessQCReportItem {
  mix_media_id: string;
  mix_stream_url: string;
  mix_download_url: string;
  mix_wav_path: string;
  duration_ms: number;
  sample_rate: number;
  channels: number;
  size_bytes: number;
  premix_integrated_lufs: number | null;
  premix_true_peak_dbtp: number | null;
  integrated_lufs: number;
  true_peak_dbtp: number;
  loudness_range_lu: number;
  target_lufs: number;
  lufs_error_db: number;
  lufs_within_spec: boolean;
  true_peak_within_spec: boolean;
  clipping_detected: boolean;
  sidechain_enabled: boolean;
  bgm_ducking_depth_db: number;
  bgm_speech_rms_db: number | null;
  bgm_pause_rms_db: number | null;
  sfx_clip_count: number;
  has_bgm: boolean;
  qc_passed: boolean;
  mixed_at: string;
}

export interface AIVSTimelineIRItem {
  schema_version: string;
  project_id: string;
  plan_version_id: string | null;
  target_platform: string;
  fps: number;
  canvas: { width: number; height: number; aspect_ratio: string };
  total_duration_ms: number;
  watermark_enforced: boolean;
  blocked_license_count: number;
  mix_config: AudioMixConfigItem;
  tracks: TimelineTrackIRItem[];
  last_mix_report: AudioLoudnessQCReportItem | null;
  compiled_at: string;
}

export interface TimelineOverviewResponse {
  timeline: AIVSTimelineIRItem;
  sfx_presets: SfxPresetItem[];
}

export type PackagingTemplateId =
  | "obsidian_gold_luxury"
  | "editorial_minimal_clean"
  | "high_impact_conversion"
  | "pure_clean_master";

export type MasterAspectRatio = "9:16" | "16:9" | "1:1";
export type ReframeStrategy = "blur_pillarbox" | "smart_crop";

export interface PackagingTemplateItem {
  id: PackagingTemplateId;
  label: string;
  subtitle: string;
  remotion_composition_id: string;
  accent_hex: string;
  show_subtitles: boolean;
  show_callout_cards: boolean;
  show_packshot: boolean;
}

export interface RenderedMasterArtifactItem {
  aspect_ratio: MasterAspectRatio;
  width: number;
  height: number;
  fps: number;
  duration_ms: number;
  size_bytes: number;
  bitrate_mbps: number | null;
  encoder: string;
  media_id: string;
  stream_url: string;
  download_url: string;
  black_frame_count: number;
  integrated_lufs: number | null;
  true_peak_dbtp: number | null;
  lufs_within_spec: boolean;
  true_peak_within_spec: boolean;
  watermark_burned: boolean;
  aigc_explicit_badge_burned?: boolean;
  aigc_implicit_metadata_verified?: boolean;
  aigc_metadata_tag_excerpt?: string | null;
  sync_verified?: boolean;
  av_sync_delta_ms?: number;
  has_b_frames?: number;
  pts_anomalies?: number;
  qc_passed: boolean;
  elapsed_ms: number;
}

export interface MasterRenderBatchItem {
  batch_id: string;
  job_id: string;
  project_id: string;
  template_id: PackagingTemplateId;
  template_label: string;
  reframe_strategy: ReframeStrategy;
  codec: "h264_nvenc" | "hevc_nvenc";
  brand_tagline: string;
  audio_source: string;
  watermark_burned: boolean;
  aigc_explicit_badge_burned?: boolean;
  aigc_implicit_metadata_verified?: boolean;
  all_qc_passed: boolean;
  total_elapsed_ms: number;
  rendered_at: string;
  artifacts: RenderedMasterArtifactItem[];
}

export interface MasterPackagingOverviewResponse {
  project_id: string;
  project_title: string;
  target_platform: string;
  has_timeline_ir: boolean;
  has_three_track_master_audio: boolean;
  audio_master_lufs: number | null;
  sync_audio_media_id?: string | null;
  watermark_enforced: boolean;
  blocked_license_count: number;
  aigc_policy?: AigcCompliancePolicyItem | null;
  h264_nvenc_available: boolean;
  hevc_nvenc_available: boolean;
  gpu_name: string;
  templates: PackagingTemplateItem[];
  batches: MasterRenderBatchItem[];
}

export interface ExportVerificationReportItem {
  verified: boolean;
  validator: string;
  max_track_drift_ms: number;
  frame_duration_ms: number;
  within_one_frame: boolean;
  video_clips_count: number;
  audio_clips_count: number;
  subtitle_clips_count: number;
  dangling_material_refs: number;
  missing_media_files: number;
  watermark_track_injected: boolean;
  compliance_tag: string;
  cli_output_excerpt: string;
}

export interface DualExportRecordItem {
  export_id: string;
  project_id: string;
  kind: "jianying" | "otio_fcpxml";
  title: string;
  output_dir: string;
  zip_path: string;
  zip_size_bytes: number;
  download_url: string;
  installed_jianying_dir: string | null;
  files_generated: string[];
  watermark_enforced: boolean;
  verification: ExportVerificationReportItem;
  created_at: string;
}

export interface DualExportEnvironmentItem {
  jianying_draft_root: string | null;
  jianying_detected: boolean;
  otio_version: string;
  otiotool_available: boolean;
  otiotool_path: string | null;
}

export interface DualExportOverviewResponse {
  project_id: string;
  project_title: string;
  has_timeline_ir: boolean;
  timeline_duration_ms: number;
  timeline_fps: number;
  watermark_enforced: boolean;
  blocked_license_count: number;
  environment: DualExportEnvironmentItem;
  exports: DualExportRecordItem[];
}

export type QCIssueSeverity = "critical" | "warning" | "info";
export type QCLayer =
  | "hard_probe"
  | "hard_safe_zone"
  | "hard_audio"
  | "hard_ocr_sharpness"
  | "hard_compliance"
  | "soft_vlm_anchor";
export type QCReworkActionType =
  | "regenerate_shot_takes"
  | "fix_subtitle_safe_zone"
  | "remix_three_track_audio"
  | "rerender_master"
  | "verify_media_license";

export interface PlatformSafeZoneSpecItem {
  platform: string;
  label: string;
  top_blocked_end: number;
  bottom_blocked_start: number;
  left_blocked_end: number;
  right_blocked_start: number;
  subtitle_y_start: number;
  subtitle_y_end: number;
  notes: string;
}

export interface QCIssueItem {
  issue_id: string;
  code: string;
  layer: QCLayer;
  severity: QCIssueSeverity;
  shot_id: string | null;
  shot_index: number | null;
  clip_id: string | null;
  title: string;
  detail: string;
  measured_value: string;
  threshold: string;
  recommended_action: QCReworkActionType;
  auto_fixable: boolean;
  rework_task_id: string | null;
}

export interface ShotQCScoreCardItem {
  shot_id: string | null;
  shot_index: number;
  clip_id: string;
  label: string;
  source_kind: string;
  duration_ms: number;
  media_path: string | null;
  black_frame_count: number;
  black_duration_sec: number;
  freeze_frame_count: number;
  mean_luma: number;
  p95_luma: number;
  sharpness_score: number;
  anchor_consistency_score: number;
  visual_quality_score: number;
  subtitle_clip_id: string | null;
  subtitle_text: string | null;
  subtitle_y_norm: number | null;
  subtitle_safe_zone_ok: boolean;
  overall_score: number;
  status: "pass" | "warn" | "fail";
  vlm_comment: string;
  issue_ids: string[];
}

export interface AudioMasterQCSummaryItem {
  checked: boolean;
  audio_source: string;
  integrated_lufs: number | null;
  true_peak_dbtp: number | null;
  lufs_within_spec: boolean;
  true_peak_within_spec: boolean;
  master_sync_verified: boolean | null;
  master_black_frames: number;
  passed: boolean;
  note: string;
}

export interface QCReworkTaskItem {
  task_id: string;
  project_id: string;
  report_id: string;
  issue_id: string | null;
  shot_id: string | null;
  shot_index: number | null;
  action: QCReworkActionType;
  status: "completed" | "dispatched" | "queued_ticket";
  job_id: string | null;
  summary: string;
  before_value: string | null;
  after_value: string | null;
  created_at: string;
}

export interface QCReportItem {
  report_id: string;
  project_id: string;
  project_title: string;
  target_platform: string;
  platform_label: string;
  safe_zone_spec: PlatformSafeZoneSpecItem;
  overall_passed: boolean;
  overall_score: number;
  hard_gate_passed: boolean;
  soft_vlm_score: number;
  total_shots: number;
  passed_shots: number;
  warn_shots: number;
  failed_shots: number;
  critical_count: number;
  warning_count: number;
  audio_summary: AudioMasterQCSummaryItem;
  ocr_engine: string;
  vlm_engine: string;
  issues: QCIssueItem[];
  shots: ShotQCScoreCardItem[];
  elapsed_ms: number;
  created_at: string;
}

export interface QCOverviewResponse {
  project_id: string;
  project_title: string;
  target_platform: string;
  platform_label: string;
  has_timeline_ir: boolean;
  latest_report: QCReportItem | null;
  history: QCReportItem[];
  rework_tasks: QCReworkTaskItem[];
}

export interface RenderedBlueprintVideoItem {
  variant_id: string;
  title: string;
  subtitle: string;
  media_id: string;
  sync_audio_media_id: string;
  stream_url: string;
  download_url: string;
  width: number;
  height: number;
  fps: number;
  duration_ms: number;
  size_bytes: number;
  encoder: string;
  integrated_lufs: number | null;
  true_peak_dbtp: number | null;
  black_frame_count: number;
  sync_verified: boolean;
  av_sync_delta_ms: number;
  has_b_frames: number;
  pts_anomalies: number;
  extra: Record<string, unknown>;
}

export interface TalkingHeadSegmentItem {
  segment_index: number;
  src_start_ms: number;
  src_end_ms: number;
  out_start_ms: number;
  duration_ms: number;
  text: string;
  visual_mode: "a_roll_host" | "b_roll_semantic";
  b_roll_media_id: string | null;
  b_roll_name: string | null;
  matched_keywords: string[];
  match_score: number;
  quote_card_text: string | null;
}

export interface TalkingHeadRunItem {
  run_id: string;
  project_id: string;
  source_audio_media_id: string;
  source_duration_ms: number;
  output_duration_ms: number;
  removed_silence_ms: number;
  silence_segments_cut: number;
  compression_ratio_pct: number;
  b_roll_matched_count: number;
  quote_cards_count: number;
  segments: TalkingHeadSegmentItem[];
  artifact: RenderedBlueprintVideoItem;
  elapsed_ms: number;
  created_at: string;
}

export interface AxisViolationItem {
  scene_no: number;
  from_shot_no: number;
  to_shot_no: number;
  code: "AXIS_180_VIOLATION" | "EYELINE_CONFLICT";
  severity: "critical" | "warning";
  detail: string;
  suggestion: string;
}

export interface AxisValidationReportItem {
  passed: boolean;
  checked_transitions: number;
  violation_count: number;
  violations: AxisViolationItem[];
  auto_fixed_count: number;
}

export interface ShortDramaEpisodeRunItem {
  run_id: string;
  series_id: string;
  series_title: string;
  project_id: string;
  episode_no: number;
  episode_title: string;
  inherited_bible_count: number;
  inherited_asset_names: string[];
  cross_episode_style_score: number;
  axis_report: AxisValidationReportItem;
  lip_sync_frames_analyzed: number;
  lip_sync_active_ratio_pct: number;
  scenes_count: number;
  shots_count: number;
  artifact: RenderedBlueprintVideoItem;
  elapsed_ms: number;
  created_at: string;
}

export interface ViralABMatrixRunItem {
  run_id: string;
  project_id: string;
  shared_body_duration_ms: number;
  shared_body_reused: boolean;
  compute_saved_pct: number;
  variants_count: number;
  all_sync_verified: boolean;
  variants: RenderedBlueprintVideoItem[];
  elapsed_ms: number;
  created_at: string;
}

export interface BlueprintCatalogItem {
  id: BlueprintType;
  name: string;
  tagline: string;
  dag_nodes: string[];
  project_count: number;
  verified_runs_count: number;
  latest_sample_project_id: string | null;
  latest_sample_title: string | null;
}

export interface ProjectBlueprintOverviewResponse {
  project_id: string;
  project_title: string;
  blueprint_type: BlueprintType;
  series_id: string | null;
  episode_no: number | null;
  talking_head_runs: TalkingHeadRunItem[];
  short_drama_runs: ShortDramaEpisodeRunItem[];
  viral_ab_runs: ViralABMatrixRunItem[];
  product_ad_master_count: number;
  series_episodes: Array<{
    project_id: string;
    episode_no: number;
    title: string;
    rendered_count: number;
    latest_run: ShortDramaEpisodeRunItem | null;
  }>;
}

export type ReviewMilestone = "animatic" | "rough_cut" | "final_cut";

export interface ReviewSessionItem {
  token: string;
  project_id: string;
  project_title: string;
  client_name: string;
  milestone: ReviewMilestone;
  media_id: string;
  sync_audio_media_id: string | null;
  stream_url: string;
  watermarked_media_id: string | null;
  watermark_text: string;
  physical_watermark_burned: boolean;
  portal_path: string;
  expires_at: string;
  revoked: boolean;
  allow_download: boolean;
  created_at: string;
}

export interface ReviewCommentItem {
  id: string;
  project_id: string;
  shot_id: string | null;
  shot_index: number | null;
  shot_label: string | null;
  milestone: ReviewMilestone;
  timestamp_ms: number;
  timecode_str: string;
  coord_x_norm: number | null;
  coord_y_norm: number | null;
  author_name: string;
  comment_text: string;
  resolved: boolean;
  rework_job_id?: string | null;
  rework_dispatched_at?: string | null;
  before_preview_url?: string | null;
  after_preview_url?: string | null;
  after_video_url?: string | null;
  applied_adjustments?: string | null;
  rework_applied?: boolean;
  created_at: string;
}

export interface CommentShotReworkResponse {
  comment_id: string;
  project_id: string;
  shot_id: string;
  shot_index: number;
  job_id: string;
  status: string;
  take_count: number;
  estimated_cost_cny: number;
  patched_prompt: string;
  before_media_id?: string | null;
  before_preview_url?: string | null;
  after_keyframe_media_id?: string | null;
  after_preview_url?: string | null;
  applied_adjustments?: string;
  message: string;
}

export interface MilestoneLockCertificateItem {
  certificate_id: string;
  project_id: string;
  token: string;
  milestone: ReviewMilestone;
  media_id: string;
  approved_by: string;
  approval_note: string;
  comment_count_at_lock: number;
  sha256_digest: string;
  locked_at: string;
}

export interface ChangeOrderItem {
  change_order_id: string;
  project_id: string;
  client_name: string;
  round_no: number;
  max_free_revisions: number;
  extra_round_index: number;
  suggested_fee_cny: number;
  reason: string;
  related_comment_ids: string[];
  status: "pending_client_approval" | "approved" | "waived" | "paid";
  created_at: string;
}

export interface ProjectReviewOverviewResponse {
  project_id: string;
  project_title: string;
  max_free_revisions: number;
  revision_count: number;
  remaining_free_revisions: number;
  over_revision_limit: boolean;
  sessions: ReviewSessionItem[];
  comments: ReviewCommentItem[];
  certificates: MilestoneLockCertificateItem[];
  change_orders: ChangeOrderItem[];
}

export interface PublicReviewPortalPayload {
  token: string;
  project_id: string;
  project_title: string;
  client_name: string;
  milestone: ReviewMilestone;
  watermark_text: string;
  physical_watermark_burned: boolean;
  media_id: string;
  sync_audio_media_id: string | null;
  stream_url: string;
  duration_ms: number;
  width: number;
  height: number;
  fps: number;
  expires_at: string;
  max_free_revisions: number;
  revision_count: number;
  remaining_free_revisions: number;
  over_revision_limit: boolean;
  milestone_locked: boolean;
  lock_certificate: MilestoneLockCertificateItem | null;
  comments: ReviewCommentItem[];
  change_orders: ChangeOrderItem[];
  shots_timeline: Array<{
    shot_id: string | null;
    shot_index: number;
    start_ms: number;
    end_ms: number;
    duration_ms: number;
    label: string;
    narration: string;
  }>;
}

export interface RevisionSubmitResponse {
  project_id: string;
  revision_count: number;
  max_free_revisions: number;
  remaining_free_revisions: number;
  over_limit_alert: boolean;
  alert_message: string;
  change_order: ChangeOrderItem | null;
}

export interface AigcCompliancePolicyItem {
  project_id: string;
  explicit_badge_enabled: boolean;
  badge_text: string;
  end_card_disclosure_enabled: boolean;
  implicit_metadata_enabled: boolean;
  provider_label: string;
  updated_at: string;
}

export interface CostLedgerLineItem {
  id: string;
  stage: string;
  adapter_type: string;
  provider: string;
  model_name: string;
  usage_units: number;
  unit_name: string;
  amount_cny: number;
  is_retry: boolean;
  created_at: string;
}

export interface ProjectCommercialMetricsItem {
  project_id: string;
  project_title: string;
  blueprint_type: BlueprintType;
  stage: ProjectStage;
  order_id: string | null;
  client_name: string | null;
  order_status: OrderStatus | null;
  quote_cny: number;
  deposit_cny: number;
  balance_due_cny: number;
  change_order_cny: number;
  spent_cny: number;
  ledger_entry_count: number;
  ledger_sum_cny: number;
  reconciliation_diff_cny: number;
  reconciled_zero_error: boolean;
  total_takes_count: number;
  wasted_takes_count: number;
  total_video_take_cost_cny: number;
  wasted_take_cny: number;
  wasted_take_rate_pct: number;
  gross_profit_cny: number;
  gross_margin_pct: number;
  compute_cost_ratio_pct: number;
  cost_by_adapter: Record<string, number>;
  watermark_enforced: boolean;
  blocked_license_count: number;
  aigc_policy: AigcCompliancePolicyItem;
}

export interface ProjectReconciliationDetailResponse {
  metrics: ProjectCommercialMetricsItem;
  ledger_items: CostLedgerLineItem[];
}

export interface CommercialDashboardResponse {
  generated_at: string;
  total_projects: number;
  total_orders: number;
  total_quote_cny: number;
  total_deposit_cny: number;
  total_balance_due_cny: number;
  total_change_order_cny: number;
  total_spent_cny: number;
  total_ledger_sum_cny: number;
  global_reconciliation_diff_cny: number;
  global_reconciled_zero_error: boolean;
  total_wasted_take_cny: number;
  global_wasted_take_rate_pct: number;
  total_gross_profit_cny: number;
  global_gross_margin_pct: number;
  cost_by_adapter: Record<string, number>;
  clean_copyright_projects: number;
  watermarked_projects: number;
  aigc_enabled_projects: number;
  projects: ProjectCommercialMetricsItem[];
}

// API Key 多厂商档案库（顶栏/侧边栏一键展开任意切换）
export interface ApiVendorSpec {
  vendor_id: string;
  name: string;
  category: string;
  badge: string;
  description: string;
  default_base_url: string;
  docs_hint: string;
  supported_slots: ProviderSlot[];
  provider_by_slot: Record<string, string>;
  default_models: Record<string, string>;
}

export interface VaultProfileItem {
  id: string;
  label: string;
  vendor_id: string;
  vendor_name: string;
  base_url: string;
  has_api_key: boolean;
  api_key_masked: string | null;
  supported_slots: ProviderSlot[];
  default_models: Record<string, string>;
  routing_strategy: RoutingStrategy;
  notes: string;
  active_slots: ProviderSlot[];
  created_at: string;
  updated_at: string;
}

export interface ApiKeyVaultOverview {
  vendors: ApiVendorSpec[];
  profiles: VaultProfileItem[];
  slots: ProviderSlotInfo[];
  live_cloud_slot_count: number;
  total_profiles: number;
  vault_file: string;
}

// AIVS 3.0：多模态创意理解与四源混剪引擎
export type ShotSourceMode =
  | "real_video_clip"
  | "i2v_from_photo"
  | "ai_creative_t2v"
  | "photo_cinema_motion";

export type HybridMixStyle = "balanced_hybrid" | "real_footage_first" | "ai_cinema_heavy";

export interface VideoHighlightSegmentItem {
  start_ms: number;
  end_ms: number;
  reason: string;
  energy_score: number;
}

export interface HybridIndexedMediaItem {
  media_id: string;
  original_name: string;
  media_kind: "image" | "video";
  scene_summary: string;
  subjects: string[];
  shot_size: string;
  emotional_tone: string;
  hero_score: number;
  recommended_role: string;
  suggested_camera_motion: string;
  duration_ms: number | null;
  width: number | null;
  height: number | null;
  highlight_segments: VideoHighlightSegmentItem[];
  engine_mode: "cloud_vision" | "local_pixel_analyzer" | "unindexed";
  provider?: string;
  model_name?: string;
  stream_url?: string;
  thumbnail_url?: string;
}

export interface HybridShotItem {
  shot_id: string;
  order_index: number;
  beat_label: string;
  start_ms: number;
  duration_ms: number;
  shot_size: string;
  camera_motion: string;
  visual_desc: string;
  narration_text: string;
  source_mode: ShotSourceMode;
  source_mode_label: string;
  source_mode_badge: string;
  source_media_id: string | null;
  source_media_name: string | null;
  source_media_kind: "image" | "video" | null;
  source_media_stream_url: string | null;
  trim_in_ms: number | null;
  trim_out_ms: number | null;
  creative_rationale: string;
  ai_generation_prompt: string;
  selected_take_id: string | null;
  selected_take_stream_url: string | null;
  selected_take_provider: string | null;
  selected_take_model: string | null;
  selected_take_cost_cny: number;
}

export interface HybridCostSummary {
  counts_by_source: Record<ShotSourceMode, number>;
  estimated_cloud_cost_cny: number;
  zero_cost_shots: number;
  ai_generated_shots: number;
}

export interface HybridStudioOverview {
  project_id: string;
  project_title: string;
  aspect_ratio: string;
  target_duration_ms: number;
  animatic_locked: boolean;
  plan_version_id: string | null;
  version_no: number;
  concept_title: string;
  creative_hook: string;
  narrative_structure: string;
  visual_style_guide: string;
  engine_readiness: {
    llm: { provider: string; model: string; live: boolean };
    vision: { provider: string; model: string; live: boolean };
    image: { provider: string; model: string; live: boolean };
    video: { provider: string; model: string; live: boolean };
  };
  media_pool: HybridIndexedMediaItem[];
  unindexed_media_count: number;
  source_modes: Array<{ id: ShotSourceMode; label: string; badge: string; cost_hint: string }>;
  cost_summary: HybridCostSummary;
  shots: HybridShotItem[];
}

// AIVS 3.1：一句话全自动制片总控（联网搜资料 → 提示词剧本 → 圣经定妆 → 分镜 Prompt → 动态预演）
export type AutopilotStageId =
  | "stage1_research"
  | "stage2_script"
  | "stage3_bible"
  | "stage4_storyboard"
  | "stage5_animatic";

export interface AutopilotStageState {
  stage_id: AutopilotStageId;
  title: string;
  desc: string;
  status: "pending" | "running" | "completed" | "failed";
  summary: string;
  cost_cny: number;
  updated_at: string | null;
}

export interface ResearchDossierItem {
  topic_title: string;
  search_queries: string[];
  web_search_enabled: boolean;
  live_sources_found: number;
  raw_sources: Array<{ title: string; url: string; snippet: string; provider: string }>;
  core_premise: string;
  timeline_facts: Array<{ phase: string; fact: string; dramatic_value: string }>;
  visual_authenticity_rules: string[];
  forbidden_anachronisms: string[];
  dramatic_hooks: string[];
  key_entities: Array<{
    asset_type: string;
    name: string;
    role_desc: string;
    visual_anchor_prompt: string;
    ocr_required_texts: string[];
  }>;
  master_style_prompt: string;
  research_engine: string;
  researched_at: string;
}

export interface AutopilotScriptPackageItem {
  episode_title: string;
  logline: string;
  master_director_prompt: string;
  three_act_beats: string[];
  script_text: string;
  plan_version_id: string | null;
  version_no: number;
  ad_law_sanitized_count: number;
  provider: string;
  model_name: string;
}

export interface AutopilotBibleAssetSummaryItem {
  bible_asset_id: string;
  asset_type: string;
  name: string;
  canonical_prompt: string;
  locked: boolean;
  anchor_media_id: string | null;
  anchor_stream_url: string | null;
  ocr_required_texts: string[];
}

export interface AutopilotShotCardItem {
  shot_id: string;
  order_index: number;
  beat_label: string;
  duration_ms: number;
  shot_size: string;
  camera_motion: string;
  visual_desc: string;
  narration_text: string;
  image_prompt: string;
  video_prompt: string;
  bound_bible_names: string[];
  keyframe_media_id: string | null;
  keyframe_stream_url: string | null;
}

export interface AutopilotStateRecord {
  project_id: string;
  project_title: string;
  blueprint_type: string;
  seed_prompt: string;
  last_job_id: string | null;
  awaiting_human_gate: boolean;
  animatic_locked: boolean;
  total_cost_cny: number;
  stages: AutopilotStageState[];
  dossier: ResearchDossierItem | null;
  script_package: AutopilotScriptPackageItem | null;
  bible_assets: AutopilotBibleAssetSummaryItem[];
  storyboard_shots: AutopilotShotCardItem[];
  animatic: {
    render_id: string;
    video_media_id: string;
    video_stream_url: string;
    video_duration_ms: number;
    audio_stream_url: string | null;
    audio_duration_ms: number | null;
    sync_delta_ms: number;
    shot_count: number;
    has_audio: boolean;
    rendered_at: string;
  } | null;
  updated_at: string;
}

// AIVS 4.0：真·短剧全流程制片工坊（角色多视图资产 + 站位 Staging + 10字段细节提示词 + 双轨 ComfyUI/云端视频 + 剪片成剧）
export type DramaGenerationChannel =
  | "comfyui_i2v"
  | "comfyui_t2v"
  | "director3d_ref"
  | "cloud_i2v"
  | "cloud_t2v";

export interface DramaCharacterAssetItem {
  id: string;
  name: string;
  role_title: string;
  age_and_temperament: string;
  costume_and_props: string;
  appearance_anchor_en: string;
  voice_id: string;
  voice_label: string;
  bible_asset_id: string | null;
  view_front_media_id: string | null;
  view_closeup_media_id: string | null;
  view_side_media_id: string | null;
  view_detail_media_id: string | null;
  locked: boolean;
}

export interface DramaSceneAssetItem {
  id: string;
  name: string;
  time_of_day: string;
  architecture_notes: string;
  lighting_mood: string;
  scene_prompt_en: string;
  bible_asset_id: string | null;
  reference_media_id: string | null;
}

export interface DramaPropAssetItem {
  id: string;
  name: string;
  narrative_purpose: string;
  prop_prompt_en: string;
  bible_asset_id: string | null;
  reference_media_id: string | null;
}

export interface DramaSceneBreakdownItem {
  scene_no: number;
  title: string;
  scene_asset_id: string;
  location: string;
  time_of_day: string;
  staging_layout: string;
  conflict_goal: string;
  character_ids: string[];
}

export interface DramaVideoTakeItem {
  take_id: string;
  take_no: number;
  channel_requested: DramaGenerationChannel;
  actual_backend: string;
  model_name: string;
  media_id: string;
  stream_url: string;
  duration_ms: number;
  width: number;
  height: number;
  cost_cny: number;
  workflow_json_path: string | null;
  note: string;
  created_at: string;
}

export interface DramaShotCardItem {
  shot_id: string;
  shot_no: number;
  scene_no: number;
  beat_label: string;
  duration_ms: number;
  shot_size: string;
  camera_angle: string;
  camera_motion: string;
  staging_axis: string;
  character_ids: string[];
  scene_id: string | null;
  prop_ids: string[];
  action_start: string;
  action_middle: string;
  action_end: string;
  speaker_character_id: string | null;
  speaker_name: string;
  dialogue: string;
  sfx_cue: string;
  voice_emotion?: string;
  voice_speed?: number;
  voice_media_id?: string | null;
  voice_stream_url?: string | null;
  voice_duration_ms?: number;
  voice_rms_db?: number | null;
  voice_engine?: string;
  first_frame_prompt: string;
  negative_prompt: string;
  video_motion_prompt: string;
  generation_channel: DramaGenerationChannel;
  first_frame_media_id: string | null;
  director3d_ref_media_id: string | null;
  video_takes: DramaVideoTakeItem[];
  selected_video_take_id: string | null;
  trim_in_ms: number;
  trim_out_ms: number | null;
  transition_out: "cut" | "crossfade_200ms" | "flash_black_150ms";
}

export interface DramaEpisodeRenderRecordItem {
  render_id: string;
  episode_title: string;
  media_id: string;
  stream_url: string;
  download_url: string;
  duration_ms: number;
  width: number;
  height: number;
  fps: number;
  size_bytes: number;
  encoder: string;
  integrated_lufs: number | null;
  true_peak_dbtp: number | null;
  sync_delta_ms: number;
  has_b_frames: number;
  shots_assembled: number;
  speakers_count: number;
  real_ai_video_shots?: number;
  fallback_preview_shots?: number;
  is_true_video_drama?: boolean;
  production_tier_label?: string;
  master_audio_media_id?: string | null;
  master_audio_stream_url?: string | null;
  rendered_at: string;
}

export interface DramaStudioOverview {
  project_id: string;
  project_title: string;
  initialized: boolean;
  state: {
    project_id: string;
    episode_no: number;
    episode_title: string;
    genre_and_tone: string;
    master_visual_bible: string;
    characters: DramaCharacterAssetItem[];
    scenes: DramaSceneAssetItem[];
    props: DramaPropAssetItem[];
    scene_breakdowns: DramaSceneBreakdownItem[];
    shots: DramaShotCardItem[];
    episode_renders: DramaEpisodeRenderRecordItem[];
    updated_at: string;
  } | null;
  voice_presets: Array<{ voice_id: string; label: string; role_hint: string }>;
  dual_track_status: {
    comfyui: {
      online: boolean;
      base_url: string;
      minimax_h3_ready?: boolean;
      wan_nodes_ready: boolean;
      qwen_image_ready?: boolean;
      preferred_video_engine?: string | null;
      latency_ms: number;
      message: string;
    };
    cloud_video: { provider: string; model: string; live: boolean };
    cloud_image: { provider: string; model: string; live: boolean };
    llm: { provider: string; model: string; live: boolean };
  };
  available_images: Array<{ media_id: string; name: string; stream_url: string }>;
  available_videos: Array<{ media_id: string; name: string; stream_url: string; duration_ms: number | null }>;
}
