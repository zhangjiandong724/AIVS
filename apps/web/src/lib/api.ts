import type {
  AdapterType,
  AigcCompliancePolicyItem,
  AnimaticOverviewResponse,
  AnimaticRenderRecord,
  ApiKeyVaultOverview,
  ComfyTemplatesResponse,
  CommercialDashboardResponse,
  GPUStudioStatusResponse,
  VideoFactoryOverviewResponse,
  VideoTier,
  AspectRatio,
  AudioAlignmentPayload,
  AutopilotStageId,
  AutopilotStateRecord,
  BibleAssetItem,
  BibleAssetType,
  BlueprintCatalogItem,
  BlueprintType,
  BudgetCircuitBreakerReport,
  BudgetOverrideRecordItem,
  BudgetSnapshot,
  ChangeOrderItem,
  ClientOrderItem,
  CommentShotReworkResponse,
  ComplianceGate,
  CostLedgerItem,
  DramaGenerationChannel,
  DramaStudioOverview,
  HealthResponse,
  HybridMixStyle,
  HybridStudioOverview,
  JobItem,
  JobQueueStatus,
  LicenseStatus,
  LintPreviewResponse,
  MediaFileItem,
  MediaKind,
  MilestoneLockCertificateItem,
  OrderStatus,
  PlanVersionItem,
  ProjectBlueprintOverviewResponse,
  ProjectItem,
  ProjectReconciliationDetailResponse,
  ProjectReviewOverviewResponse,
  ProjectStage,
  PublicReviewPortalPayload,
  ProviderEstimateResponse,
  ProviderPingResponse,
  ProviderSandboxProbeResponse,
  ProviderSlot,
  ProviderSlotInfo,
  ProvidersOverview,
  ReferenceAnalysisQueuedResponse,
  ReferenceAnalysisRecord,
  RoutingStrategy,
  SeriesItem,
  ShootabilityLintReport,
  ShotItem,
  ShotMutationResponse,
  ShotSourceMode,
  ShotSpecInputItem,
  SkillRecipeItem,
  SkillScope,
  SkillsListResponse,
  StrategistDiagnosis,
  TargetPlatform,
  LutPresetId,
  UpscaleCodec,
  UpscaleFactoryOverviewResponse,
  UpscaleInterpMode,
  AudioMixConfigItem,
  DualExportOverviewResponse,
  DualExportRecordItem,
  MasterAspectRatio,
  MasterPackagingOverviewResponse,
  PackagingTemplateId,
  QCOverviewResponse,
  QCReportItem,
  QCReworkActionType,
  QCReworkTaskItem,
  ReframeStrategy,
  ReviewCommentItem,
  ReviewMilestone,
  ReviewSessionItem,
  RevisionSubmitResponse,
  SfxPresetId,
  ShortDramaEpisodeRunItem,
  TalkingHeadRunItem,
  TimelineOverviewResponse,
  VaultProfileItem,
  ViralABMatrixRunItem,
} from "./types";

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000";

export class ApiClientError extends Error {
  code: string;
  status: number;
  detail: Record<string, unknown>;

  constructor(status: number, code: string, message: string, detail: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers || {}),
    },
  });

  if (res.status === 204) {
    return undefined as T;
  }

  let data: unknown = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }

  if (!res.ok) {
    const errObj =
      data && typeof data === "object" && "error" in data
        ? (data as { error: { code?: string; message?: string; detail?: Record<string, unknown> } }).error
        : null;
    throw new ApiClientError(
      res.status,
      errObj?.code || `HTTP_${res.status}`,
      errObj?.message || `请求失败（HTTP ${res.status}）`,
      errObj?.detail || {}
    );
  }

  return data as T;
}

export function mediaAbsoluteUrl(relativePath: string | null): string | null {
  if (!relativePath) return null;
  if (relativePath.startsWith("http")) return relativePath;
  return `${API_BASE}${relativePath}`;
}

export const api = {
  getHealth: () => request<HealthResponse>("/api/v1/health"),

  // Series
  listSeries: () => request<SeriesItem[]>("/api/v1/series"),
  createSeries: (body: { title: string; blueprint_type: BlueprintType; world_bible?: Record<string, unknown> }) =>
    request<SeriesItem>("/api/v1/series", { method: "POST", body: JSON.stringify(body) }),

  // Projects
  listProjects: (params?: { blueprint_type?: string; stage?: string; include_archived?: boolean; q?: string }) => {
    const qs = new URLSearchParams();
    if (params?.blueprint_type) qs.set("blueprint_type", params.blueprint_type);
    if (params?.stage) qs.set("stage", params.stage);
    if (params?.include_archived) qs.set("include_archived", "true");
    if (params?.q?.trim()) qs.set("q", params.q.trim());
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<ProjectItem[]>(`/api/v1/projects${suffix}`);
  },
  getProject: (id: string) => request<ProjectItem>(`/api/v1/projects/${id}`),
  createProject: (body: {
    title: string;
    blueprint_type: BlueprintType;
    intake_source: string;
    target_platform: TargetPlatform;
    aspect_ratio: AspectRatio;
    target_duration_ms: number;
    goal: string;
    brief_text: string;
    series_id?: string | null;
    budget_cap_cny: number;
    max_free_revisions: number;
  }) => request<ProjectItem>("/api/v1/projects", { method: "POST", body: JSON.stringify(body) }),
  updateProject: (id: string, body: Partial<{ title: string; brief_text: string; budget_cap_cny: number; target_duration_ms: number }>) =>
    request<ProjectItem>(`/api/v1/projects/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteProject: (id: string) => request<void>(`/api/v1/projects/${id}`, { method: "DELETE" }),
  transitionProject: (id: string, target_stage: ProjectStage, allow_watermarked_delivery = false) =>
    request<{ project: ProjectItem; previous_stage: ProjectStage; current_stage: ProjectStage; revision_incremented: boolean }>(
      `/api/v1/projects/${id}/transition`,
      { method: "POST", body: JSON.stringify({ target_stage, allow_watermarked_delivery }) }
    ),
  lockAnimatic: (id: string, locked: boolean) =>
    request<ProjectItem>(`/api/v1/projects/${id}/lock-animatic`, {
      method: "POST",
      body: JSON.stringify({ locked }),
    }),
  getBudget: (id: string) => request<BudgetSnapshot>(`/api/v1/projects/${id}/budget`),
  getComplianceGate: (id: string) => request<ComplianceGate>(`/api/v1/projects/${id}/compliance-gate`),
  listCosts: (id: string) => request<CostLedgerItem[]>(`/api/v1/projects/${id}/costs`),
  addCost: (
    id: string,
    body: {
      stage: string;
      adapter_type: AdapterType;
      provider: string;
      model_name: string;
      usage_units: number;
      unit_name: string;
      amount_cny: number;
      is_retry?: boolean;
      enforce_budget_cap?: boolean;
    }
  ) => request<CostLedgerItem>(`/api/v1/projects/${id}/costs`, { method: "POST", body: JSON.stringify(body) }),

  // Bible Assets
  listProjectBible: (projectId: string) => request<BibleAssetItem[]>(`/api/v1/projects/${projectId}/bible-assets`),
  createProjectBible: (
    projectId: string,
    body: {
      asset_type: BibleAssetType;
      name: string;
      canonical_prompt: string;
      anchor_media_ids: string[];
      ocr_required_texts: string[];
      locked: boolean;
    }
  ) =>
    request<BibleAssetItem>(`/api/v1/projects/${projectId}/bible-assets`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateBibleAsset: (
    assetId: string,
    body: Partial<{
      name: string;
      canonical_prompt: string;
      anchor_media_ids: string[];
      ocr_required_texts: string[];
      locked: boolean;
    }>
  ) =>
    request<BibleAssetItem>(`/api/v1/bible-assets/${assetId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteBibleAsset: (assetId: string) => request<void>(`/api/v1/bible-assets/${assetId}`, { method: "DELETE" }),

  // Media
  listMedia: (params?: { license_status?: string; media_kind?: MediaKind | ""; q?: string }) => {
    const qs = new URLSearchParams();
    if (params?.license_status) qs.set("license_status", params.license_status);
    if (params?.media_kind) qs.set("media_kind", params.media_kind);
    if (params?.q?.trim()) qs.set("q", params.q.trim());
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<MediaFileItem[]>(`/api/v1/media${suffix}`);
  },
  mountLocalFile: (body: {
    path: string;
    license_status: LicenseStatus;
    license_holder?: string | null;
    license_expires_at?: string | null;
  }) => request<{ media: MediaFileItem; deduplicated: boolean }>("/api/v1/media/mount", { method: "POST", body: JSON.stringify(body) }),
  uploadMediaFile: (file: File, licenseStatus: LicenseStatus, licenseHolder: string) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("license_status", licenseStatus);
    if (licenseHolder.trim()) fd.append("license_holder", licenseHolder.trim());
    return request<{ media: MediaFileItem; deduplicated: boolean }>("/api/v1/media/upload", {
      method: "POST",
      body: fd,
    });
  },
  updateMediaLicense: (
    mediaId: string,
    body: { license_status: LicenseStatus; license_holder?: string | null; license_expires_at?: string | null }
  ) =>
    request<MediaFileItem>(`/api/v1/media/${mediaId}/license`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteMedia: (mediaId: string) =>
    request<{ deleted_id: string; storage_mode: string; physical_file_deleted: boolean }>(`/api/v1/media/${mediaId}`, {
      method: "DELETE",
    }),

  // Orders
  listOrders: () => request<ClientOrderItem[]>("/api/v1/orders"),
  createOrder: (body: {
    project_id: string;
    client_name: string;
    quote_cny: number;
    deposit_cny: number;
    sync_project_budget_cap: boolean;
  }) => request<ClientOrderItem>("/api/v1/orders", { method: "POST", body: JSON.stringify(body) }),
  updateOrder: (id: string, body: Partial<{ status: OrderStatus; deposit_cny: number; quote_cny: number }>) =>
    request<ClientOrderItem>(`/api/v1/orders/${id}`, { method: "PATCH", body: JSON.stringify(body) }),

  // Jobs
  getQueueStatus: () => request<JobQueueStatus>("/api/v1/jobs/queue-status"),
  listJobs: () => request<JobItem[]>("/api/v1/jobs?limit=60"),
  submitJob: (body: {
    job_type: string;
    project_id?: string | null;
    requires_local_gpu?: boolean;
    max_retries?: number;
    payload?: Record<string, unknown>;
  }) => request<JobItem>("/api/v1/jobs", { method: "POST", body: JSON.stringify(body) }),
  cancelJob: (jobId: string) => request<JobItem>(`/api/v1/jobs/${jobId}/cancel`, { method: "POST" }),
  retryJob: (jobId: string) => request<JobItem>(`/api/v1/jobs/${jobId}/retry`, { method: "POST" }),

  // Providers & Billable Sandbox (Phase 2 Step 2.1 + 2.1.5)
  listProviders: () => request<ProvidersOverview>("/api/v1/providers"),
  updateProviderSlot: (
    slot: ProviderSlot,
    body: {
      provider?: string;
      model_name?: string;
      base_url?: string;
      api_key?: string;
      clear_api_key?: boolean;
      enabled?: boolean;
      notes?: string;
      routing_strategy?: RoutingStrategy;
    }
  ) =>
    request<ProviderSlotInfo>(`/api/v1/providers/${slot}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  pingProviderSlot: (slot: ProviderSlot) =>
    request<ProviderPingResponse>(`/api/v1/providers/${slot}/ping`, { method: "POST" }),
  estimateProviderCost: (body: {
    slot: ProviderSlot;
    model_name?: string;
    routing_strategy?: RoutingStrategy;
    quantity?: number;
    duration_s?: number;
    resolution?: string;
    text_chars?: number;
  }) =>
    request<ProviderEstimateResponse>("/api/v1/providers/estimate", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  runProviderSandboxProbe: (body: { project_id: string; slot: ProviderSlot; prompt?: string; stage?: string }) =>
    request<ProviderSandboxProbeResponse>("/api/v1/providers/sandbox/billable-probe", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // Skill Recipes (Phase 2 Step 2.1.5)
  listSkills: (params?: { scope?: string; category?: string; q?: string }) => {
    const qs = new URLSearchParams();
    if (params?.scope && params.scope !== "all") qs.set("scope", params.scope);
    if (params?.category && params.category !== "all") qs.set("category", params.category);
    if (params?.q?.trim()) qs.set("q", params.q.trim());
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<SkillsListResponse>(`/api/v1/skills${suffix}`);
  },
  createSkill: (body: {
    name: string;
    summary: string;
    scope: SkillScope;
    category: string;
    recommended_model: string;
    body_markdown: string;
    tags: string[];
  }) =>
    request<SkillRecipeItem>("/api/v1/skills", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteSkill: (skillId: string) =>
    request<{ deleted: boolean; id: string }>(`/api/v1/skills/${skillId}`, { method: "DELETE" }),

  // Reference Video Multimodal Analysis (Phase 2 Step 2.2)
  submitReferenceAnalysis: (
    projectId: string,
    body: {
      media_id: string;
      scene_threshold?: number;
      custom_focus?: string;
      model_tier?: "fast" | "balanced" | "pro";
    }
  ) =>
    request<ReferenceAnalysisQueuedResponse>(`/api/v1/projects/${projectId}/reference-analysis`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listReferenceAnalyses: (projectId: string) =>
    request<ReferenceAnalysisRecord[]>(`/api/v1/projects/${projectId}/reference-analysis`),
  getReferenceAnalysis: (projectId: string, analysisId: string) =>
    request<ReferenceAnalysisRecord>(`/api/v1/projects/${projectId}/reference-analysis/${analysisId}`),
  applyReferenceToBrief: (projectId: string, analysisId: string) =>
    request<ProjectItem>(`/api/v1/projects/${projectId}/reference-analysis/${analysisId}/apply-to-brief`, {
      method: "POST",
    }),

  // Plans, 3 Experts, Ad-Law Radar & 10-Rule Shootability Linter (Phase 2 Step 2.3)
  runStrategist: (projectId: string, extraNotes = "") =>
    request<{ diagnosis: StrategistDiagnosis; ledger_entries: CostLedgerItem[] }>(
      `/api/v1/projects/${projectId}/plans/strategize`,
      { method: "POST", body: JSON.stringify({ extra_notes: extraNotes }) }
    ),
  listPlans: (projectId: string) => request<PlanVersionItem[]>(`/api/v1/projects/${projectId}/plans`),
  generatePlan: (projectId: string, body: { direction_index: number; custom_instruction?: string }) =>
    request<{ plan: PlanVersionItem; project: ProjectItem; ledger_entries: CostLedgerItem[] }>(
      `/api/v1/projects/${projectId}/plans/generate`,
      { method: "POST", body: JSON.stringify(body) }
    ),
  saveManualPlan: (
    projectId: string,
    body: { script_text: string; direction_index?: number; base_version_id?: string | null }
  ) =>
    request<PlanVersionItem>(`/api/v1/projects/${projectId}/plans/manual`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  sanitizePlanAdLaw: (projectId: string, versionId: string) =>
    request<{
      plan: PlanVersionItem;
      replaced_count: number;
      warnings_before_count: number;
      warnings_after_count: number;
    }>(`/api/v1/projects/${projectId}/plans/${versionId}/sanitize-ad-law`, { method: "POST" }),
  rollbackPlan: (projectId: string, versionId: string) =>
    request<PlanVersionItem>(`/api/v1/projects/${projectId}/plans/${versionId}/rollback`, { method: "POST" }),
  compilePlanShots: (projectId: string, versionId: string, autoFix = true) =>
    request<{
      plan_version_id: string;
      shots: ShotItem[];
      lint_report: ShootabilityLintReport;
      fix_actions: string[];
      ledger_entries: CostLedgerItem[];
    }>(`/api/v1/projects/${projectId}/plans/${versionId}/compile-shots`, {
      method: "POST",
      body: JSON.stringify({ auto_fix: autoFix }),
    }),
  listPlanShots: (projectId: string, versionId: string) =>
    request<{ plan_version_id: string; shots: ShotItem[]; lint_report: ShootabilityLintReport }>(
      `/api/v1/projects/${projectId}/plans/${versionId}/shots`
    ),
  autofixPlanShots: (projectId: string, versionId: string) =>
    request<{
      plan_version_id: string;
      shots: ShotItem[];
      lint_report: ShootabilityLintReport;
      fix_actions: string[];
      ledger_entries: CostLedgerItem[];
    }>(`/api/v1/projects/${projectId}/plans/${versionId}/autofix-shots`, { method: "POST" }),
  lintPreview: (
    projectId: string,
    body: { shots: ShotSpecInputItem[]; script_text?: string; target_duration_ms?: number; apply_auto_fix?: boolean }
  ) =>
    request<LintPreviewResponse>(`/api/v1/projects/${projectId}/plans/lint-preview`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // Audio-Locked Pipeline & Interactive Shot Editor (Phase 2 Step 2.4)
  runAudioLock: (
    projectId: string,
    versionId: string,
    body: {
      source_mode: "ai_tts" | "uploaded_voice";
      uploaded_audio_media_id?: string | null;
      voice_id?: string;
      speed?: number;
      emotion?: string;
      include_bgm?: boolean;
      bgm_media_id?: string | null;
      bgm_mood?: string;
      allow_ad_law_override?: boolean;
    }
  ) =>
    request<{
      plan_version_id: string;
      alignment: AudioAlignmentPayload;
      shots: ShotItem[];
      lint_report: ShootabilityLintReport;
      ledger_entries: CostLedgerItem[];
    }>(`/api/v1/projects/${projectId}/plans/${versionId}/audio-lock`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getAudioLock: (projectId: string, versionId: string) =>
    request<{ plan_version_id: string; locked: boolean; alignment: AudioAlignmentPayload | null }>(
      `/api/v1/projects/${projectId}/plans/${versionId}/audio-lock`
    ),
  addShot: (
    projectId: string,
    versionId: string,
    body: {
      beat_label: string;
      duration_ms: number;
      shot_size: string;
      camera_motion: string;
      visual_desc: string;
      narration_text?: string;
      insert_at?: number | null;
    }
  ) =>
    request<ShotMutationResponse>(`/api/v1/projects/${projectId}/plans/${versionId}/shots`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateShot: (
    projectId: string,
    versionId: string,
    shotId: string,
    body: Partial<{
      beat_label: string;
      duration_ms: number;
      shot_size: string;
      camera_motion: string;
      visual_desc: string;
      narration_text: string;
    }>
  ) =>
    request<ShotMutationResponse>(`/api/v1/projects/${projectId}/plans/${versionId}/shots/${shotId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteShot: (projectId: string, versionId: string, shotId: string) =>
    request<ShotMutationResponse>(`/api/v1/projects/${projectId}/plans/${versionId}/shots/${shotId}`, {
      method: "DELETE",
    }),
  splitShot: (projectId: string, versionId: string, shotId: string, splitRatio = 0.5) =>
    request<ShotMutationResponse>(`/api/v1/projects/${projectId}/plans/${versionId}/shots/${shotId}/split`, {
      method: "POST",
      body: JSON.stringify({ split_ratio: splitRatio }),
    }),
  mergeShots: (projectId: string, versionId: string, shotIdA: string, shotIdB: string) =>
    request<ShotMutationResponse>(`/api/v1/projects/${projectId}/plans/${versionId}/shots/merge`, {
      method: "POST",
      body: JSON.stringify({ shot_id_a: shotIdA, shot_id_b: shotIdB }),
    }),
  reorderShots: (projectId: string, versionId: string, shotIds: string[]) =>
    request<ShotMutationResponse>(`/api/v1/projects/${projectId}/plans/${versionId}/shots/reorder`, {
      method: "POST",
      body: JSON.stringify({ shot_ids: shotIds }),
    }),
  syncShotsToAudio: (projectId: string, versionId: string) =>
    request<ShotMutationResponse>(`/api/v1/projects/${projectId}/plans/${versionId}/shots/sync-to-audio`, {
      method: "POST",
    }),

  // Animatic Keyframes, MP4 Render & Video Gate Probe (Phase 2 Step 2.5)
  submitAnimaticRender: (
    projectId: string,
    body?: { plan_version_id?: string | null; regenerate_keyframes?: boolean; fps?: number }
  ) =>
    request<{
      render_id: string;
      job_id: string;
      project_id: string;
      plan_version_id: string;
      shot_count: number;
      keyframes_to_generate: number;
      estimated_cost_cny: number;
      status: string;
      sse_url: string;
    }>(`/api/v1/projects/${projectId}/animatic/render`, {
      method: "POST",
      body: JSON.stringify(body || {}),
    }),
  listAnimaticRenders: (projectId: string) =>
    request<AnimaticOverviewResponse>(`/api/v1/projects/${projectId}/animatic`),
  getAnimaticRender: (projectId: string, renderId: string) =>
    request<AnimaticRenderRecord>(`/api/v1/projects/${projectId}/animatic/${renderId}`),
  probeVideoGate: (projectId: string) =>
    request<{ allowed: boolean; message: string; video_path: string; cost_cny: number }>(
      `/api/v1/projects/${projectId}/animatic/video-gate-probe`,
      { method: "POST" }
    ),

  // Phase 3 Step 3.1: RTX 4080 VRAM Arbiter & ComfyUI Headless Worker
  getJob: (jobId: string) => request<JobItem>(`/api/v1/jobs/${jobId}`),
  getGpuStudioStatus: () => request<GPUStudioStatusResponse>("/api/v1/gpu/status"),
  freeGpuVram: () =>
    request<{
      ok: boolean;
      comfyui_unloaded: boolean;
      comfyui_message: string;
      reclaimed_mib: number;
      vram_free_after_mib: number;
    }>("/api/v1/gpu/vram/free", { method: "POST" }),
  probeVramOomGuard: (body: { model_family: string; required_vram_gb: number; strict_vram_check?: boolean }) =>
    request<{ allowed: boolean; lease_id: string }>("/api/v1/gpu/vram/guard-probe", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listComfyTemplates: (previewTemplate?: string, lightingPreset?: string) => {
    const q = new URLSearchParams();
    if (previewTemplate) q.set("preview_template", previewTemplate);
    if (lightingPreset) q.set("lighting_preset", lightingPreset);
    const qs = q.toString();
    return request<ComfyTemplatesResponse>(`/api/v1/gpu/comfyui/templates${qs ? `?${qs}` : ""}`);
  },
  submitComfyRender: (body: {
    project_id?: string;
    template_id: "flux_keyframe" | "pulid_face_lock" | "iclight_product_relight";
    prompt: string;
    anchor_media_id?: string | null;
    lighting_preset?: string;
    width?: number;
    height?: number;
  }) =>
    request<{ job_id: string; status: string; marginal_cost_cny: number; sse_url: string }>(
      "/api/v1/gpu/comfyui/render",
      { method: "POST", body: JSON.stringify(body) }
    ),
  submitGpuStressTest: (body?: { project_id?: string; task_count?: number; hold_ms_per_task?: number }) =>
    request<{
      submitted_count: number;
      gpu_concurrency_limit: number;
      jobs: Array<{ job_id: string; sequence_index: number; model_family: string; label: string; required_vram_gb: number }>;
    }>("/api/v1/gpu/stress-test", {
      method: "POST",
      body: JSON.stringify(body || { task_count: 10, hold_ms_per_task: 60 }),
    }),

  // Phase 3 Step 3.2: Multi-Take Video Factory & First-Last Frame Anchoring
  getVideoFactory: (projectId: string) =>
    request<VideoFactoryOverviewResponse>(`/api/v1/projects/${projectId}/video-factory`),
  updateShotFrames: (
    projectId: string,
    shotId: string,
    body: { keyframe_media_id?: string | null; endframe_media_id?: string | null; clear_endframe?: boolean }
  ) =>
    request<VideoFactoryOverviewResponse>(`/api/v1/projects/${projectId}/shots/${shotId}/frames`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  generateShotTakes: (
    projectId: string,
    shotId: string,
    body: { take_count: number; tier: VideoTier; custom_prompt?: string | null; use_endframe?: boolean }
  ) =>
    request<{
      job_id: string;
      status: string;
      shot_id: string;
      take_count: number;
      tier: VideoTier;
      estimated_total_cny: number;
      sse_url: string;
    }>(`/api/v1/projects/${projectId}/shots/${shotId}/takes/generate`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  selectShotTake: (projectId: string, shotId: string, takeId: string) =>
    request<VideoFactoryOverviewResponse>(
      `/api/v1/projects/${projectId}/shots/${shotId}/takes/${takeId}/select`,
      { method: "POST" }
    ),
  markShotTakeWasted: (projectId: string, shotId: string, takeId: string, wasted: boolean) =>
    request<VideoFactoryOverviewResponse>(
      `/api/v1/projects/${projectId}/shots/${shotId}/takes/${takeId}/waste`,
      { method: "POST", body: JSON.stringify({ wasted }) }
    ),

  // Phase 3 Step 3.3: Budget Circuit Breaker & Signed Director Override
  getBudgetBreaker: (projectId: string) =>
    request<BudgetCircuitBreakerReport>(`/api/v1/projects/${projectId}/budget/breaker`),
  signBudgetOverride: (
    projectId: string,
    body: { new_budget_cap_cny: number; reason: string; signed_by: string }
  ) =>
    request<{ override: BudgetOverrideRecordItem; breaker: BudgetCircuitBreakerReport }>(
      `/api/v1/projects/${projectId}/budget/override`,
      { method: "POST", body: JSON.stringify(body) }
    ),
  drillBudgetBreaker: (
    projectId: string,
    body?: { simulated_cap_cny?: number; probe_video_cost_cny?: number }
  ) =>
    request<{ blocked: boolean; message: string }>(`/api/v1/projects/${projectId}/budget/breaker-drill`, {
      method: "POST",
      body: JSON.stringify(body || { simulated_cap_cny: 1.0, probe_video_cost_cny: 1.2 }),
    }),

  // Phase 3 Step 3.4: Local RTX 4080 4K/60fps/LUT Upscale Factory (¥0.00 Cloud Cost)
  getUpscale4080: (projectId: string) =>
    request<UpscaleFactoryOverviewResponse>(`/api/v1/projects/${projectId}/upscale-4080`),
  submitUpscale4080: (
    projectId: string,
    body: {
      take_ids?: string[] | null;
      lut_preset?: LutPresetId;
      target_fps?: number;
      interp_mode?: UpscaleInterpMode;
      grain_strength?: number;
      cas_strength?: number;
      codec?: UpscaleCodec;
      force_rerun?: boolean;
    }
  ) =>
    request<{
      job_id: string;
      status: string;
      project_id: string;
      target_take_count: number;
      lut_preset: LutPresetId;
      target_fps: number;
      requires_local_gpu: boolean;
      marginal_cloud_cost_cny: number;
      sse_url: string;
    }>(`/api/v1/projects/${projectId}/upscale-4080`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  upscaleDownloadUrl: (projectId: string, mediaId: string) =>
    `${API_BASE}/api/v1/projects/${projectId}/upscale-4080/${mediaId}/download`,

  // Phase 4 Step 4.1: 6-Track Timeline IR & Three-Track Sidechain Loudness Mixer
  getTimeline: (projectId: string) =>
    request<TimelineOverviewResponse>(`/api/v1/projects/${projectId}/timeline`),
  compileTimeline: (projectId: string, body?: { auto_populate_sfx?: boolean; fps?: number }) =>
    request<TimelineOverviewResponse>(`/api/v1/projects/${projectId}/timeline/compile`, {
      method: "POST",
      body: JSON.stringify(body || { auto_populate_sfx: true, fps: 30 }),
    }),
  updateTimelineMixConfig: (projectId: string, body: AudioMixConfigItem) =>
    request<TimelineOverviewResponse>(`/api/v1/projects/${projectId}/timeline/mix-config`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  addTimelineSfx: (
    projectId: string,
    body: { preset_id: SfxPresetId; timeline_start_ms: number; label?: string }
  ) =>
    request<TimelineOverviewResponse>(`/api/v1/projects/${projectId}/timeline/sfx`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  removeTimelineSfx: (projectId: string, clipId: string) =>
    request<TimelineOverviewResponse>(`/api/v1/projects/${projectId}/timeline/sfx/${clipId}`, {
      method: "DELETE",
    }),
  submitTimelineAudioMix: (projectId: string) =>
    request<{
      job_id: string;
      status: string;
      project_id: string;
      target_lufs: number;
      target_true_peak_dbtp: number;
      sidechain_enabled: boolean;
      sse_url: string;
    }>(`/api/v1/projects/${projectId}/timeline/mix-master`, {
      method: "POST",
    }),
  timelineMasterDownloadUrl: (projectId: string, mediaId: string) =>
    `${API_BASE}/api/v1/projects/${projectId}/timeline/mix-master/${mediaId}/download`,
  playTimelineAudioLocal: (
    projectId: string,
    mediaId: string,
    mode: "speaker" | "system_app" = "speaker"
  ) =>
    request<{ ok: boolean; media_id: string; original_name: string; mode: string; message: string }>(
      `/api/v1/projects/${projectId}/timeline/audio/${mediaId}/play-local`,
      { method: "POST", body: JSON.stringify({ mode }) }
    ),
  stopTimelineAudioLocal: (projectId: string) =>
    request<{ ok: boolean; message: string }>(`/api/v1/projects/${projectId}/timeline/audio/stop-local`, {
      method: "POST",
    }),
  controlLocalAudioDeck: (
    projectId: string,
    body: {
      action: "play" | "pause" | "resume" | "seek" | "stop" | "status";
      media_id?: string | null;
      position_ms?: number | null;
      auto_play?: boolean;
    }
  ) =>
    request<{
      supported: boolean;
      state: "playing" | "paused" | "stopped";
      media_id: string | null;
      position_ms: number;
      duration_ms: number;
      message: string;
    }>(`/api/v1/projects/${projectId}/timeline/audio/deck`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getLocalAudioDeckStatus: (projectId: string) =>
    request<{
      supported: boolean;
      state: "playing" | "paused" | "stopped";
      media_id: string | null;
      position_ms: number;
      duration_ms: number;
      message: string;
    }>(`/api/v1/projects/${projectId}/timeline/audio/deck/status`),
  getAudioWaveform: (projectId: string, mediaId: string, buckets = 72) =>
    request<{ media_id: string; duration_ms: number; peaks: number[] }>(
      `/api/v1/projects/${projectId}/timeline/audio/${mediaId}/waveform?buckets=${buckets}`
    ),

  // Phase 4 Step 4.2: Multi-Aspect Commercial Packaging & RTX 4080 NVENC Master Render
  getMastersOverview: (projectId: string) =>
    request<MasterPackagingOverviewResponse>(`/api/v1/projects/${projectId}/masters`),
  submitMastersRender: (
    projectId: string,
    body: {
      aspects: MasterAspectRatio[];
      template_id: PackagingTemplateId;
      reframe_strategy?: ReframeStrategy;
      codec?: "h264_nvenc" | "hevc_nvenc";
      brand_tagline?: string;
      require_clean_master?: boolean;
      fps?: number;
    }
  ) =>
    request<{
      job_id: string;
      status: string;
      project_id: string;
      aspects: MasterAspectRatio[];
      template_id: PackagingTemplateId;
      watermark_enforced: boolean;
      requires_local_gpu: boolean;
      sse_url: string;
    }>(`/api/v1/projects/${projectId}/masters/render`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  masterDownloadUrl: (projectId: string, mediaId: string) =>
    `${API_BASE}/api/v1/projects/${projectId}/masters/${mediaId}/download`,
  openMasterLocalPlayer: (projectId: string, mediaId: string) =>
    request<{ ok: boolean; media_id: string; message: string }>(
      `/api/v1/projects/${projectId}/masters/${mediaId}/open-local`,
      { method: "POST" }
    ),

  // Phase 4 Step 4.3: Jianying Pro Draft & OpenTimelineIO (.otio) / FCPXML Dual Export
  getDualExports: (projectId: string) =>
    request<DualExportOverviewResponse>(`/api/v1/projects/${projectId}/exports`),
  exportJianyingDraft: (
    projectId: string,
    body?: {
      draft_name?: string;
      copy_media_into_draft?: boolean;
      install_to_local_jianying?: boolean;
      require_clean_export?: boolean;
    }
  ) =>
    request<DualExportRecordItem>(`/api/v1/projects/${projectId}/exports/jianying`, {
      method: "POST",
      body: JSON.stringify(body || {}),
    }),
  exportOtioBundle: (
    projectId: string,
    body?: {
      bundle_name?: string;
      copy_media_into_bundle?: boolean;
      require_clean_export?: boolean;
    }
  ) =>
    request<DualExportRecordItem>(`/api/v1/projects/${projectId}/exports/otio`, {
      method: "POST",
      body: JSON.stringify(body || {}),
    }),
  exportZipDownloadUrl: (projectId: string, exportId: string) =>
    `${API_BASE}/api/v1/projects/${projectId}/exports/${exportId}/download`,
  openExportFolder: (projectId: string, exportId: string) =>
    request<{ ok: boolean; path: string; message: string }>(
      `/api/v1/projects/${projectId}/exports/${exportId}/open-folder`,
      { method: "POST" }
    ),

  // Phase 4 Step 4.4: Dual-Layer Auto QC Gate & Shot-Level One-Click Rework
  getQcOverview: (projectId: string) =>
    request<QCOverviewResponse>(`/api/v1/projects/${projectId}/qc`),
  runDualLayerQc: (projectId: string, body?: { refresh_timeline_if_missing?: boolean }) =>
    request<QCReportItem>(`/api/v1/projects/${projectId}/qc/run`, {
      method: "POST",
      body: JSON.stringify(body || { refresh_timeline_if_missing: true }),
    }),
  executeQcRework: (
    projectId: string,
    body: {
      report_id?: string;
      issue_id?: string;
      shot_id?: string;
      action?: QCReworkActionType;
      dispatch_live_job?: boolean;
    }
  ) =>
    request<QCReworkTaskItem>(`/api/v1/projects/${projectId}/qc/rework`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  patchSubtitlePosition: (
    projectId: string,
    body: { shot_id?: string; clip_id?: string; safe_zone_y_norm: number }
  ) =>
    request<{
      project_id: string;
      clip_id: string;
      shot_id: string | null;
      text: string | null;
      before_y_norm: number | null;
      after_y_norm: number;
    }>(`/api/v1/projects/${projectId}/qc/subtitle-position`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  // Phase 5 Step 5.1: Four Specialized DAG Blueprints (Talking Head / Short Drama / Viral A-B)
  getBlueprintsCatalog: () =>
    request<BlueprintCatalogItem[]>("/api/v1/blueprints/catalog"),
  getProjectBlueprint: (projectId: string) =>
    request<ProjectBlueprintOverviewResponse>(`/api/v1/projects/${projectId}/blueprint`),
  runTalkingHeadDag: (
    projectId: string,
    body?: {
      script_lines?: string[];
      quote_cards?: string[];
      source_audio_media_id?: string;
      host_portrait_media_id?: string;
      silence_db?: number;
      min_silence_sec?: number;
    }
  ) =>
    request<TalkingHeadRunItem>(`/api/v1/projects/${projectId}/blueprints/talking-head/run`, {
      method: "POST",
      body: JSON.stringify(body || {}),
    }),
  runShortDramaEpisodeDag: (
    projectId: string,
    body?: { auto_fix_axis?: boolean; reject_on_axis_violation?: boolean }
  ) =>
    request<ShortDramaEpisodeRunItem>(`/api/v1/projects/${projectId}/blueprints/short-drama/render-episode`, {
      method: "POST",
      body: JSON.stringify(body || { auto_fix_axis: false, reject_on_axis_violation: true }),
    }),
  runViralAbMatrixDag: (
    projectId: string,
    body?: { body_headline?: string; body_duration_ms?: number }
  ) =>
    request<ViralABMatrixRunItem>(`/api/v1/projects/${projectId}/blueprints/viral-ab/run`, {
      method: "POST",
      body: JSON.stringify(body || {}),
    }),

  // Phase 5 Step 5.2: Lightweight Frame.io External Client Review Portal
  getProjectReviews: (projectId: string) =>
    request<ProjectReviewOverviewResponse>(`/api/v1/projects/${projectId}/reviews`),
  createReviewSession: (
    projectId: string,
    body: {
      client_name: string;
      milestone?: ReviewMilestone;
      media_id?: string;
      expires_hours?: number;
      burn_physical_watermark?: boolean;
    }
  ) =>
    request<ReviewSessionItem>(`/api/v1/projects/${projectId}/reviews/sessions`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  revokeReviewSession: (projectId: string, token: string) =>
    request<ReviewSessionItem>(`/api/v1/projects/${projectId}/reviews/sessions/${token}/revoke`, {
      method: "POST",
    }),
  toggleReviewCommentResolved: (projectId: string, commentId: string, resolved: boolean) =>
    request<ReviewCommentItem>(`/api/v1/projects/${projectId}/reviews/comments/${commentId}`, {
      method: "PATCH",
      body: JSON.stringify({ resolved }),
    }),
  dispatchCommentShotRework: (projectId: string, commentId: string, takeCount = 2) =>
    request<CommentShotReworkResponse>(
      `/api/v1/projects/${projectId}/reviews/comments/${commentId}/rework-shot`,
      { method: "POST", body: JSON.stringify({ take_count: takeCount }) }
    ),
  applyCommentRework: (projectId: string, commentId: string) =>
    request<ReviewCommentItem>(
      `/api/v1/projects/${projectId}/reviews/comments/${commentId}/apply-rework`,
      { method: "POST" }
    ),
  updateChangeOrderStatus: (
    projectId: string,
    changeOrderId: string,
    status: "pending_client_approval" | "approved" | "waived" | "paid"
  ) =>
    request<ChangeOrderItem>(
      `/api/v1/projects/${projectId}/reviews/change-orders/${changeOrderId}/status`,
      { method: "POST", body: JSON.stringify({ status }) }
    ),

  // Public External Review Portal Endpoints (Token Auth)
  getPublicReviewPortal: (token: string) =>
    request<PublicReviewPortalPayload>(`/api/v1/review-portal/${token}`),
  submitPortalPinComment: (
    token: string,
    body: {
      timestamp_ms: number;
      coord_x_norm?: number | null;
      coord_y_norm?: number | null;
      author_name?: string;
      comment_text: string;
    }
  ) =>
    request<ReviewCommentItem>(`/api/v1/review-portal/${token}/comments`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  submitPortalRevisionRound: (token: string, reason: string) =>
    request<RevisionSubmitResponse>(`/api/v1/review-portal/${token}/request-revision`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  approvePortalMilestoneLock: (
    token: string,
    body?: { approved_by?: string; approval_note?: string }
  ) =>
    request<MilestoneLockCertificateItem>(`/api/v1/review-portal/${token}/approve-lock`, {
      method: "POST",
      body: JSON.stringify(body || {}),
    }),

  // Phase 5 Step 5.3: Commercial OS Dashboard, ¥0.00 Cost Ledger Reconciliation & AIGC Compliance
  getCommercialDashboard: () =>
    request<CommercialDashboardResponse>("/api/v1/commercial/dashboard"),
  getProjectReconcile: (projectId: string) =>
    request<ProjectReconciliationDetailResponse>(`/api/v1/commercial/projects/${projectId}/reconcile`),
  getAigcPolicy: (projectId: string) =>
    request<AigcCompliancePolicyItem>(`/api/v1/commercial/projects/${projectId}/aigc-compliance`),
  updateAigcPolicy: (
    projectId: string,
    body: {
      explicit_badge_enabled: boolean;
      badge_text?: string;
      end_card_disclosure_enabled: boolean;
      implicit_metadata_enabled: boolean;
      provider_label?: string;
    }
  ) =>
    request<AigcCompliancePolicyItem>(`/api/v1/commercial/projects/${projectId}/aigc-compliance`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),

  // API Key 多厂商档案库（顶栏/侧边栏展开管理）
  getApiKeyVault: () => request<ApiKeyVaultOverview>("/api/v1/providers/vault"),
  saveApiKeyProfile: (body: {
    profile_id?: string | null;
    label: string;
    vendor_id: string;
    base_url?: string;
    api_key?: string | null;
    supported_slots?: ProviderSlot[];
    default_models?: Record<string, string>;
    routing_strategy?: RoutingStrategy;
    notes?: string;
  }) =>
    request<{ profile: VaultProfileItem; overview: ApiKeyVaultOverview }>("/api/v1/providers/vault", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteApiKeyProfile: (profileId: string) =>
    request<{ deleted_id: string; remaining_count: number; overview: ApiKeyVaultOverview }>(
      `/api/v1/providers/vault/${profileId}`,
      { method: "DELETE" }
    ),
  activateApiKeyProfile: (
    profileId: string,
    body?: {
      slots?: ProviderSlot[];
      model_overrides?: Record<string, string>;
      routing_strategy?: RoutingStrategy;
    }
  ) =>
    request<{
      activated_profile_id: string;
      activated_label: string;
      activated_slots: ProviderSlot[];
      overview: ApiKeyVaultOverview;
    }>(`/api/v1/providers/vault/${profileId}/activate`, {
      method: "POST",
      body: JSON.stringify(body || {}),
    }),
  resetApiKeyVaultToLocal: (slots?: ProviderSlot[]) =>
    request<ApiKeyVaultOverview>("/api/v1/providers/vault/reset-local", {
      method: "POST",
      body: JSON.stringify(slots ? { slots } : {}),
    }),

  // AIVS 3.0：多模态创意理解与四源混剪引擎
  getHybridOverview: (projectId: string) =>
    request<HybridStudioOverview>(`/api/v1/projects/${projectId}/hybrid`),
  indexHybridMedia: (
    projectId: string,
    body?: { media_ids?: string[]; creative_context?: string; force_reindex?: boolean }
  ) =>
    request<{
      project_id: string;
      indexed_count: number;
      image_count: number;
      video_count: number;
      cloud_vision_used: boolean;
      vision_provider: string;
      vision_model: string;
      total_cost_cny: number;
      warnings: string[];
      overview: HybridStudioOverview;
    }>(`/api/v1/projects/${projectId}/hybrid/index-media`, {
      method: "POST",
      body: JSON.stringify(body || {}),
    }),
  generateHybridPlan: (
    projectId: string,
    body: {
      creative_prompt: string;
      media_ids?: string[];
      mix_style?: HybridMixStyle;
      target_duration_sec?: number;
      auto_index_missing?: boolean;
    }
  ) =>
    request<{
      project_id: string;
      plan_version_id: string;
      version_no: number;
      concept_title: string;
      llm_provider: string;
      llm_model: string;
      llm_cost_cny: number;
      overview: HybridStudioOverview;
    }>(`/api/v1/projects/${projectId}/hybrid/plan`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  patchHybridShot: (
    projectId: string,
    shotId: string,
    body: {
      source_mode?: ShotSourceMode;
      source_media_id?: string | null;
      clear_source_media?: boolean;
      trim_in_ms?: number | null;
      trim_out_ms?: number | null;
      camera_motion?: string;
      ai_generation_prompt?: string;
      visual_desc?: string;
      narration_text?: string;
    }
  ) =>
    request<HybridStudioOverview>(`/api/v1/projects/${projectId}/hybrid/shots/${shotId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  submitHybridProduction: (
    projectId: string,
    body?: { shot_ids?: string[]; prefer_t2i_plus_motion?: boolean; auto_lock_animatic?: boolean }
  ) =>
    request<{ job_id: string; status: string; project_id: string; sse_url: string }>(
      `/api/v1/projects/${projectId}/hybrid/produce`,
      {
        method: "POST",
        body: JSON.stringify(body || { prefer_t2i_plus_motion: true, auto_lock_animatic: true }),
      }
    ),

  // AIVS 3.1：一句话全自动制片总控（Autopilot）
  getAutopilotState: (projectId: string) =>
    request<AutopilotStateRecord>(`/api/v1/projects/${projectId}/autopilot`),
  triggerAutopilotRun: (
    projectId: string,
    body: {
      seed_prompt?: string;
      mode?: "full_to_animatic" | "single_stage";
      target_stage?: AutopilotStageId | null;
      enable_web_search?: boolean;
      auto_lock_bible?: boolean;
      generate_bible_images?: boolean;
    }
  ) =>
    request<{
      job_id: string;
      status: string;
      project_id: string;
      mode: string;
      target_stage: AutopilotStageId | null;
      sse_url: string;
    }>(`/api/v1/projects/${projectId}/autopilot/run`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  patchAutopilotDossier: (
    projectId: string,
    body: {
      seed_prompt?: string;
      core_premise?: string;
      master_style_prompt?: string;
      visual_authenticity_rules?: string[];
      forbidden_anachronisms?: string[];
    }
  ) =>
    request<AutopilotStateRecord>(`/api/v1/projects/${projectId}/autopilot/dossier`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  // AIVS 4.0：真·短剧全流程制片工坊（Drama Studio）
  getDramaStudio: (projectId: string) =>
    request<DramaStudioOverview>(`/api/v1/projects/${projectId}/drama`),
  bootstrapDramaEpisode: (projectId: string, body?: { premise?: string; episode_no?: number }) =>
    request<DramaStudioOverview>(`/api/v1/projects/${projectId}/drama/bootstrap`, {
      method: "POST",
      body: JSON.stringify(body || {}),
    }),
  patchDramaCharacter: (
    projectId: string,
    charId: string,
    body: Partial<{
      name: string;
      role_title: string;
      appearance_anchor_en: string;
      voice_id: string;
      voice_label: string;
      view_front_media_id: string;
      view_closeup_media_id: string;
      view_side_media_id: string;
      view_detail_media_id: string;
      locked: boolean;
    }>
  ) =>
    request<DramaStudioOverview>(`/api/v1/projects/${projectId}/drama/characters/${charId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  patchDramaShot: (
    projectId: string,
    shotId: string,
    body: Partial<{
      duration_ms: number;
      shot_size: string;
      camera_angle: string;
      camera_motion: string;
      staging_axis: string;
      action_start: string;
      action_middle: string;
      action_end: string;
      speaker_character_id: string;
      speaker_name: string;
      dialogue: string;
      sfx_cue: string;
      first_frame_prompt: string;
      negative_prompt: string;
      video_motion_prompt: string;
      generation_channel: DramaGenerationChannel;
      first_frame_media_id: string;
      director3d_ref_media_id: string;
      selected_video_take_id: string;
      trim_in_ms: number;
      trim_out_ms: number;
      transition_out: "cut" | "crossfade_200ms" | "flash_black_150ms";
    }>
  ) =>
    request<DramaStudioOverview>(`/api/v1/projects/${projectId}/drama/shots/${shotId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  exportDramaShotComfyWorkflow: (projectId: string, shotId: string) =>
    request<{ shot_id: string; shot_no: number; mode: string; workflow_graph: Record<string, unknown> }>(
      `/api/v1/projects/${projectId}/drama/shots/${shotId}/comfyui-workflow`
    ),
  submitDramaGenerateKeyframes: (projectId: string, body?: { overwrite_existing?: boolean }) =>
    request<{ job_id: string; status: string; project_id: string; sse_url: string }>(
      `/api/v1/projects/${projectId}/drama/generate-keyframes`,
      { method: "POST", body: JSON.stringify(body || { overwrite_existing: false }) }
    ),
  submitDramaGenerateVideos: (
    projectId: string,
    body?: { shot_ids?: string[]; allow_local_fallback?: boolean }
  ) =>
    request<{ job_id: string; status: string; project_id: string; sse_url: string }>(
      `/api/v1/projects/${projectId}/drama/generate-videos`,
      { method: "POST", body: JSON.stringify(body || { allow_local_fallback: true }) }
    ),
  submitDramaGenerateVoices: (
    projectId: string,
    body?: { shot_ids?: string[]; overwrite_existing?: boolean }
  ) =>
    request<{ job_id: string; status: string; project_id: string; sse_url: string }>(
      `/api/v1/projects/${projectId}/drama/generate-voices`,
      { method: "POST", body: JSON.stringify(body || { overwrite_existing: true }) }
    ),
  submitDramaFullAuto: (
    projectId: string,
    body?: { overwrite_voices?: boolean; allow_local_fallback?: boolean }
  ) =>
    request<{ job_id: string; status: string; project_id: string; sse_url: string }>(
      `/api/v1/projects/${projectId}/drama/run-full-auto`,
      { method: "POST", body: JSON.stringify(body || { overwrite_voices: true, allow_local_fallback: true }) }
    ),
  submitDramaAssembleEpisode: (projectId: string) =>
    request<{ job_id: string; status: string; project_id: string; sse_url: string }>(
      `/api/v1/projects/${projectId}/drama/assemble`,
      { method: "POST" }
    ),
};
