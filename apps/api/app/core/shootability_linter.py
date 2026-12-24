from __future__ import annotations

import math
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.ad_law_radar import auto_sanitize_ad_law_text, scan_ad_law

LintSeverity = Literal["ERROR", "WARN"]

# SL-004: I2V 物理高败率动作黑名单（命中后阻断并可自动拆分为可拍电影蒙太奇）
_HIGH_FAILURE_ACTION_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(r"(?:[三四五六七八九十百千\d]+人|多人|群人).{0,8}(?:打麻将|打牌|打斗|群架|互殴|抢东西|同时操作)"),
        "多人同框复杂交互动作（极易触发肢体融合、多手畸变与道具穿模）",
        "改为电影蒙太奇组接：中景氛围定场 + 局部桌面/手部道具特写 + 单人情绪反应近景",
    ),
    (
        re.compile(r"一镜到底|长镜头不切|连续\d+秒不切"),
        "超长一镜到底物理连续运镜（AI 视频模型超 5 秒后主体漂移与形变率陡增）",
        "拆分为 2–4 秒多景别原子镜头，通过动作匹配剪辑模拟流畅连续感",
    ),
    (
        re.compile(r"穿针引线|手写小字|毛笔写字|写满文字|快速连续翻书|精细手指魔术|双手编织|液体倒出文字"),
        "高精微小指尖/文字流体动作（当前主流 I2V 模型手指关节与动态小字易崩坏）",
        "改为「中景人物姿态 + 成品静态微距特写 + 后期 Remotion 清晰矢量文字叠层」",
    ),
)

_PRODUCT_MENTION_RE = re.compile(r"产品|机身|包装|瓶身|咖啡机|主体|品牌|外观|Logo|商标|材质|礼盒|设备", re.IGNORECASE)
_CHARACTER_MENTION_RE = re.compile(r"主角|女主|男主|角色|人物|老板|店长|姐姐|先生|小姐|她|他|两人|对话")

_SHOT_SIZE_CYCLE = ["微距特写", "近景", "中景", "全景"]
_REQUIRED_MODEL_DIALECTS = ("flux", "kling", "seedance", "veo")


class LintIssue(BaseModel):
    rule_id: Literal[
        "SL-001",
        "SL-002",
        "SL-003",
        "SL-004",
        "SL-005",
        "SL-006",
        "SL-007",
        "SL-008",
        "SL-009",
        "SL-010",
    ]
    severity: LintSeverity
    shot_index: int | None = Field(default=None, description="1-based 镜头序号；全片级规则如 SL-010 为 None")
    shot_id: str | None = None
    title: str
    detail: str
    auto_fixable: bool = True
    suggested_fix: str


class RuleCatalogSummary(BaseModel):
    rule_id: str
    severity: LintSeverity
    title: str
    hit_count: int = 0
    passed: bool = True


class ShotSpecInput(BaseModel):
    """供可拍性编译器检查与自动修复的统一镜头结构（可来源于 DB Shot 或临时红队草案）。"""

    id: str | None = None
    order_index: int = Field(default=0, ge=0)
    beat_label: str = Field(default="镜头", min_length=1)
    start_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(..., ge=100, le=60000)
    shot_size: str = Field(default="中景", min_length=1)
    camera_motion: str = Field(default="微推镜头", min_length=1)
    visual_desc: str = Field(..., min_length=1)
    narration_text: str = ""
    bible_asset_ids: list[str] = Field(default_factory=list)
    model_prompts: dict[str, str] = Field(default_factory=dict)
    is_aroll_talking_head: bool = False
    is_fast_montage: bool = False


class ShootabilityLintReport(BaseModel):
    passed: bool
    error_count: int
    warning_count: int
    total_shots: int
    total_duration_ms: int
    target_duration_ms: int
    duration_delta_ms: int
    issues: list[LintIssue] = Field(default_factory=list)
    rule_matrix: list[RuleCatalogSummary] = Field(default_factory=list)


_RULE_CATALOG: tuple[tuple[str, LintSeverity, str], ...] = (
    ("SL-001", "ERROR", "单镜时长 ≤ 5000ms 硬红线"),
    ("SL-002", "ERROR", "单镜时长 ≥ 1200ms 下限红线"),
    ("SL-003", "WARN", "口播语速 2.5–4.8 字/秒区间"),
    ("SL-004", "ERROR", "I2V 高败率物理动作拦截"),
    ("SL-005", "ERROR", "product_ad 产品圣经强制锚定"),
    ("SL-006", "ERROR", "short_drama 角色圣经强制锚定"),
    ("SL-007", "WARN", "禁止连续 3 镜相同景别"),
    ("SL-008", "ERROR", "《广告法》红线违禁词零容忍"),
    ("SL-009", "WARN", "多模型方言 Prompt 完备性"),
    ("SL-010", "ERROR", "全片总时长与目标/音轨误差 ≤ 200ms"),
)


def _count_spoken_chars(text: str) -> int:
    """统计中文汉字及英文单词数，过滤标点空白，用于 SL-003 真实语速核算。"""
    cleaned = re.sub(r"[\s，。！？、；：“”‘’（）()【】\[\]—\-,.!?;:\"'~·]", "", text or "")
    return len(cleaned)


def compile_model_dialect_prompts(
    shot: ShotSpecInput,
    *,
    bible_assets_by_id: dict[str, dict[str, Any]],
    aspect_ratio: str = "9:16",
    style_hint: str = "高定暗黑商业棚拍，电影级软光雕刻材质，克制暖金高光",
) -> dict[str, str]:
    """
    Prompt Dialect Compiler（规则 SL-009）：
    自动将单镜头的导演视觉描述 + 锁定圣经资产描述 + OCR 必保文字，编译为 4 大主流引擎原生方言提示词。
    """
    bible_snippets: list[str] = []
    ocr_tokens: list[str] = []
    for aid in shot.bible_asset_ids:
        asset = bible_assets_by_id.get(aid)
        if not asset:
            continue
        bible_snippets.append(f"[{asset.get('name', aid)}] {asset.get('canonical_prompt', '')}".strip())
        for t in asset.get("ocr_required_texts") or []:
            if t and t not in ocr_tokens:
                ocr_tokens.append(str(t))

    anchor_clause = ("；锁定圣经锚定：" + " | ".join(bible_snippets)) if bible_snippets else ""
    ocr_clause = (f"；包装/画面文字必须 0 畸变清晰呈现：{', '.join(ocr_tokens)}") if ocr_tokens else ""
    dur_s = round(shot.duration_ms / 1000.0, 2)

    flux_prompt = (
        f"商业广告关键帧静图，画幅 {aspect_ratio}，景别：{shot.shot_size}。"
        f"主体与画面：{shot.visual_desc}{anchor_clause}{ocr_clause}。"
        f"摄影光影：{style_hint}，85mm 定焦浅景深，超高清 8K 商业质感，无多余畸变文字或多余手指。"
    )
    kling_prompt = (
        f"[Kling I2V · {dur_s}s] 基于锁定首帧，保持产品外形与商标几何严格稳定不形变（strict geometry lock, no morphing）。"
        f"运镜指令：{shot.camera_motion}，景别保持{shot.shot_size}。"
        f"动态细节：{shot.visual_desc}，物理光影自然流动，电影级 24fps 质感{ocr_clause}。"
    )
    seedance_prompt = (
        f"[Seedance 2.5 · {dur_s}s · {aspect_ratio}] 镜头节奏：{shot.beat_label}；"
        f"镜头运动：{shot.camera_motion}（平滑加减速，无瞬移跳帧）；"
        f"画面内容：{shot.visual_desc}{anchor_clause}；物理材质高光反射真实连贯。"
    )
    veo_prompt = (
        f"Cinematic commercial shot ({dur_s}s, {aspect_ratio}), {shot.shot_size}, camera motion: {shot.camera_motion}. "
        f"Scene: {shot.visual_desc}. {style_hint}. "
        f"Consistent subject identity and crisp product details{(' with exact legible branding: ' + ', '.join(ocr_tokens)) if ocr_tokens else ''}, "
        f"natural filmic motion blur, studio-grade color grading."
    )

    merged = dict(shot.model_prompts or {})
    merged.setdefault("flux", flux_prompt)
    merged.setdefault("kling", kling_prompt)
    merged.setdefault("seedance", seedance_prompt)
    merged.setdefault("veo", veo_prompt)
    # 若原字段为空串也自动补齐
    if not merged.get("flux", "").strip():
        merged["flux"] = flux_prompt
    if not merged.get("kling", "").strip():
        merged["kling"] = kling_prompt
    if not merged.get("seedance", "").strip():
        merged["seedance"] = seedance_prompt
    if not merged.get("veo", "").strip():
        merged["veo"] = veo_prompt
    return merged


def run_shootability_linter(
    shots: list[ShotSpecInput],
    *,
    blueprint_type: str,
    target_duration_ms: int,
    bible_assets_by_id: dict[str, dict[str, Any]],
    project_target_duration_ms: int | None = None,
) -> ShootabilityLintReport:
    """
    执行 AIVS 2.0 全部 10 条可拍性硬规则（SL-001 ~ SL-010）全量扫描。
    """
    issues: list[LintIssue] = []

    for idx, s in enumerate(shots, start=1):
        # SL-001: 单镜时长 > 5000ms
        if s.duration_ms > 5000 and not (blueprint_type == "talking_head" and s.is_aroll_talking_head):
            pieces = max(2, math.ceil(s.duration_ms / 4000.0))
            issues.append(
                LintIssue(
                    rule_id="SL-001",
                    severity="ERROR",
                    shot_index=idx,
                    shot_id=s.id,
                    title=f"镜头 #{idx} 时长 {s.duration_ms}ms 突破 5000ms AI 物理上限",
                    detail=f"当前单镜 {s.duration_ms / 1000:.2f}s，超过 5 秒极易导致主体形变与漂移。",
                    suggested_fix=f"自动拆分为 {pieces} 个 2.0s–4.5s 原子镜并交替切换景别。",
                )
            )

        # SL-002: 单镜时长 < 1200ms
        if s.duration_ms < 1200 and not s.is_fast_montage:
            issues.append(
                LintIssue(
                    rule_id="SL-002",
                    severity="ERROR",
                    shot_index=idx,
                    shot_id=s.id,
                    title=f"镜头 #{idx} 时长 {s.duration_ms}ms 过短（< 1200ms）",
                    detail="非极速卡点蒙太奇镜头短于 1.2 秒会导致观众来不及识别商业卖点。",
                    suggested_fix="将镜头扩容至 ≥ 1500ms 或与相邻短镜合并。",
                )
            )

        # SL-003: 台词字数 ÷ 秒数 > 4.8 或 < 2.5
        spoken = _count_spoken_chars(s.narration_text)
        if spoken > 0 and s.duration_ms > 0:
            rate = spoken / (s.duration_ms / 1000.0)
            if rate > 4.8:
                issues.append(
                    LintIssue(
                        rule_id="SL-003",
                        severity="WARN",
                        shot_index=idx,
                        shot_id=s.id,
                        title=f"镜头 #{idx} 口播语速过快（{rate:.1f} 字/秒 > 4.8）",
                        detail=f"该镜 {s.duration_ms / 1000:.1f}s 塞入 {spoken} 字，合成配音会像机关枪压迫观众。",
                        suggested_fix=f"精简台词至 ≤ {int(math.floor(4.5 * s.duration_ms / 1000.0))} 字或拆分镜头。",
                    )
                )
            elif rate < 2.5 and s.duration_ms >= 2200:
                issues.append(
                    LintIssue(
                        rule_id="SL-003",
                        severity="WARN",
                        shot_index=idx,
                        shot_id=s.id,
                        title=f"镜头 #{idx} 口播节奏偏慢（{rate:.1f} 字/秒 < 2.5）",
                        detail=f"该镜 {s.duration_ms / 1000:.1f}s 仅 {spoken} 字，留白过多可能拖慢完播率。",
                        suggested_fix="补充 1 句核心卖点短句或压缩镜头至 2.0–2.5s。",
                    )
                )

        # SL-004: I2V 高败率物理动作
        combined_visual = f"{s.beat_label} {s.visual_desc}"
        for pat, reason, fix_hint in _HIGH_FAILURE_ACTION_PATTERNS:
            m = pat.search(combined_visual)
            if m:
                issues.append(
                    LintIssue(
                        rule_id="SL-004",
                        severity="ERROR",
                        shot_index=idx,
                        shot_id=s.id,
                        title=f"镜头 #{idx} 含高败率 I2V 动作「{m.group(0)}」",
                        detail=reason,
                        suggested_fix=fix_hint,
                    )
                )
                break

        # SL-005: product_ad 蓝图出现产品主体未绑定 product 圣经
        bound_types = {
            str(bible_assets_by_id[aid].get("asset_type"))
            for aid in s.bible_asset_ids
            if aid in bible_assets_by_id
        }
        if blueprint_type == "product_ad" and _PRODUCT_MENTION_RE.search(combined_visual) and "product" not in bound_types:
            issues.append(
                LintIssue(
                    rule_id="SL-005",
                    severity="ERROR",
                    shot_index=idx,
                    shot_id=s.id,
                    title=f"镜头 #{idx} 涉及产品主体但未绑定 product 圣经锚定图",
                    detail="违反 Asset-First 定律，未锚定白底/多角度产品圣经将导致商品外包装与商标随机漂移。",
                    suggested_fix="关联本项目已锁定的 product 类型圣经资产 ID。",
                )
            )

        # SL-006: short_drama 蓝图出现角色未绑定 character 圣经
        if blueprint_type == "short_drama" and _CHARACTER_MENTION_RE.search(combined_visual) and "character" not in bound_types:
            issues.append(
                LintIssue(
                    rule_id="SL-006",
                    severity="ERROR",
                    shot_index=idx,
                    shot_id=s.id,
                    title=f"镜头 #{idx} 出现命名角色但未绑定 character 圣经资产",
                    detail="短剧未绑定角色锚图将引发跨镜头换脸事故。",
                    suggested_fix="关联本项目或剧集继承的 character 圣经资产 ID。",
                )
            )

        # SL-007: 连续 3 镜相同景别
        if idx >= 3:
            prev1 = shots[idx - 2].shot_size.strip()
            prev2 = shots[idx - 3].shot_size.strip()
            curr = s.shot_size.strip()
            if curr and curr == prev1 == prev2:
                issues.append(
                    LintIssue(
                        rule_id="SL-007",
                        severity="WARN",
                        shot_index=idx,
                        shot_id=s.id,
                        title=f"镜头 #{idx - 2}~#{idx} 连续 3 镜重复使用「{curr}」景别",
                        detail="画面景别缺乏交替变化易造成视觉疲劳。",
                        suggested_fix="将本镜景别切换为「微距特写」或「全景」拉出呼吸感。",
                    )
                )

        # SL-008: 《广告法》红线词扫描（旁白 + 画面文字描述）
        ad_hits = scan_ad_law(f"{s.narration_text}\n{s.visual_desc}")
        if ad_hits:
            matched_preview = "、".join(dict.fromkeys(h.matched_text for h in ad_hits[:4]))
            rep_preview = " / ".join(dict.fromkeys(f"{h.matched_text}→{h.suggested_replacement}" for h in ad_hits[:3]))
            has_err = any(h.severity == "ERROR" for h in ad_hits)
            issues.append(
                LintIssue(
                    rule_id="SL-008",
                    severity="ERROR" if has_err else "WARN",
                    shot_index=idx,
                    shot_id=s.id,
                    title=f"镜头 #{idx} 命中《广告法》红线词：{matched_preview}",
                    detail=ad_hits[0].reason,
                    suggested_fix=f"建议合规替换：{rep_preview}",
                )
            )

        # SL-009: 多模型方言 Prompt 完整性
        missing_dialects = [k for k in _REQUIRED_MODEL_DIALECTS if not str(s.model_prompts.get(k, "")).strip()]
        if missing_dialects:
            issues.append(
                LintIssue(
                    rule_id="SL-009",
                    severity="WARN",
                    shot_index=idx,
                    shot_id=s.id,
                    title=f"镜头 #{idx} 缺少多模型方言 Prompt：{', '.join(missing_dialects)}",
                    detail="直接用同一句中文喂给 Flux / Kling / Seedance / Veo 会大幅拉低成片可用率。",
                    suggested_fix="调用 Prompt Dialect Compiler 自动编译补齐 4 模型原生语法。",
                )
            )

    # SL-010: 全片总时长与目标时长/主音轨长度偏差 > 200ms + AIVS 2.1 立项目标时长双基准预警（超 ±15%）
    total_dur = sum(s.duration_ms for s in shots)
    delta_ms = total_dur - target_duration_ms
    if shots and abs(delta_ms) > 200:
        issues.append(
            LintIssue(
                rule_id="SL-010",
                severity="ERROR",
                shot_index=None,
                shot_id=None,
                title=f"全片总时长偏差 {delta_ms:+d}ms（超 ±200ms 硬红线）",
                detail=f"当前镜头总长 {total_dur}ms，目标/音轨时长 {target_duration_ms}ms，差值 {abs(delta_ms)}ms。",
                suggested_fix="触发自动时长对齐补偿，在安全时长区间内平衡尾镜与各镜呼吸帧。",
            )
        )
    if (
        shots
        and project_target_duration_ms
        and project_target_duration_ms >= 5000
        and abs(total_dur - project_target_duration_ms) / float(project_target_duration_ms) > 0.15
    ):
        proj_diff_s = (total_dur - project_target_duration_ms) / 1000.0
        rec_speed = round(max(0.8, min(1.35, total_dur / float(project_target_duration_ms))), 2)
        issues.append(
            LintIssue(
                rule_id="SL-010",
                severity="WARN",
                shot_index=None,
                shot_id=None,
                title=f"音轨总长 {total_dur / 1000:.1f}s 偏离立项目标 {project_target_duration_ms / 1000:.0f}s（{proj_diff_s:+.1f}s）",
                detail="Audio-Locked 已锁死音画同步，但整体时长明显偏离客户合同目标秒数（超 ±15%）。",
                suggested_fix=f"建议精简/扩充口播字数，或调整配音语速至 {rec_speed}x 后重新锁定音轨。",
            )
        )

    err_cnt = sum(1 for i in issues if i.severity == "ERROR")
    warn_cnt = sum(1 for i in issues if i.severity == "WARN")
    hit_by_rule: dict[str, int] = {}
    for item in issues:
        hit_by_rule[item.rule_id] = hit_by_rule.get(item.rule_id, 0) + 1

    matrix = [
        RuleCatalogSummary(
            rule_id=rid,
            severity=sev,
            title=title,
            hit_count=hit_by_rule.get(rid, 0),
            passed=hit_by_rule.get(rid, 0) == 0,
        )
        for rid, sev, title in _RULE_CATALOG
    ]

    return ShootabilityLintReport(
        passed=(err_cnt == 0),
        error_count=err_cnt,
        warning_count=warn_cnt,
        total_shots=len(shots),
        total_duration_ms=total_dur,
        target_duration_ms=target_duration_ms,
        duration_delta_ms=delta_ms,
        issues=issues,
        rule_matrix=matrix,
    )


def _split_sentence_chunks(text: str, parts: int) -> list[str]:
    clean = (text or "").strip()
    if not clean or parts <= 1:
        return [clean] + [""] * max(0, parts - 1)
    # 优先按标点分句
    segs = [seg.strip() for seg in re.split(r"(?<=[，。！？；,.!?;])", clean) if seg.strip()]
    if len(segs) >= parts:
        buckets: list[list[str]] = [[] for _ in range(parts)]
        for idx, seg in enumerate(segs):
            buckets[min(parts - 1, int(idx * parts / len(segs)))].append(seg)
        return ["".join(b) for b in buckets]
    step = max(1, math.ceil(len(clean) / parts))
    return [clean[i * step : (i + 1) * step] for i in range(parts)]


def auto_fix_shots(
    shots: list[ShotSpecInput],
    *,
    blueprint_type: str,
    target_duration_ms: int,
    bible_assets_by_id: dict[str, dict[str, Any]],
    aspect_ratio: str = "9:16",
) -> tuple[list[ShotSpecInput], list[str]]:
    """
    可拍性一键自动修复引擎：
    按工业顺序依次修复 SL-001(拆超长镜) -> SL-002(扩容过短镜) -> SL-004(高败率动作蒙太奇化)
    -> SL-005/006(自动补绑可用圣经) -> SL-007(打散连续重复景别) -> SL-008(广告法合规清洗)
    -> SL-010(全片总时长零误差对齐) -> SL-009(重编译 4 模型方言 Prompt)。
    """
    actions_log: list[str] = []
    if not shots:
        return [], actions_log

    # 查找默认可自动绑定的产品/角色圣经
    default_product_ids = [
        aid for aid, a in bible_assets_by_id.items() if a.get("asset_type") == "product"
    ]
    default_char_ids = [
        aid for aid, a in bible_assets_by_id.items() if a.get("asset_type") == "character"
    ]

    # 1. SL-001 拆超长镜（> 5000ms）+ SL-004 改写高败率物理动作
    expanded: list[ShotSpecInput] = []
    for raw in shots:
        s = raw.model_copy(deep=True)

        # 先检查高败率动作（SL-004）：循环替换所有命中的高败率物理描述，绝不在新描述中回带原词
        rewrote_sl004 = False
        while True:
            hit_any = False
            for pat, _, fix_hint in _HIGH_FAILURE_ACTION_PATTERNS:
                m = pat.search(f"{s.beat_label} {s.visual_desc}")
                if m:
                    bad_phrase = m.group(0)
                    s.beat_label = pat.sub("可拍蒙太奇镜头", s.beat_label)
                    s.visual_desc = (
                        f"商业棚拍可拍蒙太奇组接：中景光影氛围定场切入产品局部材质微距特写与主体质感反光，"
                        f"景别节奏利落可控（{fix_hint}）"
                    )
                    rewrote_sl004 = True
                    hit_any = True
                    actions_log.append(f"SL-004：将「{bad_phrase}」自动改写为高成功率电影蒙太奇描述")
                    break
            if not hit_any:
                break

        # 再检查 SL-001 超长镜拆分
        if s.duration_ms > 5000 and not (blueprint_type == "talking_head" and s.is_aroll_talking_head):
            parts = max(2, math.ceil(s.duration_ms / 3500.0))
            base_dur = s.duration_ms // parts
            rem = s.duration_ms - base_dur * parts
            narr_parts = _split_sentence_chunks(s.narration_text, parts)
            sub_scales = ["中景", "微距特写", "近景", "全景"]
            sub_motions = ["微推镜头", "固定特写", "水平横移", "缓慢拉远"]
            for p in range(parts):
                p_dur = base_dur + (rem if p == parts - 1 else 0)
                sub_desc = (
                    f"{s.visual_desc}（蒙太奇拆镜 {p + 1}/{parts}："
                    f"{'氛围建立' if p == 0 else ('核心局部特写' if p % 2 == 1 else '主体情绪承接')}）"
                )
                expanded.append(
                    ShotSpecInput(
                        beat_label=f"{s.beat_label}·{p + 1}",
                        start_ms=0,
                        duration_ms=max(1500, min(5000, p_dur)),
                        shot_size=sub_scales[p % len(sub_scales)],
                        camera_motion=sub_motions[p % len(sub_motions)],
                        visual_desc=sub_desc,
                        narration_text=narr_parts[p],
                        bible_asset_ids=list(s.bible_asset_ids),
                        model_prompts={},
                    )
                )
            actions_log.append(f"SL-001：将 {s.duration_ms}ms 超长镜自动拆分为 {parts} 个 2–4.5s 原子镜头")
        else:
            if rewrote_sl004:
                s.model_prompts = {}
            expanded.append(s)

    # 2. SL-002 修复过短镜（< 1200ms -> 提至 1800ms）
    for s in expanded:
        if s.duration_ms < 1200 and not s.is_fast_montage:
            old = s.duration_ms
            s.duration_ms = 1800
            actions_log.append(f"SL-002：将过短镜头（{old}ms）扩容至 1800ms 商业可读下限")

    # 3. SL-008 广告法合规清洗 + SL-005/006 自动圣经补绑
    for s in expanded:
        san_narr = auto_sanitize_ad_law_text(s.narration_text)
        if san_narr.replaced_count > 0:
            s.narration_text = san_narr.sanitized_text
            actions_log.append(f"SL-008：清洗旁白中 {san_narr.replaced_count} 处《广告法》红线词")
        san_vis = auto_sanitize_ad_law_text(s.visual_desc)
        if san_vis.replaced_count > 0:
            s.visual_desc = san_vis.sanitized_text
            actions_log.append(f"SL-008：清洗画面文案中 {san_vis.replaced_count} 处《广告法》红线词")

        combined = f"{s.beat_label} {s.visual_desc}"
        bound_types = {
            str(bible_assets_by_id[aid].get("asset_type"))
            for aid in s.bible_asset_ids
            if aid in bible_assets_by_id
        }
        if blueprint_type == "product_ad" and _PRODUCT_MENTION_RE.search(combined) and "product" not in bound_types and default_product_ids:
            s.bible_asset_ids.append(default_product_ids[0])
            actions_log.append("SL-005：自动补绑项目已锁定产品圣经锚图 ID")
        if blueprint_type == "short_drama" and _CHARACTER_MENTION_RE.search(combined) and "character" not in bound_types and default_char_ids:
            s.bible_asset_ids.append(default_char_ids[0])
            actions_log.append("SL-006：自动补绑角色圣经锚图 ID")

    # 4. SL-007 打破连续 3 镜重复景别
    for idx in range(2, len(expanded)):
        if expanded[idx].shot_size == expanded[idx - 1].shot_size == expanded[idx - 2].shot_size:
            old_size = expanded[idx].shot_size
            next_idx = (_SHOT_SIZE_CYCLE.index(old_size) + 1) % len(_SHOT_SIZE_CYCLE) if old_size in _SHOT_SIZE_CYCLE else 0
            expanded[idx].shot_size = _SHOT_SIZE_CYCLE[next_idx]
            actions_log.append(f"SL-007：镜头 #{idx + 1} 景别由「{old_size}」交替调整为「{expanded[idx].shot_size}」")

    # 5. SL-010 全片总时长与 target_duration_ms 精确零误差对齐（保持每镜 1500..5000ms）
    if target_duration_ms >= 1500:
        cur_total = sum(s.duration_ms for s in expanded)
        # 若整体镜头数太少导致每镜 5000ms 仍达不到 target_duration_ms，自动补充节奏承接镜
        while len(expanded) * 5000 < target_duration_ms:
            expanded.append(
                ShotSpecInput(
                    beat_label=f"卖点补强镜 #{len(expanded) + 1}",
                    start_ms=0,
                    duration_ms=3000,
                    shot_size=_SHOT_SIZE_CYCLE[len(expanded) % len(_SHOT_SIZE_CYCLE)],
                    camera_motion="缓慢推近",
                    visual_desc="核心卖点细节质感强化镜头，延续全片暗黑商业影棚主色调",
                    narration_text="",
                    bible_asset_ids=list(default_product_ids[:1]) if blueprint_type == "product_ad" else [],
                    model_prompts={},
                )
            )
            actions_log.append("SL-010：目标时长较长，自动补充 1 个商业节奏承接原子镜")

        # 若整体镜头数太多导致每镜 1500ms 仍超出 target_duration_ms，保留前 N 镜
        while len(expanded) > 1 and len(expanded) * 1500 > target_duration_ms:
            expanded.pop()
            actions_log.append("SL-010：镜头密度超出目标时长容量，精简冗余尾镜")

        cur_total = sum(s.duration_ms for s in expanded)
        diff = target_duration_ms - cur_total
        if abs(diff) > 0:
            # 在 [1500, 5000] 区间内逐镜平滑分配差额至精确 0ms
            guard_rounds = 0
            while diff != 0 and guard_rounds < 8:
                guard_rounds += 1
                step_sign = 1 if diff > 0 else -1
                per_shot = max(1, abs(diff) // len(expanded))
                progressed = False
                for s in expanded:
                    if diff == 0:
                        break
                    room = (5000 - s.duration_ms) if step_sign > 0 else (s.duration_ms - 1500)
                    if room <= 0:
                        continue
                    take = min(room, abs(diff), max(per_shot, 50))
                    s.duration_ms += step_sign * take
                    diff -= step_sign * take
                    progressed = True
                if not progressed:
                    break
            actions_log.append(f"SL-010：完成全片原子镜头总时长对齐补偿，当前误差 {sum(s.duration_ms for s in expanded) - target_duration_ms:+d}ms")

    # 6. 重算顺序索引、连续 start_ms 并补齐 4 模型方言 Prompt（SL-009）
    cursor = 0
    for idx, s in enumerate(expanded):
        s.order_index = idx
        s.start_ms = cursor
        cursor += s.duration_ms
        s.model_prompts = compile_model_dialect_prompts(
            s,
            bible_assets_by_id=bible_assets_by_id,
            aspect_ratio=aspect_ratio,
        )

    return expanded, actions_log
