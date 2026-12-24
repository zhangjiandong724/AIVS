"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cpu,
  Edit3,
  Eye,
  EyeOff,
  KeyRound,
  Layers,
  Plus,
  Radio,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import { api } from "@/lib/api";
import type {
  ApiKeyVaultOverview,
  ApiVendorSpec,
  ProviderPingResponse,
  ProviderSlot,
  RoutingStrategy,
  VaultProfileItem,
} from "@/lib/types";

const SLOT_SHORT_LABELS: Record<ProviderSlot, string> = {
  llm: "LLM 编剧",
  vision: "视觉分析",
  image: "生图引擎",
  video: "视频生成",
  tts: "口播配音",
  music_sfx: "拟音 BGM",
};

const ALL_SLOTS: ProviderSlot[] = ["llm", "vision", "image", "video", "tts", "music_sfx"];

const STRATEGY_OPTIONS: Array<{ id: RoutingStrategy; label: string }> = [
  { id: "stable", label: "稳定优先" },
  { id: "quality", label: "质量优先" },
  { id: "speed", label: "速度优先" },
  { id: "price", label: "价格优先" },
  { id: "local_first", label: "本地 4080 优先" },
];

interface ApiKeyVaultDrawerProps {
  open: boolean;
  initialOverview: ApiKeyVaultOverview | null;
  onClose: () => void;
  onVaultUpdated: (overview: ApiKeyVaultOverview) => void;
  onRefreshAll: () => Promise<void>;
  onOpenModelsHub?: () => void;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

export function ApiKeyVaultDrawer({
  open,
  initialOverview,
  onClose,
  onVaultUpdated,
  onRefreshAll,
  onOpenModelsHub,
  onNotify,
}: ApiKeyVaultDrawerProps) {
  const [overview, setOverview] = useState<ApiKeyVaultOverview | null>(initialOverview);
  const [tab, setTab] = useState<"profiles" | "add">("profiles");
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [pingResults, setPingResults] = useState<Record<string, ProviderPingResponse>>({});
  const [pingingSlot, setPingingSlot] = useState<ProviderSlot | null>(null);

  // 单个档案按槽位细粒度分配展开态
  const [slotPickerProfileId, setSlotPickerProfileId] = useState<string | null>(null);
  const [slotSelectionMap, setSlotSelectionMap] = useState<Record<string, ProviderSlot[]>>({});

  // 新增 / 编辑表单状态
  const [editingProfileId, setEditingProfileId] = useState<string | null>(null);
  const [selectedVendorId, setSelectedVendorId] = useState<string>("aggregator_gateway");
  const [label, setLabel] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [routingStrategy, setRoutingStrategy] = useState<RoutingStrategy>("stable");
  const [supportedSlots, setSupportedSlots] = useState<ProviderSlot[]>([
    "llm",
    "vision",
    "image",
    "video",
    "tts",
    "music_sfx",
  ]);
  const [defaultModels, setDefaultModels] = useState<Record<string, string>>({});
  const [notes, setNotes] = useState("");
  const [showModelOverrides, setShowModelOverrides] = useState(false);
  const [saving, setSaving] = useState(false);

  const onVaultUpdatedRef = useRef(onVaultUpdated);
  const onNotifyRef = useRef(onNotify);
  useEffect(() => {
    onVaultUpdatedRef.current = onVaultUpdated;
    onNotifyRef.current = onNotify;
  }, [onVaultUpdated, onNotify]);

  useEffect(() => {
    if (initialOverview) setOverview(initialOverview);
  }, [initialOverview]);

  const loadVault = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getApiKeyVault();
      setOverview(data);
      onVaultUpdatedRef.current(data);
    } catch (err) {
      onNotifyRef.current(err instanceof Error ? err.message : "读取 API Key 档案库失败", "error");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) {
      void loadVault();
    }
  }, [open, loadVault]);

  const vendors = useMemo(() => overview?.vendors ?? [], [overview]);
  const profiles = useMemo(() => overview?.profiles ?? [], [overview]);
  const slots = useMemo(() => overview?.slots ?? [], [overview]);
  const currentVendor = useMemo(
    () => vendors.find((v) => v.vendor_id === selectedVendorId) || vendors[0] || null,
    [vendors, selectedVendorId]
  );

  const applyVendorTemplate = useCallback((vendor: ApiVendorSpec, preserveLabel = false) => {
    setSelectedVendorId(vendor.vendor_id);
    if (!preserveLabel) {
      setLabel(vendor.name.replace("（推荐）", ""));
    }
    setBaseUrl(vendor.default_base_url);
    setSupportedSlots([...vendor.supported_slots]);
    setDefaultModels({ ...vendor.default_models });
    setRoutingStrategy("stable");
  }, []);

  const openAddForm = (vendor?: ApiVendorSpec) => {
    setEditingProfileId(null);
    setApiKey("");
    setShowKey(false);
    setNotes("");
    setShowModelOverrides(false);
    const v = vendor || vendors[0];
    if (v) {
      applyVendorTemplate(v);
    }
    setTab("add");
  };

  const openEditForm = (prof: VaultProfileItem) => {
    setEditingProfileId(prof.id);
    setSelectedVendorId(prof.vendor_id);
    setLabel(prof.label);
    setBaseUrl(prof.base_url);
    setApiKey("");
    setShowKey(false);
    setRoutingStrategy(prof.routing_strategy || "stable");
    setSupportedSlots([...prof.supported_slots]);
    setDefaultModels({ ...prof.default_models });
    setNotes(prof.notes || "");
    setShowModelOverrides(true);
    setTab("add");
  };

  const toggleFormSlot = (slot: ProviderSlot) => {
    setSupportedSlots((prev) =>
      prev.includes(slot) ? (prev.length > 1 ? prev.filter((s) => s !== slot) : prev) : [...prev, slot]
    );
  };

  const handleSaveProfile = async (activateImmediately: boolean) => {
    if (!label.trim()) {
      onNotify("请填写该 API Key 的识别名称", "error");
      return;
    }
    if (!editingProfileId && !apiKey.trim()) {
      onNotify("请填入 API Key（仅存于本机 storage，已受 .gitignore 隔离）", "error");
      return;
    }
    setSaving(true);
    try {
      const saved = await api.saveApiKeyProfile({
        profile_id: editingProfileId,
        label: label.trim(),
        vendor_id: selectedVendorId,
        base_url: baseUrl.trim(),
        api_key: apiKey.trim() || undefined,
        supported_slots: supportedSlots,
        default_models: defaultModels,
        routing_strategy: routingStrategy,
        notes: notes.trim(),
      });
      let latestOverview = saved.overview;
      if (activateImmediately) {
        const act = await api.activateApiKeyProfile(saved.profile.id, {
          slots: supportedSlots,
          model_overrides: defaultModels,
          routing_strategy: routingStrategy,
        });
        latestOverview = act.overview;
        onNotify(
          `已保存「${saved.profile.label}」并一键启用 ${act.activated_slots.length} 个云端槽位`,
          "ok"
        );
      } else {
        onNotify(
          editingProfileId
            ? `已更新 API Key 档案「${saved.profile.label}」`
            : `已保存「${saved.profile.label}」至 API 密钥列表，可随时切换启用`,
          "ok"
        );
      }
      setOverview(latestOverview);
      onVaultUpdated(latestOverview);
      await onRefreshAll();
      setEditingProfileId(null);
      setApiKey("");
      setTab("profiles");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "保存 API Key 失败", "error");
    } finally {
      setSaving(false);
    }
  };

  const handleActivateProfile = async (prof: VaultProfileItem, customSlots?: ProviderSlot[]) => {
    setBusyId(prof.id);
    try {
      const targetSlots = customSlots && customSlots.length > 0 ? customSlots : prof.supported_slots;
      const res = await api.activateApiKeyProfile(prof.id, {
        slots: targetSlots,
        model_overrides: prof.default_models,
        routing_strategy: prof.routing_strategy,
      });
      setOverview(res.overview);
      onVaultUpdated(res.overview);
      await onRefreshAll();
      setSlotPickerProfileId(null);
      onNotify(
        `已切换「${prof.label}」接管：${res.activated_slots.map((s) => SLOT_SHORT_LABELS[s]).join(" / ")}`,
        "ok"
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "启用档案失败", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleDeleteProfile = async (prof: VaultProfileItem) => {
    setBusyId(prof.id);
    try {
      const res = await api.deleteApiKeyProfile(prof.id);
      setOverview(res.overview);
      onVaultUpdated(res.overview);
      onNotify(`已移除 API Key 档案「${prof.label}」`, "info");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "删除档案失败", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleResetLocal = async (targetSlots?: ProviderSlot[]) => {
    setBusyId("__reset_local__");
    try {
      const next = await api.resetApiKeyVaultToLocal(targetSlots);
      setOverview(next);
      onVaultUpdated(next);
      await onRefreshAll();
      onNotify(
        targetSlots
          ? `已将 ${targetSlots.map((s) => SLOT_SHORT_LABELS[s]).join(" / ")} 切回本地零成本引擎`
          : "已切回全本地零成本模式（已保存的 API Key 档案完整保留）",
        "ok"
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "切回本地模式失败", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handlePingSlot = async (slot: ProviderSlot) => {
    setPingingSlot(slot);
    try {
      const res = await api.pingProviderSlot(slot);
      setPingResults((prev) => ({ ...prev, [slot]: res }));
      onNotify(
        `${SLOT_SHORT_LABELS[slot]} ${res.ok ? "连通正常" : "连通失败"} · ${res.latency_ms}ms · ${res.message}`,
        res.ok ? "ok" : "error"
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Ping 检测异常", "error");
    } finally {
      setPingingSlot(null);
    }
  };

  if (!open) return null;

  const liveCloudCount = overview?.live_cloud_slot_count ?? 0;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-[3px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="API 密钥管理与厂商切换中心"
        className="flex h-full w-full max-w-[600px] flex-col border-l border-[var(--border-strong)] bg-[#0c0d11] shadow-[0_0_60px_rgba(0,0,0,0.85)]"
      >
        {/* 抽屉顶栏 */}
        <div className="flex items-start justify-between gap-3 border-b border-[var(--border-subtle)] bg-[#0f1015] px-5 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <div className="grid h-7 w-7 place-items-center rounded-lg border border-[var(--accent-border)] bg-[var(--accent-surface)]">
                <KeyRound className="h-3.5 w-3.5 text-[var(--accent)]" />
              </div>
              <h2 className="text-[16.5px] font-semibold tracking-tight text-[var(--text-primary)]">
                API 密钥与多厂商路由仓
              </h2>
              <span
                className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                  liveCloudCount > 0
                    ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                    : "border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--text-muted)]"
                }`}
              >
                {liveCloudCount > 0 ? `云端已接管 ${liveCloudCount}/6` : "全本地零成本"}
              </span>
            </div>
            <p className="mt-1 text-[12.5px] text-[var(--text-muted)]">
              任意保存多家厂商 API Key，随时一键全栈切换或按槽位自由混搭；密钥仅存本机隔离仓，绝不上云或入库 Git。
            </p>
          </div>
          <button
            type="button"
            aria-label="关闭 API 密钥抽屉"
            onClick={onClose}
            className="rounded-lg p-1.5 text-[var(--text-muted)] transition-colors hover:bg-white/[0.06] hover:text-[var(--text-primary)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 6 大模态槽位当前实时状态速览 */}
        <div className="border-b border-[var(--border-subtle)] bg-[#0a0b0e] px-5 py-3.5">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-[12px] font-medium text-[var(--text-secondary)]">
              <Layers className="h-3.5 w-3.5 text-[var(--accent)]" />
              当前 6 大制片引擎实时生效态
            </span>
            <div className="flex items-center gap-2">
              {liveCloudCount > 0 && (
                <button
                  type="button"
                  disabled={busyId === "__reset_local__"}
                  onClick={() => void handleResetLocal()}
                  className="inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-[11.5px] text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)] disabled:opacity-50"
                >
                  <RotateCcw className="h-3 w-3" />
                  一键切回全本地零成本
                </button>
              )}
              {onOpenModelsHub && (
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onOpenModelsHub();
                  }}
                  className="text-[11.5px] text-[var(--accent)] hover:underline"
                >
                  高级路由页 →
                </button>
              )}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            {ALL_SLOTS.map((slotKey) => {
              const info = slots.find((s) => s.slot === slotKey);
              const isCloudLive = info ? !info.is_mock && info.provider !== "edge_tts" : false;
              const ping = pingResults[slotKey];
              return (
                <div
                  key={slotKey}
                  className={`rounded-lg border px-2.5 py-2 transition-colors ${
                    isCloudLive
                      ? "border-emerald-500/35 bg-emerald-500/[0.06]"
                      : "border-[var(--border-subtle)] bg-[#121318]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-[var(--text-primary)]">
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          isCloudLive ? "bg-emerald-400" : "bg-[var(--text-muted)]/60"
                        }`}
                      />
                      {SLOT_SHORT_LABELS[slotKey]}
                    </span>
                    <button
                      type="button"
                      disabled={pingingSlot === slotKey}
                      onClick={() => void handlePingSlot(slotKey)}
                      title={`检测 ${SLOT_SHORT_LABELS[slotKey]} 连通性`}
                      className="rounded px-1 py-0.5 text-[10px] text-[var(--text-muted)] transition-colors hover:bg-white/[0.08] hover:text-[var(--text-primary)]"
                    >
                      {pingingSlot === slotKey ? "..." : "Ping"}
                    </button>
                  </div>
                  <div className="mt-1 truncate text-[11px] font-mono text-[var(--text-secondary)]">
                    {info ? info.model_name : "读取中..."}
                  </div>
                  <div className="mt-0.5 flex items-center justify-between gap-1 text-[10px] text-[var(--text-muted)]">
                    <span className="truncate">{info ? info.provider : "—"}</span>
                    {ping && (
                      <span className={ping.ok ? "text-emerald-400" : "text-rose-400"}>
                        {ping.ok ? `${ping.latency_ms}ms` : "失败"}
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* 抽屉主 Tab 导航 */}
        <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-5 py-2.5">
          <div className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[#121318] p-0.5">
            <button
              type="button"
              onClick={() => setTab("profiles")}
              className={`rounded-md px-3 py-1.5 text-[12.5px] font-medium transition-colors ${
                tab === "profiles"
                  ? "pill-mercury font-semibold"
                  : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              }`}
            >
              我的 API Key 列表（{profiles.length}）
            </button>
            <button
              type="button"
              onClick={() => {
                if (tab !== "add") openAddForm();
              }}
              className={`inline-flex items-center gap-1 rounded-md px-3 py-1.5 text-[12.5px] font-medium transition-colors ${
                tab === "add"
                  ? "pill-mercury font-semibold"
                  : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              }`}
            >
              <Plus className="h-3.5 w-3.5" />
              {editingProfileId ? "编辑密钥档案" : "新增 / 选择厂商"}
            </button>
          </div>

          <span className="hidden items-center gap-1 text-[11px] text-[var(--text-muted)] sm:inline-flex">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
            仅存本机脱敏
          </span>
        </div>

        {/* 主体滚动区 */}
        <div className="flex-1 overflow-y-auto px-5 py-4">
          {loading && !overview ? (
            <div className="py-16 text-center text-[13px] text-[var(--text-muted)]">
              正在读取本机 API 密钥仓与厂商目录...
            </div>
          ) : tab === "profiles" ? (
            <div className="space-y-4">
              {profiles.length === 0 ? (
                <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[#111217] p-6 text-center">
                  <div className="mx-auto grid h-11 w-11 place-items-center rounded-xl border border-[var(--accent-border)] bg-[var(--accent-surface)]">
                    <KeyRound className="h-5 w-5 text-[var(--accent)]" />
                  </div>
                  <h3 className="mt-3 text-[15px] font-semibold text-[var(--text-primary)]">
                    尚未添加云端 API Key（当前全本地免费运行中）
                  </h3>
                  <p className="mt-1.5 text-[12.5px] leading-relaxed text-[var(--text-muted)]">
                    你可以预先把聚合网关（1 Key 通全栈）、火山方舟即梦 Seedance、可灵 Kling、Google Gemini / Veo 3 或 DeepSeek 的密钥存入列表，后续随时一键任意切换，无需改代码或重启。
                  </p>
                  <button
                    type="button"
                    onClick={() => openAddForm()}
                    className="btn-mercury mt-4 inline-flex items-center gap-1.5 rounded-full px-4 py-2 text-[13px] font-semibold"
                  >
                    <Plus className="h-4 w-4" />
                    添加第一个 API Key
                  </button>
                </div>
              ) : (
                <div className="space-y-3">
                  {profiles.map((prof) => {
                    const isActive = prof.active_slots.length > 0;
                    const isBusy = busyId === prof.id;
                    const pickerOpen = slotPickerProfileId === prof.id;
                    const pickedSlots = slotSelectionMap[prof.id] || prof.supported_slots;

                    return (
                      <div
                        key={prof.id}
                        className={`rounded-xl border p-4 transition-all ${
                          isActive
                            ? "border-emerald-500/45 bg-emerald-500/[0.05] shadow-[0_0_24px_rgba(16,185,129,0.08)]"
                            : "border-[var(--border-subtle)] bg-[#121318] hover:border-[var(--border-strong)]"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-[14.5px] font-semibold text-[var(--text-primary)]">
                                {prof.label}
                              </span>
                              <span className="rounded border border-[var(--border-strong)] bg-[#0b0c0e] px-1.5 py-0.5 text-[10.5px] text-[var(--text-muted)]">
                                {prof.vendor_name}
                              </span>
                              {isActive && (
                                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/20 px-2 py-0.5 text-[10.5px] font-semibold text-emerald-300">
                                  <CheckCircle2 className="h-3 w-3" />
                                  生效中 ({prof.active_slots.length})
                                </span>
                              )}
                            </div>
                            <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] font-mono text-[var(--text-muted)]">
                              <span>Key: {prof.api_key_masked || "未填写"}</span>
                              {prof.base_url && (
                                <span className="max-w-[260px] truncate" title={prof.base_url}>
                                  URL: {prof.base_url}
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="flex shrink-0 items-center gap-1">
                            <button
                              type="button"
                              title="编辑此档案"
                              onClick={() => openEditForm(prof)}
                              className="rounded-md p-1.5 text-[var(--text-muted)] transition-colors hover:bg-white/[0.07] hover:text-[var(--text-primary)]"
                            >
                              <Edit3 className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              disabled={isBusy}
                              title="删除此档案"
                              onClick={() => void handleDeleteProfile(prof)}
                              className="rounded-md p-1.5 text-[var(--text-muted)] transition-colors hover:bg-rose-500/15 hover:text-rose-300"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>

                        {/* 支持槽位与当前生效徽章 */}
                        <div className="mt-3 flex flex-wrap gap-1.5">
                          {prof.supported_slots.map((s) => {
                            const slotLive = prof.active_slots.includes(s);
                            return (
                              <span
                                key={s}
                                className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] ${
                                  slotLive
                                    ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                                    : "border-[var(--border-subtle)] bg-[#0c0d11] text-[var(--text-secondary)]"
                                }`}
                              >
                                {slotLive && <Check className="h-2.5 w-2.5" />}
                                {SLOT_SHORT_LABELS[s]}
                                {prof.default_models[s] && (
                                  <span className="text-[10px] opacity-70">
                                    · {prof.default_models[s]}
                                  </span>
                                )}
                              </span>
                            );
                          })}
                        </div>

                        {prof.notes && (
                          <p className="mt-2 text-[11.5px] text-[var(--text-muted)]">{prof.notes}</p>
                        )}

                        {/* 操作按钮行 */}
                        <div className="mt-3.5 flex flex-wrap items-center gap-2 border-t border-[var(--border-subtle)] pt-3">
                          <button
                            type="button"
                            disabled={isBusy || !prof.has_api_key}
                            onClick={() => void handleActivateProfile(prof)}
                            className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12px] font-semibold disabled:opacity-50"
                          >
                            <Zap className="h-3.5 w-3.5" />
                            {isBusy
                              ? "切换中..."
                              : prof.supported_slots.length > 1
                                ? `一键接入全部 ${prof.supported_slots.length} 个槽位`
                                : "立即切换启用"}
                          </button>

                          {prof.supported_slots.length > 1 && (
                            <button
                              type="button"
                              onClick={() => {
                                if (pickerOpen) {
                                  setSlotPickerProfileId(null);
                                } else {
                                  setSlotSelectionMap((prev) => ({
                                    ...prev,
                                    [prof.id]: prev[prof.id] || [...prof.supported_slots],
                                  }));
                                  setSlotPickerProfileId(prof.id);
                                }
                              }}
                              className="inline-flex items-center gap-1 rounded-full border border-[var(--border-strong)] bg-[#0b0c0e] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
                            >
                              按槽位混搭选择
                              {pickerOpen ? (
                                <ChevronUp className="h-3.5 w-3.5" />
                              ) : (
                                <ChevronDown className="h-3.5 w-3.5" />
                              )}
                            </button>
                          )}
                        </div>

                        {/* 细粒度槽位混搭面板 */}
                        {pickerOpen && (
                          <div className="mt-3 rounded-lg border border-[var(--border-strong)] bg-[#0b0c0f] p-3">
                            <div className="text-[11.5px] text-[var(--text-muted)]">
                              勾选要用「{prof.label}」接管的模态槽位（其余槽位保持原配置不变）：
                            </div>
                            <div className="mt-2 flex flex-wrap gap-1.5">
                              {prof.supported_slots.map((s) => {
                                const checked = pickedSlots.includes(s);
                                return (
                                  <button
                                    key={s}
                                    type="button"
                                    onClick={() => {
                                      setSlotSelectionMap((prev) => {
                                        const cur = prev[prof.id] || [...prof.supported_slots];
                                        const next = cur.includes(s)
                                          ? cur.filter((x) => x !== s)
                                          : [...cur, s];
                                        return { ...prev, [prof.id]: next };
                                      });
                                    }}
                                    className={`inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[11.5px] transition-colors ${
                                      checked
                                        ? "border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                                        : "border-[var(--border-subtle)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                                    }`}
                                  >
                                    {checked && <Check className="h-3 w-3" />}
                                    {SLOT_SHORT_LABELS[s]}
                                  </button>
                                );
                              })}
                            </div>
                            <div className="mt-2.5 flex justify-end">
                              <button
                                type="button"
                                disabled={isBusy || pickedSlots.length === 0}
                                onClick={() => void handleActivateProfile(prof, pickedSlots)}
                                className="rounded-md border border-emerald-500/40 bg-emerald-500/15 px-3 py-1 text-[11.5px] font-semibold text-emerald-300 transition-colors hover:bg-emerald-500/25 disabled:opacity-40"
                              >
                                应用到已选 {pickedSlots.length} 个槽位
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              {/* 下方快速预置入口：9 大商业厂商一键添加 */}
              <div className="pt-2">
                <div className="mb-2.5 flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 text-[12.5px] font-semibold text-[var(--text-secondary)]">
                    <Sparkles className="h-3.5 w-3.5 text-[var(--accent)]" />
                    预置支持的 9 大商业 AI 厂商（点击直接配置 Key）
                  </span>
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {vendors.map((v) => (
                    <button
                      key={v.vendor_id}
                      type="button"
                      onClick={() => openAddForm(v)}
                      className="group rounded-xl border border-[var(--border-subtle)] bg-[#111217] p-3 text-left transition-all hover:border-[var(--accent-border)] hover:bg-[#151720]"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-[13px] font-semibold text-[var(--text-primary)] group-hover:text-[var(--accent-bright)]">
                          {v.name}
                        </span>
                        <span className="shrink-0 rounded border border-[var(--accent-border)]/50 bg-[var(--accent-surface)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--accent-bright)]">
                          {v.badge}
                        </span>
                      </div>
                      <p className="mt-1 line-clamp-2 text-[11.5px] leading-relaxed text-[var(--text-muted)]">
                        {v.description}
                      </p>
                      <div className="mt-2 flex flex-wrap gap-1">
                        {v.supported_slots.map((s) => (
                          <span
                            key={s}
                            className="rounded bg-white/[0.04] px-1.5 py-0.5 text-[10px] text-[var(--text-secondary)]"
                          >
                            {SLOT_SHORT_LABELS[s]}
                          </span>
                        ))}
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            /* 新增 / 编辑表单 */
            <div className="space-y-4">
              <div>
                <label className="mb-2 block text-[12px] font-semibold text-[var(--text-secondary)]">
                  1. 选择供应商模板（自动填充接口地址与旗舰模型）
                </label>
                <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3">
                  {vendors.map((v) => {
                    const active = v.vendor_id === selectedVendorId;
                    return (
                      <button
                        key={v.vendor_id}
                        type="button"
                        onClick={() => applyVendorTemplate(v, Boolean(editingProfileId))}
                        className={`rounded-lg border px-2.5 py-2 text-left transition-all ${
                          active
                            ? "border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                            : "border-[var(--border-subtle)] bg-[#121318] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
                        }`}
                      >
                        <div className="truncate text-[12px] font-semibold">
                          {v.name.split("·")[0].replace("（推荐）", "")}
                        </div>
                        <div className="mt-0.5 truncate text-[10px] opacity-75">{v.badge}</div>
                      </button>
                    );
                  })}
                </div>
                {currentVendor && (
                  <p className="mt-2 rounded-lg border border-[var(--border-subtle)] bg-[#101116] px-3 py-2 text-[11.5px] leading-relaxed text-[var(--text-muted)]">
                    <span className="font-medium text-[var(--accent-bright)]">{currentVendor.category}：</span>
                    {currentVendor.description}
                  </p>
                )}
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[12px] font-medium text-[var(--text-secondary)]">
                    档案显示名称 *
                  </label>
                  <input
                    type="text"
                    value={label}
                    onChange={(e) => setLabel(e.target.value)}
                    placeholder="如：我的聚合站主力 Key / 火山 Seedance"
                    className="w-full rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] px-3 py-2 text-[13px] text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[12px] font-medium text-[var(--text-secondary)]">
                    默认调度策略
                  </label>
                  <select
                    value={routingStrategy}
                    onChange={(e) => setRoutingStrategy(e.target.value as RoutingStrategy)}
                    className="w-full rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] px-3 py-2 text-[13px] text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
                  >
                    {STRATEGY_OPTIONS.map((opt) => (
                      <option key={opt.id} value={opt.id} className="bg-[#121317]">
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <label className="mb-1 flex items-center justify-between text-[12px] font-medium text-[var(--text-secondary)]">
                  <span>API Key {editingProfileId ? "（留空则保持原密钥不变）" : "*"}</span>
                  <span className="text-[11px] font-normal text-[var(--text-muted)]">
                    {currentVendor?.docs_hint || "Bearer Token / API Key"}
                  </span>
                </label>
                <div className="relative">
                  <input
                    type={showKey ? "text" : "password"}
                    value={apiKey}
                    onChange={(e) => setApiKey(e.target.value)}
                    placeholder={
                      editingProfileId
                        ? "留空保留当前已存密钥，或输入新密钥覆盖"
                        : "sk-xxxxxxxxxxxxxxxxxxxxxxxx"
                    }
                    autoComplete="off"
                    className="w-full rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] py-2 pl-3 pr-10 font-mono text-[13px] text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
                  />
                  <button
                    type="button"
                    aria-label={showKey ? "隐藏 API Key" : "显示 API Key"}
                    onClick={() => setShowKey((s) => !s)}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                  >
                    {showKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>

              <div>
                <label className="mb-1 block text-[12px] font-medium text-[var(--text-secondary)]">
                  接口 Base URL
                </label>
                <input
                  type="text"
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder="https://api.example.com/v1"
                  className="w-full rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] px-3 py-2 font-mono text-[12.5px] text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
                />
              </div>

              {/* 适用模态槽位勾选 */}
              <div>
                <label className="mb-1.5 block text-[12px] font-medium text-[var(--text-secondary)]">
                  此 Key 适用的引擎槽位（启用时将自动写入这些槽位）
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {ALL_SLOTS.map((slot) => {
                    const checked = supportedSlots.includes(slot);
                    return (
                      <button
                        key={slot}
                        type="button"
                        onClick={() => toggleFormSlot(slot)}
                        className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-[12px] transition-colors ${
                          checked
                            ? "border-[var(--accent-border)] bg-[var(--accent-surface)] font-medium text-[var(--accent-bright)]"
                            : "border-[var(--border-subtle)] bg-[#111217] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                        }`}
                      >
                        {checked && <Check className="h-3 w-3" />}
                        {SLOT_SHORT_LABELS[slot]}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* 可选：自定义各槽位模型 ID */}
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[#101116]">
                <button
                  type="button"
                  onClick={() => setShowModelOverrides((v) => !v)}
                  className="flex w-full items-center justify-between px-3.5 py-2.5 text-[12px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                >
                  <span className="inline-flex items-center gap-1.5">
                    <Cpu className="h-3.5 w-3.5 text-[var(--accent)]" />
                    高级：自定义各槽位模型名称（已预填旗舰推荐模型）
                  </span>
                  {showModelOverrides ? (
                    <ChevronUp className="h-4 w-4" />
                  ) : (
                    <ChevronDown className="h-4 w-4" />
                  )}
                </button>
                {showModelOverrides && (
                  <div className="grid grid-cols-1 gap-2.5 border-t border-[var(--border-subtle)] p-3.5 sm:grid-cols-2">
                    {supportedSlots.map((slot) => (
                      <div key={slot}>
                        <label className="mb-1 block text-[11px] text-[var(--text-muted)]">
                          {SLOT_SHORT_LABELS[slot]} Model ID
                        </label>
                        <input
                          type="text"
                          value={defaultModels[slot] || ""}
                          onChange={(e) =>
                            setDefaultModels((prev) => ({ ...prev, [slot]: e.target.value }))
                          }
                          placeholder={currentVendor?.default_models[slot] || "模型名称"}
                          className="w-full rounded-md border border-[var(--border-strong)] bg-[#0b0c0e] px-2.5 py-1.5 font-mono text-[12px] text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
                        />
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div>
                <label className="mb-1 block text-[12px] font-medium text-[var(--text-secondary)]">
                  备注（选填，例如余额/用途说明）
                </label>
                <input
                  type="text"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="例如：专门用于即梦 Seedance 商业广告视频抽卡"
                  className="w-full rounded-lg border border-[var(--border-strong)] bg-[#0b0c0e] px-3 py-2 text-[12.5px] text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
                />
              </div>

              <div className="flex flex-wrap items-center justify-end gap-2 border-t border-[var(--border-subtle)] pt-3.5">
                <button
                  type="button"
                  onClick={() => {
                    setEditingProfileId(null);
                    setTab("profiles");
                  }}
                  className="rounded-full border border-[var(--border-strong)] px-3.5 py-1.5 text-[12.5px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleSaveProfile(false)}
                  className="rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-4 py-1.5 text-[12.5px] font-medium text-[var(--accent-bright)] transition-colors hover:bg-[var(--accent-surface)]/80 disabled:opacity-50"
                >
                  {saving ? "保存中..." : "仅保存至列表"}
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleSaveProfile(true)}
                  className="btn-mercury inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-[12.5px] font-semibold disabled:opacity-50"
                >
                  <Radio className="h-3.5 w-3.5" />
                  {saving ? "处理中..." : "保存并立即启用"}
                </button>
              </div>
            </div>
          )}
        </div>

        {/* 底部安全说明条 */}
        <div className="flex items-center justify-between gap-2 border-t border-[var(--border-subtle)] bg-[#090a0d] px-5 py-2.5 text-[11px] text-[var(--text-muted)]">
          <span className="truncate">
            本地安全仓：{overview?.vault_file || "storage/api_key_vault.json（已受 .gitignore 隔离）"}
          </span>
          <span className="shrink-0 text-emerald-400/90">热切换 · 无需重启</span>
        </div>
      </div>
    </div>
  );
}
