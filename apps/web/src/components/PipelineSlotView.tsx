"use client";

import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  FolderOpen,
  KeyRound,
  Layers,
  Lock,
  Play,
  Plug,
  Save,
  ShieldCheck,
  Unlock,
  Wifi,
} from "lucide-react";
import { ApiClientError, api } from "@/lib/api";
import { BIBLE_TYPE_LABELS, STAGE_LABELS, formatCny } from "@/lib/labels";
import type {
  BibleAssetItem,
  HealthResponse,
  ProjectItem,
  ProviderPingResponse,
  ProviderSlot,
  ProviderSlotInfo,
  ProvidersOverview,
  RoutingStrategy,
} from "@/lib/types";
import type { PipelineStepSpec } from "./StudioIcons3D";

export function PipelineStepSlotView({
  step,
  projects,
  onOpenProject,
  onOpenFileDrawer,
}: {
  step: PipelineStepSpec;
  projects: ProjectItem[];
  onOpenProject: (id: string) => void;
  onOpenFileDrawer: () => void;
}) {
  const isReady = step.status === "ready";
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
        <div>
          <div className="flex items-center gap-3">
            <span className="tabular rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)] px-2.5 py-1 text-[13px] font-semibold text-[var(--accent-bright)]">
              STEP {step.index}
            </span>
            <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
              {step.title}
            </h1>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[12px] font-medium ${
                isReady
                  ? "bg-[var(--ok-surface)] text-[var(--ok)]"
                  : "border border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
              }`}
            >
              {step.statusLabel}
            </span>
          </div>
          <p className="mt-2 max-w-3xl text-[14px] text-[var(--text-secondary)]">{step.contractSummary}</p>
        </div>

        <button
          type="button"
          onClick={onOpenFileDrawer}
          className="inline-flex items-center gap-2 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3.5 py-2 text-[13px] font-medium text-[var(--text-primary)] hover:border-[var(--accent)]"
        >
          <FolderOpen className="h-4 w-4 text-[var(--accent)]" />
          快捷存 / 调文件
        </button>
      </div>

      {/* 输入输出契约预留卡 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">上游输入接口</h2>
          <ul className="mt-3 space-y-2 text-[14px] text-[var(--text-secondary)]">
            {step.inputs.map((item) => (
              <li key={item} className="flex items-center gap-2.5">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-[var(--accent)]" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">标准化交付产物</h2>
          <ul className="mt-3 space-y-2 text-[14px] text-[var(--text-secondary)]">
            {step.outputs.map((item) => (
              <li key={item} className="flex items-center gap-2.5">
                <Layers className="h-4 w-4 shrink-0 text-[var(--ok)]" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[13px] text-[var(--text-muted)]">已预留后端契约路由槽位</div>
            <div className="mt-1 font-mono text-[13px] text-[var(--accent-bright)]">{step.apiSlot}</div>
          </div>
          {projects.length > 0 && (
            <button
              type="button"
              onClick={() => onOpenProject(projects[0].id)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-4 py-2 text-[13px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent-bright)]"
            >
              前往项目制片台操作（{projects[0].title.slice(0, 14)}…）
              <ArrowRight className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export function BibleHubView({
  projects,
  onOpenProject,
}: {
  projects: ProjectItem[];
  onOpenProject: (id: string) => void;
}) {
  const [rows, setRows] = useState<Array<{ project: ProjectItem; asset: BibleAssetItem }>>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    Promise.all(
      projects.map(async (p) => {
        const list = await api.listProjectBible(p.id);
        return list.map((asset) => ({ project: p, asset }));
      })
    )
      .then((nested) => {
        if (active) setRows(nested.flat());
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [projects]);

  return (
    <div className="space-y-6">
      <div className="border-b border-[var(--border-subtle)] pb-5">
        <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
          视觉与品牌圣经总库
        </h1>
        <p className="mt-1 text-[14px] text-[var(--text-secondary)]">
          集中管理跨项目的产品主体锚定、企业 VI 规范、OCR 必保文字与角色声纹资产（Asset-First）。
        </p>
      </div>

      {loading ? (
        <div className="py-12 text-center text-[14px] text-[var(--text-muted)]">正在读取全库圣经资产...</div>
      ) : rows.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-6 py-12 text-center text-[14px] text-[var(--text-muted)]">
          暂无圣经资产，请进入任意商业项目制片台新建并锁定产品或品牌 VI 圣经。
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {rows.map(({ project, asset }) => (
            <button
              key={`${project.id}-${asset.id}`}
              type="button"
              onClick={() => onOpenProject(project.id)}
              className="flex flex-col justify-between rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 text-left transition-colors hover:border-[var(--accent-border)]"
            >
              <div>
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="text-[16px] font-semibold text-[var(--text-primary)]">{asset.name}</div>
                    <div className="mt-0.5 text-[13px] text-[var(--text-muted)]">
                      {BIBLE_TYPE_LABELS[asset.asset_type]} · 所属项目：{project.title}
                    </div>
                  </div>
                  <span
                    className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[12px] font-medium ${
                      asset.locked
                        ? "bg-[var(--ok-surface)] text-[var(--ok)]"
                        : "bg-[var(--bg-elevated)] text-[var(--text-muted)]"
                    }`}
                  >
                    {asset.locked ? <Lock className="h-3 w-3" /> : <Unlock className="h-3 w-3" />}
                    {asset.locked ? "已锁定" : "草稿"}
                  </span>
                </div>
                <p className="mt-3 line-clamp-2 text-[14px] text-[var(--text-secondary)]">{asset.canonical_prompt}</p>
              </div>

              <div className="mt-4 flex items-center justify-between border-t border-[var(--border-subtle)] pt-3 text-[13px]">
                <span className="text-[var(--accent-bright)]">
                  {asset.ocr_required_texts.length > 0
                    ? `OCR 必保：${asset.ocr_required_texts.join(" / ")}`
                    : `阶段：${STAGE_LABELS[project.stage]}`}
                </span>
                <span className="text-[var(--text-muted)]">进入编辑 →</span>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function ModelsSystemView({
  health,
  projects,
  providersOverview,
  onRefreshAll,
  onNotify,
}: {
  health: HealthResponse | null;
  projects: ProjectItem[];
  providersOverview: ProvidersOverview | null;
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}) {
  const gpu = health?.toolchain.gpu;
  const slots = providersOverview?.slots || [];

  const [editingSlot, setEditingSlot] = useState<ProviderSlot | null>(null);
  const [formProvider, setFormProvider] = useState("");
  const [formModel, setFormModel] = useState("");
  const [formBaseUrl, setFormBaseUrl] = useState("");
  const [formApiKey, setFormApiKey] = useState("");
  const [formStrategy, setFormStrategy] = useState<RoutingStrategy>("local_first");
  const [busySlot, setBusySlot] = useState<ProviderSlot | null>(null);
  const [pingMap, setPingMap] = useState<Partial<Record<ProviderSlot, ProviderPingResponse>>>({});

  const [probeProjectId, setProbeProjectId] = useState<string>(projects[0]?.id || "");
  const [probeBusy, setProbeBusy] = useState<ProviderSlot | null>(null);
  const [probeResult, setProbeResult] = useState<{
    ok: boolean;
    slot: ProviderSlot;
    title: string;
    detail: string;
  } | null>(null);

  useEffect(() => {
    if (!probeProjectId && projects.length > 0) {
      setProbeProjectId(projects[0].id);
    }
  }, [projects, probeProjectId]);

  const startEdit = (slotInfo: ProviderSlotInfo) => {
    setEditingSlot(slotInfo.slot);
    setFormProvider(slotInfo.provider);
    setFormModel(slotInfo.model_name);
    setFormBaseUrl(slotInfo.base_url);
    setFormStrategy(slotInfo.routing_strategy || "local_first");
    setFormApiKey("");
  };

  const applyPreset = (slotInfo: ProviderSlotInfo, providerKey: string) => {
    const preset = slotInfo.presets.find((p) => p.provider === providerKey);
    setFormProvider(providerKey);
    if (preset) {
      setFormModel(preset.model_name);
      setFormBaseUrl(preset.base_url);
    }
  };

  const handleSaveSlot = async (slot: ProviderSlot) => {
    setBusySlot(slot);
    try {
      await api.updateProviderSlot(slot, {
        provider: formProvider,
        model_name: formModel,
        base_url: formBaseUrl,
        routing_strategy: formStrategy,
        ...(formApiKey.trim() ? { api_key: formApiKey.trim() } : {}),
      });
      await onRefreshAll();
      setEditingSlot(null);
      setFormApiKey("");
      onNotify(`模型槽位 [${slot}] 已热切换为 ${formProvider} / ${formModel}（无需重启引擎）`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "保存模型路由失败", "error");
    } finally {
      setBusySlot(null);
    }
  };

  const handlePing = async (slot: ProviderSlot) => {
    setBusySlot(slot);
    try {
      const res = await api.pingProviderSlot(slot);
      setPingMap((prev) => ({ ...prev, [slot]: res }));
      onNotify(`[${slot}] ${res.message}（${res.latency_ms}ms）`, res.ok ? "ok" : "error");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "连通性体检失败", "error");
    } finally {
      setBusySlot(null);
    }
  };

  const handleSandboxProbe = async (slot: ProviderSlot) => {
    const pid = probeProjectId || projects[0]?.id;
    if (!pid) {
      onNotify("请先创建至少一个制片项目再执行计费沙盒联调", "error");
      return;
    }
    setProbeBusy(slot);
    setProbeResult(null);
    try {
      const res = await api.runProviderSandboxProbe({ project_id: pid, slot });
      await onRefreshAll();
      const totalCny = res.ledger_entries.reduce((s, e) => s + e.amount_cny, 0);
      setProbeResult({
        ok: true,
        slot,
        title: `@billable_call 联调成功 · 自动落账 ${formatCny(totalCny)}（共 ${res.ledger_entries.length} 笔）`,
        detail: `项目最新实耗 ${formatCny(res.budget.spent_cny)} / 红线 ${formatCny(res.budget.budget_cap_cny)} · 输出摘要：${JSON.stringify(res.output).slice(0, 220)}`,
      });
      onNotify(`槽位 [${slot}] 已完成真实计费落账（+${formatCny(totalCny)}）`, "ok");
    } catch (err) {
      if (err instanceof ApiClientError) {
        setProbeResult({
          ok: false,
          slot,
          title: `工业硬门禁已生效 [${err.code}]（HTTP ${err.status}）`,
          detail: err.message,
        });
        onNotify(`硬门禁拦截 [${err.code}]：${err.message}`, "error");
      } else {
        onNotify(err instanceof Error ? err.message : "沙盒联调失败", "error");
      }
    } finally {
      setProbeBusy(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
        <div>
          <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
            六大模型路由、自动算力账本与本机 4080 体检
          </h1>
          <p className="mt-1 text-[14px] text-[var(--text-secondary)]">
            不绑定单一厂商：在线热切换云端/本地/离线驱动，所有调用统一经过 @billable_call 并发预占与 25% 预算硬熔断。
          </p>
        </div>

        <div className="flex items-center gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-2 text-[12.5px]">
          <Activity className="h-3.5 w-3.5 text-[var(--accent)]" />
          <span className="text-[var(--text-muted)]">全局并发在途预占：</span>
          <span className="tabular font-semibold text-[var(--accent-bright)]">
            {formatCny(providersOverview?.total_reserved_cny ?? 0)}
          </span>
          <span className="text-[var(--text-muted)]">（{providersOverview?.active_reservations ?? 0} 笔）</span>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <div className="flex items-center gap-2 text-[13px] text-[var(--text-muted)]">
            <Cpu className="h-4 w-4 text-[var(--accent)]" />
            本地 GPU 算力节点
          </div>
          <div className="mt-2 text-[18px] font-semibold text-[var(--text-primary)]">
            {gpu?.available ? gpu.name : "未检测到 NVIDIA GPU"}
          </div>
          <div className="tabular mt-1 text-[13px] text-[var(--ok)]">
            {gpu?.available && gpu.vram_free_mib && gpu.vram_total_mib
              ? `空闲 ${(gpu.vram_free_mib / 1024).toFixed(1)} GB / 总计 ${(gpu.vram_total_mib / 1024).toFixed(0)} GB · 驱动 ${gpu.driver_version}`
              : "显存仲裁待机"}
          </div>
        </div>

        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <div className="flex items-center gap-2 text-[13px] text-[var(--text-muted)]">
            <ShieldCheck className="h-4 w-4 text-[var(--ok)]" />
            持久化数据库与密钥隔离
          </div>
          <div className="tabular mt-2 text-[18px] font-semibold text-[var(--text-primary)]">
            SQLite WAL · {health?.database.domain_table_count ?? 11} 张核心表
          </div>
          <div className="mt-1 text-[13px] text-[var(--text-secondary)]">
            密钥仅落本地 storage/{providersOverview?.config_file || "provider_config.json"}（Git 强忽略）
          </div>
        </div>

        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
          <div className="flex items-center gap-2 text-[13px] text-[var(--text-muted)]">
            <Plug className="h-4 w-4 text-[var(--accent)]" />
            本地媒体处理与硬编
          </div>
          <div className="mt-2 text-[18px] font-semibold text-[var(--text-primary)]">
            {health?.toolchain.ffmpeg_available ? "FFmpeg + FFprobe 就绪" : "未探测到 FFmpeg"}
          </div>
          <div className="mt-1 text-[13px] text-[var(--text-secondary)]">
            Python {health?.toolchain.python || "3.12"} · 支持 NVENC 4K 硬编
          </div>
        </div>
      </div>

      {/* 实测联调沙盒条：直接验证 @billable_call 自动落账与 Animatic-First 拦截 */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">
              @billable_call 自动计费与硬门禁实测沙盒
            </h2>
            <p className="mt-0.5 text-[12.5px] text-[var(--text-muted)]">
              选择测试项目后，可一键触发 LLM / TTS / 关键帧自动计费入账，或点击 Video 验证未锁 Animatic 时的 409 硬阻断。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={probeProjectId}
              onChange={(e) => setProbeProjectId(e.target.value)}
              className="px-3 py-1.5 text-[13px]"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}（{p.animatic_locked ? "已锁预演" : "未锁预演"}）
                </option>
              ))}
            </select>
            {(["llm", "tts", "image", "video"] as ProviderSlot[]).map((slot) => (
              <button
                key={slot}
                type="button"
                disabled={probeBusy !== null}
                onClick={() => void handleSandboxProbe(slot)}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-[12.5px] font-medium transition-colors ${
                  slot === "video"
                    ? "border-[rgba(248,113,113,0.4)] bg-[var(--danger-surface)] text-[#fecaca] hover:bg-[rgba(248,113,113,0.2)]"
                    : "border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-primary)] hover:border-[var(--accent-border)]"
                }`}
              >
                <Play className="h-3.5 w-3.5" />
                {probeBusy === slot ? "运行中..." : slot === "video" ? "红队测 Video 门禁" : `计费测 ${slot.toUpperCase()}`}
              </button>
            ))}
          </div>
        </div>

        {probeResult && (
          <div
            className={`mt-4 flex items-start gap-2.5 rounded-xl border px-4 py-3 text-[13px] ${
              probeResult.ok
                ? "border-[rgba(52,211,153,0.4)] bg-[var(--ok-surface)] text-[#a7f3d0]"
                : "border-[rgba(248,113,113,0.45)] bg-[var(--danger-surface)] text-[#fecaca]"
            }`}
          >
            {probeResult.ok ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[var(--ok)]" />
            ) : (
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[var(--danger)]" />
            )}
            <div className="min-w-0">
              <div className="font-semibold">{probeResult.title}</div>
              <div className="mt-0.5 break-all text-[12.5px] opacity-90">{probeResult.detail}</div>
            </div>
          </div>
        )}
      </section>

      {/* 六大可热切换 ProviderAdapter 槽位矩阵 */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-[18px] font-semibold text-[var(--text-primary)]">六大可热插拔模型适配器路由表</h2>
          <span className="text-[12.5px] text-[var(--text-muted)]">
            默认启用离线确定性引擎（零 Key 即可全链路联调），随时可热切真实云端 API 或本地 4080
          </span>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {slots.map((s) => {
            const isEditing = editingSlot === s.slot;
            const ping = pingMap[s.slot];
            return (
              <div
                key={s.slot}
                className="flex flex-col justify-between rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <span className="font-mono text-[13px] font-semibold uppercase tracking-wider text-[var(--accent-bright)]">
                        {s.slot}
                      </span>
                      <div className="mt-0.5 text-[14.5px] font-semibold text-[var(--text-primary)]">
                        {s.slot_label}
                      </div>
                    </div>
                    <span
                      className={`shrink-0 rounded-full px-2.5 py-0.5 text-[11.5px] font-medium ${
                        s.is_mock
                          ? "border border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]"
                          : "bg-[var(--ok-surface)] text-[var(--ok)]"
                      }`}
                    >
                      {s.is_mock ? "离线确定性" : "云端 / 本地直连"}
                    </span>
                  </div>

                  {!isEditing ? (
                    <div className="mt-3.5 space-y-2 text-[13px]">
                      <div className="flex items-center justify-between">
                        <span className="text-[var(--text-muted)]">当前驱动</span>
                        <span className="font-mono text-[var(--text-primary)]">{s.provider}</span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-[var(--text-muted)]">当前模型</span>
                        <span className="font-mono text-[var(--accent-bright)]">{s.model_name}</span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-[var(--text-muted)]">API 密钥</span>
                        <span className="inline-flex items-center gap-1 font-mono text-[12px] text-[var(--text-secondary)]">
                          <KeyRound className="h-3 w-3 text-[var(--text-muted)]" />
                          {s.has_api_key ? s.api_key_masked : "未配置（离线免密）"}
                        </span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-[var(--text-muted)]">渠道策略</span>
                        <span className="rounded bg-[var(--accent-surface)] px-2 py-0.5 text-[11.5px] font-medium text-[var(--accent-bright)]">
                          {s.routing_strategy_label || "本地 4080 零成本优先"}
                        </span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-[var(--text-muted)]">计费单价</span>
                        <span className="tabular text-[12.5px] text-[var(--text-secondary)]">
                          {s.pricing.is_local_free
                            ? "¥0.00（本地 4080）"
                            : s.pricing.unit_name === "tokens"
                              ? `¥${s.pricing.input_cny_per_1k}/¥${s.pricing.output_cny_per_1k} 每千tok`
                              : `¥${s.pricing.unit_cny || s.pricing.input_cny_per_1k} / ${s.pricing.unit_name}`}
                        </span>
                      </div>
                      <p className="pt-1 text-[12px] leading-relaxed text-[var(--text-muted)]">{s.notes}</p>
                    </div>
                  ) : (
                    <div className="mt-3.5 space-y-2.5">
                      <div>
                        <label className="text-[11.5px] text-[var(--text-muted)]">快速选择供应商预设</label>
                        <select
                          value={formProvider}
                          onChange={(e) => applyPreset(s, e.target.value)}
                          className="mt-1 w-full px-2.5 py-1.5 text-[13px]"
                        >
                          {s.presets.map((p) => (
                            <option key={p.provider} value={p.provider}>
                              {p.label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="text-[11.5px] text-[var(--text-muted)]">渠道路由策略</label>
                        <select
                          value={formStrategy}
                          onChange={(e) => setFormStrategy(e.target.value as RoutingStrategy)}
                          className="mt-1 w-full px-2.5 py-1.5 text-[13px]"
                        >
                          {(s.available_strategies || []).map((st) => (
                            <option key={st.id} value={st.id}>
                              {st.label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="text-[11.5px] text-[var(--text-muted)]">模型名称</label>
                        <input
                          value={formModel}
                          onChange={(e) => setFormModel(e.target.value)}
                          className="mt-1 w-full px-2.5 py-1.5 text-[13px]"
                        />
                      </div>
                      {formProvider !== "mock_offline" && (
                        <>
                          <div>
                            <label className="text-[11.5px] text-[var(--text-muted)]">Base URL</label>
                            <input
                              value={formBaseUrl}
                              onChange={(e) => setFormBaseUrl(e.target.value)}
                              placeholder="https://api.deepseek.com/v1"
                              className="mt-1 w-full px-2.5 py-1.5 text-[13px]"
                            />
                          </div>
                          <div>
                            <label className="text-[11.5px] text-[var(--text-muted)]">
                              API Key（留空保留原密钥，已加密脱敏展示）
                            </label>
                            <input
                              type="password"
                              value={formApiKey}
                              onChange={(e) => setFormApiKey(e.target.value)}
                              placeholder={s.api_key_masked || "sk-..."}
                              className="mt-1 w-full px-2.5 py-1.5 text-[13px]"
                            />
                          </div>
                        </>
                      )}
                    </div>
                  )}

                  {ping && (
                    <div
                      className={`mt-3 rounded-lg border px-2.5 py-1.5 text-[12px] ${
                        ping.ok
                          ? "border-[rgba(52,211,153,0.35)] bg-[var(--ok-surface)] text-[#a7f3d0]"
                          : "border-[rgba(248,113,113,0.4)] bg-[var(--danger-surface)] text-[#fecaca]"
                      }`}
                    >
                      {ping.ok ? "连通正常" : "连通失败"}（{ping.latency_ms}ms）：{ping.message}
                    </div>
                  )}
                </div>

                <div className="mt-4 flex items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-3">
                  {!isEditing ? (
                    <>
                      <button
                        type="button"
                        disabled={busySlot === s.slot}
                        onClick={() => void handlePing(s.slot)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-elevated)] px-3 py-1.5 text-[12.5px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                      >
                        <Wifi className="h-3.5 w-3.5 text-[var(--accent)]" />
                        {busySlot === s.slot ? "体检中..." : "连通性体检"}
                      </button>
                      <button
                        type="button"
                        onClick={() => startEdit(s)}
                        className="inline-flex items-center gap-1 rounded-lg bg-[var(--accent-surface)] px-3 py-1.5 text-[12.5px] font-medium text-[var(--accent-bright)] hover:bg-[rgba(242,201,76,0.2)]"
                      >
                        配置 / 热切换
                      </button>
                    </>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => setEditingSlot(null)}
                        className="rounded-lg border border-[var(--border-strong)] px-3 py-1.5 text-[12.5px] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        disabled={busySlot === s.slot}
                        onClick={() => void handleSaveSlot(s.slot)}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-3.5 py-1.5 text-[12.5px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent-bright)]"
                      >
                        <Save className="h-3.5 w-3.5" />
                        保存并热生效
                      </button>
                    </>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
