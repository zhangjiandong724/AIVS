"use client";

import { useState } from "react";
import { X } from "lucide-react";
import { api } from "@/lib/api";
import {
  ASPECT_OPTIONS,
  BIBLE_TYPE_LABELS,
  BLUEPRINT_META,
  INTAKE_SOURCES,
  PLATFORM_LABELS,
  PROJECT_GOALS,
} from "@/lib/labels";
import type {
  AdapterType,
  AspectRatio,
  BibleAssetType,
  BlueprintType,
  MediaFileItem,
  ProjectItem,
  ProjectStage,
  TargetPlatform,
} from "@/lib/types";

function ModalFrame({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-[2px]">
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="max-h-[90vh] w-full max-w-[600px] overflow-y-auto rounded-xl border border-[var(--border-strong)] bg-[var(--bg-surface)] shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-6 py-4">
          <h2 className="text-[18px] font-semibold text-[var(--text-primary)]">{title}</h2>
          <button
            type="button"
            aria-label="关闭弹窗"
            onClick={onClose}
            className="rounded-lg p-1.5 text-[var(--text-muted)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="p-6">{children}</div>
      </div>
    </div>
  );
}

export function NewProjectModal({
  initialBlueprint,
  onClose,
  onCreated,
  onNotify,
}: {
  initialBlueprint: BlueprintType;
  onClose: () => void;
  onCreated: (p: ProjectItem) => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}) {
  const [title, setTitle] = useState("");
  const [blueprint, setBlueprint] = useState<BlueprintType>(initialBlueprint);
  const [source, setSource] = useState(INTAKE_SOURCES[0]);
  const [platform, setPlatform] = useState<TargetPlatform>("douyin");
  const [aspect, setAspect] = useState<AspectRatio>("9:16");
  const [durationSec, setDurationSec] = useState(60);
  const [goal, setGoal] = useState(PROJECT_GOALS[1]);
  const [budgetCap, setBudgetCap] = useState(500);
  const [brief, setBrief] = useState("");
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const created = await api.createProject({
        title,
        blueprint_type: blueprint,
        intake_source: source,
        target_platform: platform,
        aspect_ratio: aspect,
        target_duration_ms: durationSec * 1000,
        goal,
        brief_text: brief,
        budget_cap_cny: budgetCap,
        max_free_revisions: 2,
      });
      await onCreated(created);
      onNotify(`已立项「${created.title}」`, "ok");
      onClose();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "创建项目失败", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ModalFrame title="新建商业制片项目" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">项目名称</label>
          <input
            required
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="例如：极光旗舰咖啡机 · 60 秒商业主推大片"
            className="w-full px-3 py-2"
          />
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">专用生产蓝图</label>
            <select
              value={blueprint}
              onChange={(e) => setBlueprint(e.target.value as BlueprintType)}
              className="w-full px-3 py-2"
            >
              {(Object.keys(BLUEPRINT_META) as BlueprintType[]).map((bp) => (
                <option key={bp} value={bp}>
                  {BLUEPRINT_META[bp].name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">创作入口</label>
            <select value={source} onChange={(e) => setSource(e.target.value)} className="w-full px-3 py-2">
              {INTAKE_SOURCES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-3">
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">主投平台</label>
            <select
              value={platform}
              onChange={(e) => setPlatform(e.target.value as TargetPlatform)}
              className="w-full px-3 py-2"
            >
              {(Object.keys(PLATFORM_LABELS) as TargetPlatform[]).map((p) => (
                <option key={p} value={p}>
                  {PLATFORM_LABELS[p]}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">画幅比例</label>
            <select
              value={aspect}
              onChange={(e) => setAspect(e.target.value as AspectRatio)}
              className="w-full px-3 py-2"
            >
              {ASPECT_OPTIONS.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">目标时长（秒）</label>
            <input
              type="number"
              min={10}
              max={300}
              value={durationSec}
              onChange={(e) => setDurationSec(Number(e.target.value))}
              className="tabular w-full px-3 py-2"
            />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">核心商业目标</label>
            <select value={goal} onChange={(e) => setGoal(e.target.value)} className="w-full px-3 py-2">
              {PROJECT_GOALS.map((g) => (
                <option key={g} value={g}>
                  {g}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
              初始算力预算红线（元）
            </label>
            <input
              type="number"
              min={0}
              step="10"
              value={budgetCap}
              onChange={(e) => setBudgetCap(Number(e.target.value))}
              className="tabular w-full px-3 py-2"
            />
          </div>
        </div>

        <div>
          <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">商业需求与视觉红线</label>
          <textarea
            required
            rows={4}
            value={brief}
            onChange={(e) => setBrief(e.target.value)}
            placeholder="描述产品核心卖点、禁止出现的竞品元素、画面调性与交付要求..."
            className="w-full px-3 py-2"
          />
        </div>

        <div className="flex justify-end gap-2.5 border-t border-[var(--border-subtle)] pt-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-[var(--border-strong)] px-4 py-2 text-[14px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={busy}
            className="rounded-lg bg-[var(--accent)] px-4 py-2 text-[14px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent-bright)]"
          >
            {busy ? "正在创建..." : "确认立项"}
          </button>
        </div>
      </form>
    </ModalFrame>
  );
}

export function NewBibleModal({
  projectId,
  media,
  onClose,
  onSaved,
  onNotify,
}: {
  projectId: string;
  media: MediaFileItem[];
  onClose: () => void;
  onSaved: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}) {
  const [assetType, setAssetType] = useState<BibleAssetType>("product");
  const [name, setName] = useState("");
  const [prompt, setPrompt] = useState("");
  const [ocrText, setOcrText] = useState("");
  const [selectedMedia, setSelectedMedia] = useState<string[]>([]);
  const [locked, setLocked] = useState(true);
  const [busy, setBusy] = useState(false);

  const toggleMedia = (id: string) => {
    setSelectedMedia((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const ocrList = ocrText
        .split(/[,，\n]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      await api.createProjectBible(projectId, {
        asset_type: assetType,
        name,
        canonical_prompt: prompt,
        anchor_media_ids: selectedMedia,
        ocr_required_texts: ocrList,
        locked,
      });
      await onSaved();
      onNotify(`圣经资产「${name}」已入库`, "ok");
      onClose();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "保存圣经失败", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ModalFrame title="新增视觉 / 品牌圣经资产" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">圣经资产类型</label>
            <select
              value={assetType}
              onChange={(e) => setAssetType(e.target.value as BibleAssetType)}
              className="w-full px-3 py-2"
            >
              {(Object.keys(BIBLE_TYPE_LABELS) as BibleAssetType[]).map((t) => (
                <option key={t} value={t}>
                  {BIBLE_TYPE_LABELS[t]}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">资产名称</label>
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="例如：AURORA X1 拉丝钢机身主体"
              className="w-full px-3 py-2"
            />
          </div>
        </div>

        <div>
          <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
            权威视觉描述（全局一致性锚点）
          </label>
          <textarea
            required
            rows={3}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="精确描述材质、比例、品牌配色、禁止变形部位..."
            className="w-full px-3 py-2"
          />
        </div>

        <div>
          <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
            OCR 必保品牌文字（用逗号分隔，用于 Phase 4 防包装乱码检测）
          </label>
          <input
            value={ocrText}
            onChange={(e) => setOcrText(e.target.value)}
            placeholder="例如：AURORA, X1 PRO, 50ml"
            className="w-full px-3 py-2"
          />
        </div>

        {media.length > 0 && (
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
              勾选绑定锚定参考素材（多角度白底图 / 实拍图）
            </label>
            <div className="max-h-36 space-y-1.5 overflow-y-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-2.5">
              {media.map((m) => (
                <label
                  key={m.id}
                  className="flex cursor-pointer items-center justify-between gap-2 rounded px-2 py-1 text-[13px] hover:bg-[var(--bg-hover)]"
                >
                  <span className="flex items-center gap-2 truncate">
                    <input
                      type="checkbox"
                      checked={selectedMedia.includes(m.id)}
                      onChange={() => toggleMedia(m.id)}
                      className="h-4 w-4 accent-[var(--accent)]"
                    />
                    <span className="truncate text-[var(--text-primary)]">{m.original_name}</span>
                  </span>
                  <span
                    className={
                      m.license_status === "unverified" ? "text-[var(--warn)]" : "text-[var(--ok)]"
                    }
                  >
                    {m.license_status === "unverified" ? "未核验" : "已授权"}
                  </span>
                </label>
              ))}
            </div>
          </div>
        )}

        <label className="inline-flex cursor-pointer items-center gap-2 text-[13px] text-[var(--text-secondary)]">
          <input
            type="checkbox"
            checked={locked}
            onChange={(e) => setLocked(e.target.checked)}
            className="h-4 w-4 accent-[var(--accent)]"
          />
          创建后立即锁定该圣经资产（满足 Asset-First 门禁要求）
        </label>

        <div className="flex justify-end gap-2.5 border-t border-[var(--border-subtle)] pt-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-[var(--border-strong)] px-4 py-2 text-[14px] text-[var(--text-secondary)]"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={busy}
            className="rounded-lg bg-[var(--accent)] px-4 py-2 text-[14px] font-semibold text-[var(--accent-ink)]"
          >
            {busy ? "保存中..." : "保存圣经资产"}
          </button>
        </div>
      </form>
    </ModalFrame>
  );
}

export function NewOrderModal({
  projects,
  onClose,
  onSaved,
  onNotify,
}: {
  projects: ProjectItem[];
  onClose: () => void;
  onSaved: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}) {
  const [projectId, setProjectId] = useState(projects[0]?.id || "");
  const [clientName, setClientName] = useState("");
  const [quote, setQuote] = useState(6000);
  const [deposit, setDeposit] = useState(2000);
  const [syncCap, setSyncCap] = useState(true);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.createOrder({
        project_id: projectId,
        client_name: clientName,
        quote_cny: quote,
        deposit_cny: deposit,
        sync_project_budget_cap: syncCap,
      });
      await onSaved();
      onNotify("商业订单已建档并同步 25% 预算红线", "ok");
      onClose();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "建单失败", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ModalFrame title="新建商业接单合同" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">客户 / 企业名称</label>
          <input
            required
            value={clientName}
            onChange={(e) => setClientName(e.target.value)}
            placeholder="例如：极光电器科技有限公司"
            className="w-full px-3 py-2"
          />
        </div>
        <div>
          <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">关联制片项目</label>
          <select
            required
            value={projectId}
            onChange={(e) => setProjectId(e.target.value)}
            className="w-full px-3 py-2"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title}
              </option>
            ))}
          </select>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">合同报价（元）</label>
            <input
              type="number"
              min={0}
              step="100"
              value={quote}
              onChange={(e) => setQuote(Number(e.target.value))}
              className="tabular w-full px-3 py-2"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">首期定金（元）</label>
            <input
              type="number"
              min={0}
              step="100"
              value={deposit}
              onChange={(e) => setDeposit(Number(e.target.value))}
              className="tabular w-full px-3 py-2"
            />
          </div>
        </div>
        <label className="inline-flex cursor-pointer items-center gap-2 text-[13px] text-[var(--text-secondary)]">
          <input
            type="checkbox"
            checked={syncCap}
            onChange={(e) => setSyncCap(e.target.checked)}
            className="h-4 w-4 accent-[var(--accent)]"
          />
          自动按合同报价的 25%（¥{(quote * 0.25).toFixed(2)}）同步项目算力预算红线
        </label>
        <div className="flex justify-end gap-2.5 border-t border-[var(--border-subtle)] pt-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-[var(--border-strong)] px-4 py-2 text-[14px] text-[var(--text-secondary)]"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={busy || !projectId}
            className="rounded-lg bg-[var(--accent)] px-4 py-2 text-[14px] font-semibold text-[var(--accent-ink)]"
          >
            {busy ? "保存中..." : "保存订单"}
          </button>
        </div>
      </form>
    </ModalFrame>
  );
}

export function AddCostModal({
  projectId,
  stage,
  onClose,
  onSaved,
  onNotify,
}: {
  projectId: string;
  stage: ProjectStage;
  onClose: () => void;
  onSaved: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}) {
  const [adapterType, setAdapterType] = useState<AdapterType>("video");
  const [provider, setProvider] = useState("kling");
  const [modelName, setModelName] = useState("kling-v2-draft-720p");
  const [amount, setAmount] = useState(18.5);
  const [isRetry, setIsRetry] = useState(false);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.addCost(projectId, {
        stage,
        adapter_type: adapterType,
        provider,
        model_name: modelName,
        usage_units: 5,
        unit_name: "seconds",
        amount_cny: amount,
        is_retry: isRetry,
        enforce_budget_cap: true,
      });
      await onSaved();
      onNotify(`已登记算力账单 ¥${amount.toFixed(2)}`, "ok");
      onClose();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "记账被拦截", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ModalFrame title="登记算力费用 / 实测预算熔断" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">适配层类型</label>
            <select
              value={adapterType}
              onChange={(e) => setAdapterType(e.target.value as AdapterType)}
              className="w-full px-3 py-2"
            >
              {(["llm", "vision", "image", "video", "tts", "sfx", "bgm", "manual"] as AdapterType[]).map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">金额（元）</label>
            <input
              type="number"
              min={0}
              step="0.01"
              value={amount}
              onChange={(e) => setAmount(Number(e.target.value))}
              className="tabular w-full px-3 py-2"
            />
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">供应商</label>
            <input value={provider} onChange={(e) => setProvider(e.target.value)} className="w-full px-3 py-2" />
          </div>
          <div>
            <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">模型名称</label>
            <input value={modelName} onChange={(e) => setModelName(e.target.value)} className="w-full px-3 py-2" />
          </div>
        </div>
        <label className="inline-flex cursor-pointer items-center gap-2 text-[13px] text-[var(--text-secondary)]">
          <input
            type="checkbox"
            checked={isRetry}
            onChange={(e) => setIsRetry(e.target.checked)}
            className="h-4 w-4 accent-[var(--accent)]"
          />
          标记为返工重试抽卡消耗
        </label>
        <div className="flex justify-end gap-2.5 border-t border-[var(--border-subtle)] pt-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-[var(--border-strong)] px-4 py-2 text-[14px] text-[var(--text-secondary)]"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={busy}
            className="rounded-lg bg-[var(--accent)] px-4 py-2 text-[14px] font-semibold text-[var(--accent-ink)]"
          >
            {busy ? "提交校验中..." : "入账并触发预算检查"}
          </button>
        </div>
      </form>
    </ModalFrame>
  );
}

export function RaiseBudgetModal({
  project,
  onClose,
  onSaved,
  onNotify,
}: {
  project: ProjectItem;
  onClose: () => void;
  onSaved: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}) {
  const [newCap, setNewCap] = useState(Math.max(project.budget_cap_cny + 200, 300));
  const [reason, setReason] = useState("");
  const [signedBy, setSignedBy] = useState("制片总监");
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (reason.trim().length < 4) {
      onNotify("请填写不少于 4 个字的提额业务理由", "error");
      return;
    }
    if (signedBy.trim().length < 2) {
      onNotify("请填写项目负责人签字确认", "error");
      return;
    }
    setBusy(true);
    try {
      const res = await api.signBudgetOverride(project.id, {
        new_budget_cap_cny: newCap,
        reason: reason.trim(),
        signed_by: signedBy.trim(),
      });
      await onSaved();
      onNotify(
        `负责人 [${res.override.signed_by}] 已签字放行：红线调至 ¥${newCap.toFixed(2)}（凭证 ${res.override.signature_sha256.slice(0, 10)}）`,
        "ok"
      );
      onClose();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "签字提额失败", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ModalFrame title="负责人填理由签字提额放行（预算熔断器解锁）" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <p className="text-[13px] leading-relaxed text-[var(--text-secondary)]">
          项目「{project.title}」当前算力红线为{" "}
          <span className="tabular font-semibold text-[var(--accent-bright)]">¥{project.budget_cap_cny.toFixed(2)}</span>
          。所有提额操作均会生成不可篡改 SHA-256 签字审计凭证并写入账本。
        </p>

        <div>
          <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
            新算力预算红线（元）
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="number"
              min={0}
              step="50"
              value={newCap}
              onChange={(e) => setNewCap(Number(e.target.value))}
              className="tabular flex-1 px-3 py-2"
            />
            {[100, 300, 500].map((inc) => (
              <button
                key={inc}
                type="button"
                onClick={() => setNewCap(Number((project.budget_cap_cny + inc).toFixed(2)))}
                className="rounded-lg border border-[var(--border-strong)] bg-[#0b0c10] px-2.5 py-2 text-[12px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-white"
              >
                +¥{inc}
              </button>
            ))}
          </div>
        </div>

        <div>
          <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
            提额理由（必填，至少 4 字）
          </label>
          <textarea
            required
            minLength={4}
            rows={3}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="例如：客户确认追加 3 组 15Bar 高速微距英雄镜头，批准释放合同 25% 算力预算..."
            className="w-full px-3 py-2 text-[13px]"
          />
        </div>

        <div>
          <label className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
            项目负责人签字确认（必填）
          </label>
          <input
            required
            minLength={2}
            value={signedBy}
            onChange={(e) => setSignedBy(e.target.value)}
            placeholder="输入负责人姓名或头衔，例如：制片总监"
            className="w-full px-3 py-2 text-[13px]"
          />
        </div>

        <div className="flex justify-end gap-2.5 border-t border-[var(--border-subtle)] pt-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-[var(--border-strong)] px-4 py-2 text-[13px] text-[var(--text-secondary)]"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={busy}
            className="btn-mercury rounded-xl px-5 py-2 text-[13px] font-semibold disabled:opacity-50"
          >
            {busy ? "签字落账中..." : "签字确认并解除熔断"}
          </button>
        </div>
      </form>
    </ModalFrame>
  );
}
