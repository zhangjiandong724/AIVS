from __future__ import annotations

import json
import math
import re
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ad_law_radar import AdLawWarning, auto_sanitize_ad_law_text, scan_ad_law
from app.core.errors import ConflictError, NotFoundError
from app.core.shootability_linter import (
    LintIssue,
    ShootabilityLintReport,
    ShotSpecInput,
    auto_fix_shots,
    compile_model_dialect_prompts,
    run_shootability_linter,
)
from app.models.domain import BibleAsset, ClientOrder, CostLedger, Job, PlanVersion, Project, Shot, utc_now_iso
from app.providers.billing import BillableProviderGateway


# ============================================================================
# 1. 三大专家强 Schema 契约
# ============================================================================
class CostTierEstimate(BaseModel):
    tier_id: Literal["economy_4080_upscale", "standard_1080p_hybrid", "flagship_4k_hero"]
    label: str
    estimated_shots: int = Field(..., ge=1)
    estimated_cost_cny: float = Field(..., ge=0.0)
    estimated_margin_pct: float | None = None
    recommended: bool = False
    pipeline_summary: str


class StrategistDiagnosis(BaseModel):
    """专家 1 · 制片策略师强 Schema 输出（缺口 ≤ 3 问 + 三档成本预估）。"""

    core_selling_points: list[str] = Field(..., min_length=1, max_length=5)
    target_audience: str = Field(..., min_length=4)
    hook_strategy: str = Field(..., min_length=4)
    gap_questions: list[str] = Field(default_factory=list, max_length=3)
    cost_tiers: list[CostTierEstimate] = Field(..., min_length=3, max_length=3)
    reference_dna_applied: bool = False
    provider: str = ""
    model_name: str = ""
    cost_cny: float = 0.0


class CreativeDirection(BaseModel):
    """单个差异化创意方向。"""

    direction_index: int = Field(..., ge=0, le=2)
    style_tag: str = Field(..., min_length=2, max_length=40)
    title: str = Field(..., min_length=2, max_length=80)
    hook_3s: str = Field(..., min_length=4, max_length=200)
    narrative_arc: str = Field(..., min_length=4, max_length=300)
    visual_tone: str = Field(..., min_length=2, max_length=120)
    cta_line: str = Field(..., min_length=2, max_length=160)


class ScreenwriterLLMOutput(BaseModel):
    """供 LLM Structured Output 校验的平台编剧强 Schema。"""

    directions: list[CreativeDirection] = Field(..., min_length=3, max_length=3)
    selected_direction_index: int = Field(default=0, ge=0, le=2)
    script_title: str = Field(..., min_length=2, max_length=120)
    script_text: str = Field(..., min_length=20, max_length=12000)


class DirectorShotDraft(BaseModel):
    beat_label: str = Field(..., min_length=1, max_length=60)
    duration_ms: int = Field(..., ge=1200, le=5000)
    shot_size: str = Field(..., min_length=1, max_length=30)
    camera_motion: str = Field(..., min_length=1, max_length=40)
    visual_desc: str = Field(..., min_length=6, max_length=600)
    narration_text: str = Field(default="", max_length=300)


class DirectorLLMOutput(BaseModel):
    shots: list[DirectorShotDraft] = Field(..., min_length=2, max_length=40)


# ============================================================================
# 2. 项目上下文采集辅助函数
# ============================================================================
def _load_project_bible_map(db: Session, project: Project) -> dict[str, dict[str, Any]]:
    stmt = select(BibleAsset).where(BibleAsset.project_id == project.id)
    rows = list(db.execute(stmt).scalars().all())
    if project.series_id:
        series_rows = db.execute(select(BibleAsset).where(BibleAsset.series_id == project.series_id)).scalars().all()
        rows.extend(series_rows)

    result: dict[str, dict[str, Any]] = {}
    for a in rows:
        try:
            ocr = json.loads(a.ocr_required_texts_json or "[]")
        except Exception:
            ocr = []
        try:
            anchors = json.loads(a.anchor_media_ids_json or "[]")
        except Exception:
            anchors = []
        result[a.id] = {
            "id": a.id,
            "asset_type": a.asset_type,
            "name": a.name,
            "canonical_prompt": a.canonical_prompt,
            "ocr_required_texts": ocr if isinstance(ocr, list) else [],
            "anchor_media_ids": anchors if isinstance(anchors, list) else [],
            "locked": bool(a.locked),
        }
    return result


def _load_latest_reference_summary(db: Session, project_id: str) -> dict[str, Any] | None:
    job = (
        db.execute(
            select(Job)
            .where(
                Job.project_id == project_id,
                Job.job_type == "reference_video_analyze",
                Job.status == "succeeded",
            )
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    if not job or not job.result_json:
        return None
    try:
        return json.loads(job.result_json)
    except Exception:
        return None


def _compute_three_tier_estimates(db: Session, project: Project) -> list[CostTierEstimate]:
    est_shots = max(4, min(30, int(round(project.target_duration_ms / 3000.0))))
    # 查询最新有效商业订单报价以计算真实毛利率
    order = (
        db.execute(
            select(ClientOrder)
            .where(ClientOrder.project_id == project.id, ClientOrder.status != "cancelled")
            .order_by(ClientOrder.created_at.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    quote = float(order.quote_cny) if order and order.quote_cny > 0 else None

    def _margin(cost: float) -> float | None:
        if not quote or quote <= 0:
            return None
        return round(((quote - cost) / quote) * 100.0, 1)

    # 真实第一性原理成本数学：
    # 经济档：4080 本地生图 ¥0 + 云端 720p Draft 抽卡 (均 1.5 次) + 本地 4080 4K/60fps 升格 ¥0
    eco_cost = round(est_shots * (0.0 + 1.5 * 1.15) + 2.8, 2)
    # 标准档：云端 1080p 混编 (均 2 次抽卡) + 云端语音与部分关键帧
    std_cost = round(est_shots * (0.28 + 2.0 * 2.45) + 6.5, 2)
    # 旗舰档：全云端 4K Hero + Multi-Take N=3 盲选精修
    pro_cost = round(est_shots * (0.45 + 3.0 * 5.20) + 14.0, 2)

    return [
        CostTierEstimate(
            tier_id="economy_4080_upscale",
            label="经济高毛利档（720p 抽卡 + 本机 4080 4K 升格）",
            estimated_shots=est_shots,
            estimated_cost_cny=eco_cost,
            estimated_margin_pct=_margin(eco_cost),
            recommended=True,
            pipeline_summary="关键帧与 4K 超分/60fps 补帧走本机 RTX 4080（¥0 云费），云端仅跑低价 720p Draft，算力成本立省 65%+。",
        ),
        CostTierEstimate(
            tier_id="standard_1080p_hybrid",
            label="标准商业交付档（1080p 多路由混编）",
            estimated_shots=est_shots,
            estimated_cost_cny=std_cost,
            estimated_margin_pct=_margin(std_cost),
            recommended=False,
            pipeline_summary="核心卖点镜采用 Kling/Seedance 1080p 首尾帧锁定，常规过渡镜由本机 4080 辅算，平衡效率与成片稳定性。",
        ),
        CostTierEstimate(
            tier_id="flagship_4k_hero",
            label="旗舰 4A 大片档（全云端 Hero + 3 Take 盲选）",
            estimated_shots=est_shots,
            estimated_cost_cny=pro_cost,
            estimated_margin_pct=_margin(pro_cost),
            recommended=False,
            pipeline_summary="全片高规格模型 N=3 并发抽卡盲选 + 旗舰 VLM 质检，适合高客单品牌 TVC 首发主片。",
        ),
    ]


# ============================================================================
# 3. 专家 1：制片策略师
# ============================================================================
async def run_strategist_expert(
    db: Session,
    *,
    project: Project,
    gateway: BillableProviderGateway,
    extra_notes: str = "",
) -> tuple[StrategistDiagnosis, list[CostLedger]]:
    bible_map = _load_project_bible_map(db, project)
    ref_summary = _load_latest_reference_summary(db, project.id)
    tiers = _compute_three_tier_estimates(db, project)

    # 真实诊断项目缺口（严格 <= 3 问）
    real_gaps: list[str] = []
    has_locked_product = any(a["asset_type"] == "product" and a["locked"] for a in bible_map.values())
    has_locked_brand = any(a["asset_type"] == "brand_kit" and a["locked"] for a in bible_map.values())
    if project.blueprint_type == "product_ad" and not has_locked_product:
        real_gaps.append("当前尚未锁定「产品主体圣经（白底多角度锚图 + OCR 商标文字）」，是否立即补传以防商品外包装漂移？")
    if not ref_summary:
        real_gaps.append("尚未拆解对标参考片，正片是优先采用「1.8–2.5s 快切信息流节奏」还是「3.5s 质感品牌大片节奏」？")
    if project.blueprint_type == "product_ad" and not has_locked_brand:
        real_gaps.append("客户是否有明确的禁用色调或尾版 Packshot 强制口号（如限时活动/品牌 Slogan）需要写入 VI 规范？")
    if len(real_gaps) < 3 and len(project.brief_text.strip()) < 45:
        real_gaps.append("核心受众最痛的 1 个使用场景与竞品对比差异点是什么？")
    real_gaps = real_gaps[:3]

    class _StrategistLLM(BaseModel):
        core_selling_points: list[str] = Field(..., min_length=2, max_length=4)
        target_audience: str = Field(..., min_length=6)
        hook_strategy: str = Field(..., min_length=6)
        gap_questions: list[str] = Field(default_factory=list, max_length=3)

    prompt = (
        f"你是 AIVS 2.0 商业制片策略总监。请为项目「{project.title}」输出强结构化制片诊断：\n"
        f"- 蓝图={project.blueprint_type}，平台={project.target_platform}，画幅={project.aspect_ratio}，"
        f"目标时长={project.target_duration_ms // 1000}秒，商业目标={project.goal}\n"
        f"- 原始简报：{project.brief_text}\n"
        f"- 已绑定圣经资产数：{len(bible_map)}（产品锁定={has_locked_product}，品牌VI锁定={has_locked_brand}）\n"
        f"- 参考片拆解骨架：{'已接入' if ref_summary else '未接入'}\n"
        f"- 补充说明：{extra_notes or '无'}\n"
        f"请输出 JSON：core_selling_points(2-4条), target_audience, hook_strategy, gap_questions(严格<=3问)。"
    )

    llm_out, ledgers = await gateway.invoke_llm_structured(
        db,
        project_id=project.id,
        stage="INTAKE",
        prompt=prompt,
        response_schema=_StrategistLLM,
        system_prompt="你是顶级商业广告制片策略总监，严格遵守 JSON Schema，严禁空话套话。",
        model_tier="balanced",
    )

    adapter = gateway.registry.get_llm()
    if adapter.is_mock:
        # 离线确定性高保真商业诊断（仍真实走完了 LLM 网关校验与账本入账）
        product_names = [a["name"] for a in bible_map.values() if a["asset_type"] in ("product", "brand_kit")]
        subject = product_names[0] if product_names else project.title
        ref_hook_note = (
            f"继承已拆解参考片节奏（均镜 {ref_summary['average_shot_ms'] / 1000:.2f}s，前 3 秒 {ref_summary['hook']['cuts_in_hook']} 切）"
            if ref_summary
            else "前 1.8 秒微距高光视觉反差起手，2.5 秒内完成核心主体亮相"
        )
        diagnosis = StrategistDiagnosis(
            core_selling_points=[
                f"{subject} 核心材质/工业设计微距可视化佐证（一眼建立高客单溢价感）",
                f"贴合「{project.goal}」目标的 3 秒黄金钩子与强记忆点收口",
                f"适配 {project.target_platform} ({project.aspect_ratio}) 安全区与完播节奏曲线",
            ],
            target_audience=f"{project.target_platform} 高净值品质决策人群，重视真实工艺细节与场景共鸣，反感廉价硬广。",
            hook_strategy=ref_hook_note,
            gap_questions=real_gaps,
            cost_tiers=tiers,
            reference_dna_applied=bool(ref_summary),
            provider=adapter.provider_name,
            model_name=adapter.model_name,
            cost_cny=round(sum(float(r.amount_cny) for r in ledgers), 4),
        )
    else:
        diagnosis = StrategistDiagnosis(
            core_selling_points=llm_out.core_selling_points[:4],
            target_audience=llm_out.target_audience,
            hook_strategy=llm_out.hook_strategy,
            gap_questions=(llm_out.gap_questions or real_gaps)[:3],
            cost_tiers=tiers,
            reference_dna_applied=bool(ref_summary),
            provider=adapter.provider_name,
            model_name=adapter.model_name,
            cost_cny=round(sum(float(r.amount_cny) for r in ledgers), 4),
        )

    return diagnosis, ledgers


# ============================================================================
# 4. 专家 2：平台编剧专家（3 个真正差异化方向 + 不可变版本快照 + 广告法雷达）
# ============================================================================
def _build_differentiated_offline_plan(
    project: Project,
    *,
    direction_index: int,
    bible_map: dict[str, dict[str, Any]],
    ref_summary: dict[str, Any] | None,
    custom_instruction: str,
) -> ScreenwriterLLMOutput:
    """
    离线高保真差异化商业编剧生成器：
    保证 3 个方向在风格、钩子、镜头语言、台词口吻上截然不同，绝不使用模板千篇一律占位符。
    """
    product_assets = [a for a in bible_map.values() if a["asset_type"] == "product"]
    subject = product_assets[0]["name"] if product_assets else project.title
    ocr_texts = product_assets[0]["ocr_required_texts"] if product_assets else []
    brand_tag = ocr_texts[0] if ocr_texts else subject
    dur_s = max(15, project.target_duration_ms // 1000)

    directions = [
        CreativeDirection(
            direction_index=0,
            style_tag="视觉微距质感流",
            title="暗黑影棚微距美学 · 电影级工艺雕刻",
            hook_3s=f"0.0s 极暗黑金影棚中一束暖金侧逆光扫过「{subject}」拉丝金属倒角，1.8s 极速切微距细节定格。",
            narrative_arc="光影悬念起手 → 精密工艺微距三连切 → 核心使用体验高潮 → 极简黑金品牌定版 Packshot",
            visual_tone="高定暗黑影棚 · 85mm 浅景深 · 暖金与铂铬对比光",
            cta_line=f"{brand_tag}，把每一次日常升级为旗舰级感官仪式。",
        ),
        CreativeDirection(
            direction_index=1,
            style_tag="痛点反差痛击流",
            title="3 秒痛点暴击 · 实测反差强转化",
            hook_3s=f"0.0s 灰暗凌乱的传统低效痛点特写伴随急促拟音，1.5s 硬切「{subject}」精准利落破局！",
            narrative_arc="真实痛点直击 → 传统方案翻车对比 → 主角产品 3 步直观实测 → 限时礼遇强转化收口",
            visual_tone="冷暖强反差 · 快切节奏 · 清晰卖点悬浮数据卡",
            cta_line=f"告别将就，现在体验 {brand_tag}，把时间留给更值得的事。",
        ),
        CreativeDirection(
            direction_index=2,
            style_tag="情绪叙事共鸣流",
            title="清晨/深夜主理人独白 · 高端生活方式共鸣",
            hook_3s=f"0.0s 城市微光窗景与低沉温暖人声切入：“真正拉开质感差距的，往往藏在没人注意的 30 秒里。”",
            narrative_arc="主理人氛围开场 → 人物与产品自然交互细节 → 情绪价值升华金句 → 品牌留白尾版",
            visual_tone="胶片柔焦自然光 · 舒缓推镜 · 电影感呼吸留白",
            cta_line=f"与 {brand_tag} 一起，定义属于你的高标准生活日常。",
        ),
    ]

    chosen = directions[direction_index % 3]
    pacing_hint = (
        f"（对标参考片均镜 {ref_summary['average_shot_ms'] / 1000:.2f}s）"
        if ref_summary
        else f"（{dur_s}s 商业标准 2.5–3.5s 原子镜节奏）"
    )
    extra_clause = f"\n【导演定制指令】{custom_instruction.strip()}" if custom_instruction.strip() else ""

    # AIVS 2.1 垂直行业语境识别（杜绝把实体俱乐部/门店/餐饮套写成消费电子“机身棱线与光学玻璃倒角”）
    combined_ctx = f"{project.title} {project.goal} {project.brief_text} {subject}".lower()
    is_sports_club = any(k in combined_ctx for k in ("台球", "斯诺克", "snooker", "俱乐部", "球房", "高尔夫", "网球", "健身"))
    is_local_venue = is_sports_club or any(k in combined_ctx for k in ("门店", "会所", "展厅", "咖啡馆", "餐厅", "酒店", "民宿", "空间"))

    if direction_index == 0:
        if is_sports_club:
            script_lines = [
                f"【片名】{project.title} · {chosen.style_tag} {pacing_hint}",
                f"【01 · 3秒黄金钩子】聚光灯下细微巧克粉尘微扬，球杆贴近洁白母球，清脆一声破寂开杆。",
                f"【02 · 空间全景】步入 {brand_tag} 开阔赛场，整排 {subject} 在专业无影灯阵下静待对局。",
                f"【03 · 质感与背书】赛事级台呢顺滑走位与专业硬件标准，每一杆击球都忠于精准手感。",
                f"【04 · 沉浸社交】宽敞真皮观赛席与克制绅士氛围，无论独练清台还是老友深夜对弈皆从容。",
                f"【05 · 品牌定版收口】镜头稳步定格门店招牌与营业信息，{chosen.cta_line}",
            ]
        elif is_local_venue:
            script_lines = [
                f"【片名】{project.title} · {chosen.style_tag} {pacing_hint}",
                f"【01 · 3秒黄金钩子】推门步入 {brand_tag}，柔和建筑光影瞬间把城市喧嚣隔绝在外。",
                f"【02 · 空间细节】镜头滑过 {subject} 的真实材质肌理与氛围灯光，呈现松弛高级的线下体验。",
                f"【03 · 体验高潮】从环境尺度到服务细节一气呵成，让每一次到店停留都成为质感享受。",
                f"【04 · 口碑佐证】用真实可见的空间标准与长期口碑，回应挑剔的城市生活审美。",
                f"【05 · 品牌定版收口】宽幅定格门店地标与营业时段，{chosen.cta_line}",
            ]
        else:
            script_lines = [
                f"【片名】{project.title} · {chosen.style_tag} {pacing_hint}",
                f"【01 · 3秒黄金钩子】黑金暗场里，一束锐利光刀划过 {subject} 机身棱线，精密材质瞬间苏醒。",
                f"【02 · 质感微距】微距镜头贴近每一处金属拉丝与光学玻璃倒角，细节经得起 4K 放大审视。",
                f"【03 · 核心动作高潮】核心功能流畅启动，光影与物理细节同步推进，稳健输出令人安心的旗舰质感。",
                f"【04 · 价值佐证】从结构精度到触感回弹，{brand_tag} 用可看见的工艺标准回应挑剔眼光。",
                f"【05 · 品牌定版收口】暗场慢推定格主体全貌，{chosen.cta_line}",
            ]
    elif direction_index == 1:
        script_lines = [
            f"【片名】{project.title} · {chosen.style_tag} {pacing_hint}",
            f"【01 · 3秒痛点钩子】你是不是也受够了参数漂亮、一上手却处处卡顿凑合的旧体验？",
            f"【02 · 硬切破局】硬切进场！看看 {subject} 如何用直观可见的硬核表现打破常规。",
            f"【03 · 卖点实测】无需复杂学习成本，关键步骤一气呵成，每一次实测都稳稳在线。",
            f"【04 · 对比口碑】真正好用的商业级品质，靠的不是夸张口号，而是每天高频使用后的可靠口碑。",
            f"【05 · 行动转化】点击了解 {brand_tag}，即刻升级你的主力装备。{chosen.cta_line}",
        ]
    else:
        script_lines = [
            f"【片名】{project.title} · {chosen.style_tag} {pacing_hint}",
            f"【01 · 3秒情绪钩子】真正拉开生活质感差距的，往往就藏在每天开始前的那短短三十秒。",
            f"【02 · 氛围建立】晨光斜洒桌面，指尖轻触 {subject}，温润利落的机械反馈让节奏瞬间安静下来。",
            f"【03 · 细节共鸣】不喧哗，不堆砌，把繁复工程藏进克制线条里，只把从容留给当下。",
            f"【04 · 情绪升华】好的器物从不只是工具，更是懂你审美与效率标准的长期伙伴。",
            f"【05 · 留白收口】镜头缓缓拉远定格品牌标识，{chosen.cta_line}",
        ]

    return ScreenwriterLLMOutput(
        directions=directions,
        selected_direction_index=direction_index % 3,
        script_title=f"{project.title}（{chosen.style_tag}）",
        script_text="\n".join(script_lines) + extra_clause,
    )


async def generate_plan_version(
    db: Session,
    *,
    project: Project,
    gateway: BillableProviderGateway,
    direction_index: int = 0,
    custom_instruction: str = "",
    created_by: str = "agent",
) -> tuple[PlanVersion, list[AdLawWarning], list[CostLedger]]:
    """
    调用平台编剧专家生成 3 个差异化方向与完整脚本，原子写入不可变 PlanVersion 快照，
    自动运行《广告法》违禁词扫描并更新 project.active_plan_version_id。
    """
    safe_dir = max(0, min(2, int(direction_index)))
    bible_map = _load_project_bible_map(db, project)
    ref_summary = _load_latest_reference_summary(db, project.id)

    prompt = (
        f"你是 AIVS 2.0 商业平台编剧专家。请为项目「{project.title}」输出 3 个真正差异化的创意方向，"
        f"并严格按照方向索引 direction_index={safe_dir} 撰写完整分段落商业脚本文案：\n"
        f"- 蓝图={project.blueprint_type}，平台={project.target_platform}，画幅={project.aspect_ratio}，"
        f"目标时长={project.target_duration_ms // 1000}秒，商业目标={project.goal}\n"
        f"- 简报内容：{project.brief_text}\n"
        f"- 额外创作要求：{custom_instruction or '严禁出现《广告法》极限词（全网第一/根治/绝对有效等），适合配音口播'}\n"
        f"要求：3 个方向必须在钩子、叙事结构、视觉风格上截然不同；script_text 为清晰的分段口播脚本。"
    )

    llm_out, ledgers = await gateway.invoke_llm_structured(
        db,
        project_id=project.id,
        stage="SCRIPT_APPROVED",
        prompt=prompt,
        response_schema=ScreenwriterLLMOutput,
        system_prompt="你是中国商业短视频与品牌大片首席编剧，严守《广告法》红线，输出严格 JSON。",
        model_tier="balanced",
    )

    adapter = gateway.registry.get_llm()
    final_out = (
        _build_differentiated_offline_plan(
            project,
            direction_index=safe_dir,
            bible_map=bible_map,
            ref_summary=ref_summary,
            custom_instruction=custom_instruction,
        )
        if adapter.is_mock
        else llm_out
    )
    # 保证 3 个方向索引规范
    directions_payload = [d.model_dump() for d in final_out.directions[:3]]
    for idx, item in enumerate(directions_payload):
        item["direction_index"] = idx

    ad_warnings = scan_ad_law(final_out.script_text)

    max_v = db.execute(
        select(func.max(PlanVersion.version_no)).where(PlanVersion.project_id == project.id)
    ).scalar_one()
    next_version = int(max_v or 0) + 1

    pv = PlanVersion(
        project_id=project.id,
        version_no=next_version,
        direction_index=safe_dir,
        directions_json=json.dumps(directions_payload, ensure_ascii=False),
        script_text=final_out.script_text,
        ad_law_warnings_json=json.dumps([w.model_dump() for w in ad_warnings], ensure_ascii=False),
        created_by=created_by,
        created_at=utc_now_iso(),
    )
    db.add(pv)
    db.flush()
    project.active_plan_version_id = pv.id
    project.updated_at = utc_now_iso()
    db.add(project)
    db.commit()
    db.refresh(pv)
    db.refresh(project)
    return pv, ad_warnings, ledgers


def save_manual_plan_revision(
    db: Session,
    *,
    project: Project,
    script_text: str,
    direction_index: int | None = None,
    base_version: PlanVersion | None = None,
    created_by: str = "user",
) -> tuple[PlanVersion, list[AdLawWarning]]:
    """
    不可变版本保存：用户编辑脚本或执行广告法一键清洗时，永远派生新的 version_no 快照，绝不覆盖历史。
    """
    source = base_version
    if source is None and project.active_plan_version_id:
        source = db.get(PlanVersion, project.active_plan_version_id)

    directions_json = source.directions_json if source else "[]"
    effective_dir = direction_index if direction_index is not None else (source.direction_index if source else 0)
    ad_warnings = scan_ad_law(script_text)

    max_v = db.execute(
        select(func.max(PlanVersion.version_no)).where(PlanVersion.project_id == project.id)
    ).scalar_one()
    next_version = int(max_v or 0) + 1

    pv = PlanVersion(
        project_id=project.id,
        version_no=next_version,
        direction_index=max(0, min(2, int(effective_dir))),
        directions_json=directions_json,
        script_text=script_text,
        ad_law_warnings_json=json.dumps([w.model_dump() for w in ad_warnings], ensure_ascii=False),
        audio_master_media_id=source.audio_master_media_id if source else None,
        whisper_alignment_json=source.whisper_alignment_json if source else None,
        created_by=created_by,
        created_at=utc_now_iso(),
    )
    db.add(pv)
    db.flush()
    project.active_plan_version_id = pv.id
    project.updated_at = utc_now_iso()
    db.add(project)
    db.commit()
    db.refresh(pv)
    db.refresh(project)
    return pv, ad_warnings


def rollback_plan_version(db: Session, *, project: Project, target_version_id: str) -> PlanVersion:
    """无损版本回滚：将项目当前激活策划指针精准切换回历史不可变快照。"""
    target = db.get(PlanVersion, target_version_id)
    if not target or target.project_id != project.id:
        raise NotFoundError("策划版本快照", target_version_id)
    project.active_plan_version_id = target.id
    project.updated_at = utc_now_iso()
    db.add(project)
    db.commit()
    db.refresh(project)
    return target


# ============================================================================
# 5. 专家 3：视觉导演 & 可拍性编译器（编译原子分镜 + 10 规则全检 + 自动修复）
# ============================================================================
def _extract_script_sentences(script_text: str) -> list[str]:
    lines = []
    for raw in (script_text or "").splitlines():
        clean = raw.strip()
        if not clean or clean.startswith("【片名】") or clean.startswith("【导演定制指令】"):
            continue
        clean = re.sub(r"^【[^】]+】\s*", "", clean).strip()
        if clean:
            lines.append(clean)
    if not lines:
        return ["核心主体暗黑影棚特写切入，展现旗舰工艺与高光质感。", "定格品牌标识，传递值得信赖的商业口碑。"]
    # 进一步按句号/问号/感叹号细拆
    out: list[str] = []
    for line in lines:
        parts = [p.strip() for p in re.split(r"(?<=[。！？!?])", line) if p.strip()]
        out.extend(parts or [line])
    return out


def _build_deterministic_director_shots(
    project: Project,
    plan_version: PlanVersion,
    bible_map: dict[str, dict[str, Any]],
) -> list[ShotSpecInput]:
    """根据项目目标时长与脚本自动编译 2.0–4.5s 黄金商业原子分镜序列（总长严格对齐 target_duration_ms）。"""
    target_ms = max(5000, int(project.target_duration_ms))
    shot_count = max(3, min(26, int(round(target_ms / 3000.0))))
    # 确保 shot_count * 1500 <= target_ms <= shot_count * 5000
    while shot_count * 5000 < target_ms:
        shot_count += 1
    while shot_count > 1 and shot_count * 1500 > target_ms:
        shot_count -= 1

    sentences = _extract_script_sentences(plan_version.script_text)
    product_ids = [aid for aid, a in bible_map.items() if a["asset_type"] == "product"]
    char_ids = [aid for aid, a in bible_map.items() if a["asset_type"] == "character"]
    brand_ids = [aid for aid, a in bible_map.items() if a["asset_type"] == "brand_kit"]
    subject_name = (
        bible_map[product_ids[0]]["name"]
        if product_ids
        else (bible_map[brand_ids[0]]["name"] if brand_ids else project.title)
    )

    scales = ["微距特写", "近景", "中景", "全景"]
    motions = ["微推镜头", "水平横移", "固定特写", "环绕运镜", "缓慢拉远"]
    base_dur = target_ms // shot_count
    rem = target_ms - base_dur * shot_count

    specs: list[ShotSpecInput] = []
    cursor = 0
    for idx in range(shot_count):
        dur = base_dur + (rem if idx == shot_count - 1 else 0)
        dur = max(1500, min(5000, dur))
        # 从脚本文案均匀映射本镜旁白，避免语速超 SL-003 上限（<= 4.5 字/秒）
        raw_line = sentences[idx % len(sentences)] if idx < len(sentences) else ""
        max_chars = max(6, int(math.floor((dur / 1000.0) * 4.2)))
        narration = raw_line[:max_chars] if raw_line else ""

        if idx == 0:
            label = "3秒黄金钩子"
            visual = f"{subject_name} 极暗影棚侧逆光微距特写，暖金高光掠过主体核心材质边缘"
        elif idx == shot_count - 1:
            label = "品牌定版收口"
            visual = f"{subject_name} 居中构图定版 Packshot，克制暖金柔光勾勒完整产品轮廓与清晰品牌标识"
        else:
            label = f"卖点递进 #{idx + 1}"
            visual = (
                f"{subject_name} 商业棚拍{scales[idx % len(scales)]}，"
                f"{'聚焦结构工艺与金属反射质感' if idx % 2 == 1 else '展示真实高雅使用场景与流畅光影过渡'}"
            )

        bound_ids: list[str] = []
        if project.blueprint_type == "product_ad" and product_ids:
            bound_ids.append(product_ids[0])
        if project.blueprint_type == "short_drama" and char_ids:
            bound_ids.append(char_ids[0])
        if idx == shot_count - 1 and brand_ids and brand_ids[0] not in bound_ids:
            bound_ids.append(brand_ids[0])

        s = ShotSpecInput(
            order_index=idx,
            beat_label=label,
            start_ms=cursor,
            duration_ms=dur,
            shot_size=scales[idx % len(scales)],
            camera_motion=motions[idx % len(motions)],
            visual_desc=visual,
            narration_text=narration,
            bible_asset_ids=bound_ids,
            model_prompts={},
        )
        s.model_prompts = compile_model_dialect_prompts(
            s,
            bible_assets_by_id=bible_map,
            aspect_ratio=project.aspect_ratio,
        )
        specs.append(s)
        cursor += dur

    return specs


def _persist_shots_and_lint(
    db: Session,
    *,
    project: Project,
    plan_version: PlanVersion,
    specs: list[ShotSpecInput],
    bible_map: dict[str, dict[str, Any]],
) -> tuple[list[Shot], ShootabilityLintReport]:
    report = run_shootability_linter(
        specs,
        blueprint_type=project.blueprint_type,
        target_duration_ms=project.target_duration_ms,
        bible_assets_by_id=bible_map,
    )

    # 清除该版本旧分镜，原子写入最新编译分镜（保留外键级联一致性）
    old_shots = db.execute(select(Shot).where(Shot.plan_version_id == plan_version.id)).scalars().all()
    for old in old_shots:
        db.delete(old)
    db.flush()

    issues_by_idx: dict[int, list[dict[str, Any]]] = {}
    for iss in report.issues:
        if iss.shot_index is not None:
            issues_by_idx.setdefault(iss.shot_index, []).append(iss.model_dump())

    saved_shots: list[Shot] = []
    cursor = 0
    for idx, s in enumerate(specs, start=1):
        # DB Shot 表约束 duration_ms BETWEEN 500 AND 10000
        db_dur = max(500, min(10000, int(s.duration_ms)))
        row = Shot(
            plan_version_id=plan_version.id,
            order_index=idx - 1,
            beat_label=s.beat_label,
            start_ms=cursor,
            duration_ms=db_dur,
            shot_size=s.shot_size,
            camera_motion=s.camera_motion,
            visual_desc=s.visual_desc,
            narration_text=s.narration_text,
            bible_asset_ids_json=json.dumps(s.bible_asset_ids, ensure_ascii=False),
            model_prompts_json=json.dumps(s.model_prompts, ensure_ascii=False),
            lint_warnings_json=json.dumps(issues_by_idx.get(idx, []), ensure_ascii=False),
            qc_status="passed" if not any(w["severity"] == "ERROR" for w in issues_by_idx.get(idx, [])) else "pending",
            qc_report_json="{}",
        )
        db.add(row)
        saved_shots.append(row)
        cursor += db_dur

    db.commit()
    for r in saved_shots:
        db.refresh(r)

    # 回填 shot_id 到 report 中
    for iss in report.issues:
        if iss.shot_index is not None and 1 <= iss.shot_index <= len(saved_shots):
            iss.shot_id = saved_shots[iss.shot_index - 1].id

    return saved_shots, report


async def compile_visual_director_shots(
    db: Session,
    *,
    project: Project,
    plan_version: PlanVersion,
    gateway: BillableProviderGateway,
    auto_fix: bool = True,
) -> tuple[list[Shot], ShootabilityLintReport, list[str], list[CostLedger]]:
    """
    专家 3 · 视觉导演与可拍性编译器：
    将指定策划版本脚本编译为 2–5 秒原子分镜清单，生成 Flux/Kling/Seedance/Veo 四模型方言 Prompt，
    执行 10 条可拍性规则全量扫描（可选一键自动修复），原子落盘至 shots 表。
    """
    bible_map = _load_project_bible_map(db, project)
    prompt = (
        f"你是 AIVS 2.0 视觉导演与可拍性编译器。请将以下脚本编译为符合 AI 物理规律的 2–5 秒原子镜头序列：\n"
        f"- 项目：{project.title}（蓝图={project.blueprint_type}，画幅={project.aspect_ratio}，总时长={project.target_duration_ms}ms）\n"
        f"- 脚本正文：\n{plan_version.script_text}\n"
        f"规则：单镜 1500–5000ms，禁止连续 3 镜同景别，禁止多人打斗/手写小字等高败率动作，总时长贴近目标时长。"
    )

    llm_out, ledgers = await gateway.invoke_llm_structured(
        db,
        project_id=project.id,
        stage="SCRIPT_APPROVED",
        prompt=prompt,
        response_schema=DirectorLLMOutput,
        system_prompt="你是商业广告视觉导演，严格输出 JSON 分镜清单。",
        model_tier="balanced",
    )

    adapter = gateway.registry.get_llm()
    if adapter.is_mock:
        specs = _build_deterministic_director_shots(project, plan_version, bible_map)
    else:
        default_prod = [aid for aid, a in bible_map.items() if a["asset_type"] == "product"][:1]
        default_char = [aid for aid, a in bible_map.items() if a["asset_type"] == "character"][:1]
        specs = []
        cursor = 0
        for idx, d in enumerate(llm_out.shots):
            bound = list(default_prod) if project.blueprint_type == "product_ad" else (list(default_char) if project.blueprint_type == "short_drama" else [])
            spec = ShotSpecInput(
                order_index=idx,
                beat_label=d.beat_label,
                start_ms=cursor,
                duration_ms=d.duration_ms,
                shot_size=d.shot_size,
                camera_motion=d.camera_motion,
                visual_desc=d.visual_desc,
                narration_text=d.narration_text,
                bible_asset_ids=bound,
                model_prompts={},
            )
            spec.model_prompts = compile_model_dialect_prompts(
                spec,
                bible_assets_by_id=bible_map,
                aspect_ratio=project.aspect_ratio,
            )
            specs.append(spec)
            cursor += d.duration_ms

    fix_log: list[str] = []
    if auto_fix:
        specs, fix_log = auto_fix_shots(
            specs,
            blueprint_type=project.blueprint_type,
            target_duration_ms=project.target_duration_ms,
            bible_assets_by_id=bible_map,
            aspect_ratio=project.aspect_ratio,
        )

    saved, report = _persist_shots_and_lint(
        db,
        project=project,
        plan_version=plan_version,
        specs=specs,
        bible_map=bible_map,
    )
    return saved, report, fix_log, ledgers


def load_plan_shots_as_specs(db: Session, plan_version_id: str) -> list[ShotSpecInput]:
    rows = (
        db.execute(select(Shot).where(Shot.plan_version_id == plan_version_id).order_by(Shot.order_index.asc()))
        .scalars()
        .all()
    )
    specs: list[ShotSpecInput] = []
    for r in rows:
        try:
            b_ids = json.loads(r.bible_asset_ids_json or "[]")
        except Exception:
            b_ids = []
        try:
            m_prompts = json.loads(r.model_prompts_json or "{}")
        except Exception:
            m_prompts = {}
        specs.append(
            ShotSpecInput(
                id=r.id,
                order_index=r.order_index,
                beat_label=r.beat_label,
                start_ms=r.start_ms,
                duration_ms=r.duration_ms,
                shot_size=r.shot_size,
                camera_motion=r.camera_motion,
                visual_desc=r.visual_desc,
                narration_text=r.narration_text,
                bible_asset_ids=[str(x) for x in b_ids] if isinstance(b_ids, list) else [],
                model_prompts={str(k): str(v) for k, v in m_prompts.items()} if isinstance(m_prompts, dict) else {},
            )
        )
    return specs


def autofix_persisted_plan_shots(
    db: Session,
    *,
    project: Project,
    plan_version: PlanVersion,
) -> tuple[list[Shot], ShootabilityLintReport, list[str]]:
    bible_map = _load_project_bible_map(db, project)
    specs = load_plan_shots_as_specs(db, plan_version.id)
    if not specs:
        raise ConflictError("当前策划版本尚未生成分镜，请先执行「视觉导演编译分镜」。")
    fixed_specs, fix_log = auto_fix_shots(
        specs,
        blueprint_type=project.blueprint_type,
        target_duration_ms=project.target_duration_ms,
        bible_assets_by_id=bible_map,
        aspect_ratio=project.aspect_ratio,
    )
    saved, report = _persist_shots_and_lint(
        db,
        project=project,
        plan_version=plan_version,
        specs=fixed_specs,
        bible_map=bible_map,
    )
    return saved, report, fix_log
