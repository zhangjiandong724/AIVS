"use client";

import { useState } from "react";
import {
  Check,
  Plus,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { ApiClientError, api } from "@/lib/api";
import type { SkillRecipeItem, SkillScope } from "@/lib/types";

interface SkillHubViewProps {
  skills: SkillRecipeItem[];
  mountedSkillIds: string[];
  onToggleMountSkill: (skillId: string) => void;
  onRefreshSkills: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

const SCOPE_TABS: Array<{ id: "all" | SkillScope; label: string }> = [
  { id: "all", label: "全部配方" },
  { id: "video", label: "视频导演" },
  { id: "director", label: "3D 白模锁镜" },
  { id: "image", label: "商品与圣经生图" },
  { id: "script", label: "剧本与拆镜" },
  { id: "audio", label: "配音与混音" },
  { id: "compliance", label: "广告法合规" },
];

export function SkillHubView({
  skills,
  mountedSkillIds,
  onToggleMountSkill,
  onRefreshSkills,
  onNotify,
}: SkillHubViewProps) {
  const [scope, setScope] = useState<"all" | SkillScope>("all");
  const [keyword, setKeyword] = useState("");
  const [selectedId, setSelectedId] = useState<string>(skills[0]?.id || "");
  const [createOpen, setCreateOpen] = useState(false);

  // 新建自定义 Skill 表单
  const [name, setName] = useState("");
  const [summary, setSummary] = useState("");
  const [newScope, setNewScope] = useState<SkillScope>("video");
  const [category, setCategory] = useState("商业广告");
  const [recommendedModel, setRecommendedModel] = useState("seedance-2.5");
  const [tagsText, setTagsText] = useState("产品广告, 暗调棚拍");
  const [bodyMarkdown, setBodyMarkdown] = useState("## 核心导演指令\n- 主体材质与布光约束：\n- 镜头运镜节拍：\n- 合规红线：");
  const [saving, setSaving] = useState(false);

  const filtered = skills.filter((sk) => {
    if (scope !== "all" && sk.scope !== scope) return false;
    if (keyword.trim()) {
      const q = keyword.trim().toLowerCase();
      const hay = `${sk.name} ${sk.summary} ${sk.category} ${sk.tags.join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const activeSkill =
    filtered.find((s) => s.id === selectedId) || filtered[0] || skills[0] || null;

  const handleCreate = async () => {
    if (name.trim().length < 2 || summary.trim().length < 4 || bodyMarkdown.trim().length < 8) {
      onNotify("请填写完整的 Skill 名称、简介与 Markdown 配方正文", "error");
      return;
    }
    setSaving(true);
    try {
      const created = await api.createSkill({
        name: name.trim(),
        summary: summary.trim(),
        scope: newScope,
        category: category.trim() || "商业广告",
        recommended_model: recommendedModel.trim() || "deepseek-chat",
        body_markdown: bodyMarkdown.trim(),
        tags: tagsText
          .split(/[,，\s]+/)
          .map((t) => t.trim())
          .filter(Boolean),
      });
      await onRefreshSkills();
      setSelectedId(created.id);
      setCreateOpen(false);
      setName("");
      setSummary("");
      onNotify(`已新建自定义 Skill：${created.name}`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "创建 Skill 失败", "error");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (skill: SkillRecipeItem) => {
    try {
      await api.deleteSkill(skill.id);
      await onRefreshSkills();
      onNotify(`已删除自定义 Skill：${skill.name}`, "ok");
    } catch (err) {
      if (err instanceof ApiClientError) {
        onNotify(`[${err.code}] ${err.message}`, "error");
      } else {
        onNotify("删除失败", "error");
      }
    }
  };

  return (
    <div className="mx-auto max-w-[1320px] space-y-6 px-5 py-8 lg:px-10">
      {/* 顶头 */}
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
        <div>
          <div className="inline-flex items-center gap-1.5 text-[11.5px] font-medium uppercase tracking-[0.18em] text-[var(--accent)]">
            <Sparkles className="h-3.5 w-3.5" />
            COMMERCIAL FILM SKILLS ECOSYSTEM
          </div>
          <h1 className="mt-1 text-[26px] font-bold tracking-[-0.02em] text-[var(--text-primary)]">
            商业影视 Skill 配方库
          </h1>
          <p className="mt-1 text-[13.5px] text-[var(--text-secondary)]">
            将顶级导演运镜方言、广告法零容忍红线与商品棚拍布光沉淀为可热插拔 Skill，一键挂载至单模态工坊与三栏制片台。
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <span className="rounded-full border border-[var(--accent-border)] bg-[var(--accent-surface)] px-3 py-1.5 text-[12.5px] font-medium text-[var(--accent-bright)]">
            当前已挂载 {mountedSkillIds.length} 项
          </span>
          <button
            type="button"
            onClick={() => setCreateOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-full bg-[var(--accent)] px-4 py-2 text-[13px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent-bright)]"
          >
            <Plus className="h-4 w-4" />
            新建自定义 Skill
          </button>
        </div>
      </div>

      {/* 筛选与检索条 */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5">
          {SCOPE_TABS.map((st) => (
            <button
              key={st.id}
              type="button"
              onClick={() => setScope(st.id)}
              className={`rounded-full px-3.5 py-1.5 text-[12.5px] font-medium transition-colors ${
                scope === st.id
                  ? "bg-[var(--accent)] text-[var(--accent-ink)]"
                  : "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              }`}
            >
              {st.label}
            </button>
          ))}
        </div>

        <div className="relative w-full sm:w-[260px]">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--text-muted)]" />
          <input
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="搜索导演配方、标签或模型..."
            className="w-full rounded-full py-1.5 pl-9 pr-3 text-[13px]"
          />
        </div>
      </div>

      {/* 双栏布局：左列表卡片 + 右配方正文与一键挂载 */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:col-span-7">
          {filtered.map((sk) => {
            const mounted = mountedSkillIds.includes(sk.id);
            const selected = activeSkill?.id === sk.id;
            return (
              <div
                key={sk.id}
                onClick={() => setSelectedId(sk.id)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") setSelectedId(sk.id);
                }}
                className={`flex cursor-pointer flex-col justify-between rounded-2xl border p-4 transition-all ${
                  selected
                    ? "border-[var(--accent-border)] bg-[#171612]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)]"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="rounded-md bg-white/[0.06] px-2 py-0.5 text-[11px] text-[var(--text-secondary)]">
                      {sk.category}
                    </span>
                    {sk.builtin ? (
                      <span className="inline-flex items-center gap-1 text-[11px] text-[var(--accent-bright)]">
                        <ShieldCheck className="h-3.5 w-3.5" />
                        官方内置
                      </span>
                    ) : (
                      <span className="text-[11px] text-[var(--ok)]">我的自定义</span>
                    )}
                  </div>
                  <h3 className="mt-2.5 text-[15.5px] font-semibold text-[var(--text-primary)]">
                    {sk.name}
                  </h3>
                  <p className="mt-1 line-clamp-2 text-[12.5px] leading-relaxed text-[var(--text-muted)]">
                    {sk.summary}
                  </p>
                </div>

                <div className="mt-4 flex items-center justify-between gap-2 border-t border-white/[0.06] pt-3">
                  <span className="truncate font-mono text-[11px] text-[var(--text-muted)]">
                    {sk.recommended_model}
                  </span>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      onToggleMountSkill(sk.id);
                    }}
                    className={`inline-flex shrink-0 items-center gap-1 rounded-full px-3 py-1 text-[11.5px] font-semibold transition-colors ${
                      mounted
                        ? "bg-[var(--accent)] text-[var(--accent-ink)]"
                        : "border border-[var(--border-strong)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    {mounted && <Check className="h-3 w-3 stroke-[2.8]" />}
                    {mounted ? "已挂载" : "挂载"}
                  </button>
                </div>
              </div>
            );
          })}
        </div>

        {/* 右侧配方详览面板 */}
        <div className="lg:col-span-5">
          {activeSkill ? (
            <div className="sticky top-[74px] space-y-4 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="text-[11.5px] font-medium text-[var(--accent)]">
                    {activeSkill.category} · 推荐 {activeSkill.recommended_model}
                  </div>
                  <h2 className="mt-1 text-[19px] font-bold text-[var(--text-primary)]">
                    {activeSkill.name}
                  </h2>
                </div>
                {!activeSkill.builtin && (
                  <button
                    type="button"
                    onClick={() => void handleDelete(activeSkill)}
                    title="删除自定义 Skill"
                    className="rounded-lg border border-[rgba(248,113,113,0.35)] p-2 text-[var(--danger)] hover:bg-[var(--danger-surface)]"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                )}
              </div>

              <p className="text-[13.5px] leading-relaxed text-[var(--text-secondary)]">
                {activeSkill.summary}
              </p>

              <div className="flex flex-wrap gap-1.5">
                {activeSkill.tags.map((t) => (
                  <span
                    key={t}
                    className="rounded-full border border-white/10 bg-black/35 px-2.5 py-0.5 text-[11.5px] text-[var(--text-secondary)]"
                  >
                    #{t}
                  </span>
                ))}
              </div>

              <div className="rounded-xl border border-white/10 bg-[#0b0c0f] p-4">
                <div className="mb-2 text-[11px] font-mono uppercase tracking-wider text-[var(--text-muted)]">
                  SKILL.MD 配方正文（挂载后注入提示词与审稿上下文）
                </div>
                <pre className="whitespace-pre-wrap font-sans text-[13px] leading-relaxed text-[var(--text-primary)]">
                  {activeSkill.body_markdown}
                </pre>
              </div>

              <button
                type="button"
                onClick={() => onToggleMountSkill(activeSkill.id)}
                className={`w-full rounded-xl py-2.5 text-[13.5px] font-semibold transition-colors ${
                  mountedSkillIds.includes(activeSkill.id)
                    ? "border border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                    : "bg-[var(--accent)] text-[var(--accent-ink)] hover:bg-[var(--accent-bright)]"
                }`}
              >
                {mountedSkillIds.includes(activeSkill.id)
                  ? "取消挂载此 Skill"
                  : "一键挂载到当前工作台与单模态工坊"}
              </button>
            </div>
          ) : (
            <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-[var(--text-muted)]">
              暂无匹配的 Skill 配方
            </div>
          )}
        </div>
      </div>

      {/* 新建自定义 Skill 弹窗 */}
      {createOpen && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="w-full max-w-[620px] space-y-4 rounded-2xl border border-[var(--border-strong)] bg-[#121318] p-6 shadow-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-[18px] font-bold text-[var(--text-primary)]">
                新建自定义商业导演 Skill
              </h2>
              <button
                type="button"
                onClick={() => setCreateOpen(false)}
                className="rounded-lg p-1 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="space-y-1 text-[12.5px] text-[var(--text-secondary)]">
                <span>配方名称 *</span>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="如：美妆玻璃瓶折射布光配方"
                  className="w-full px-3 py-2"
                />
              </label>
              <label className="space-y-1 text-[12.5px] text-[var(--text-secondary)]">
                <span>作用域 *</span>
                <select
                  value={newScope}
                  onChange={(e) => setNewScope(e.target.value as SkillScope)}
                  className="w-full px-3 py-2"
                >
                  <option value="video">视频导演</option>
                  <option value="director">3D 白模锁镜</option>
                  <option value="image">商品生图</option>
                  <option value="script">剧本拆镜</option>
                  <option value="audio">配音混音</option>
                  <option value="compliance">合规门禁</option>
                </select>
              </label>
              <label className="space-y-1 text-[12.5px] text-[var(--text-secondary)]">
                <span>业务分类</span>
                <input
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  className="w-full px-3 py-2"
                />
              </label>
              <label className="space-y-1 text-[12.5px] text-[var(--text-secondary)]">
                <span>推荐模型</span>
                <input
                  value={recommendedModel}
                  onChange={(e) => setRecommendedModel(e.target.value)}
                  className="w-full px-3 py-2"
                />
              </label>
            </div>

            <label className="block space-y-1 text-[12.5px] text-[var(--text-secondary)]">
              <span>一句话说明 *</span>
              <input
                value={summary}
                onChange={(e) => setSummary(e.target.value)}
                placeholder="说明何时启用该配方以及解决什么画质/合规问题"
                className="w-full px-3 py-2"
              />
            </label>

            <label className="block space-y-1 text-[12.5px] text-[var(--text-secondary)]">
              <span>标签（逗号分隔）</span>
              <input
                value={tagsText}
                onChange={(e) => setTagsText(e.target.value)}
                className="w-full px-3 py-2"
              />
            </label>

            <label className="block space-y-1 text-[12.5px] text-[var(--text-secondary)]">
              <span>Markdown 配方正文 *</span>
              <textarea
                rows={6}
                value={bodyMarkdown}
                onChange={(e) => setBodyMarkdown(e.target.value)}
                className="w-full px-3 py-2 font-mono text-[12.5px]"
              />
            </label>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setCreateOpen(false)}
                className="rounded-xl border border-[var(--border-strong)] px-4 py-2 text-[13px] text-[var(--text-secondary)]"
              >
                取消
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={() => void handleCreate()}
                className="rounded-xl bg-[var(--accent)] px-5 py-2 text-[13px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent-bright)]"
              >
                {saving ? "保存中..." : "保存到本地 Skill 库"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
