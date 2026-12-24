from __future__ import annotations

import asyncio
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ad_law_radar import scan_ad_law
from app.core.budget import BudgetReservationRegistry, assert_within_budget_cap
from app.core.config import Settings
from app.core.creative_experts import _load_project_bible_map
from app.core.database import DatabaseManager
from app.core.errors import ConflictError, NotFoundError
from app.core.media_probe import find_media_binary, probe_media_file
from app.core.shootability_linter import (
    ShotSpecInput,
    auto_fix_shots,
    compile_model_dialect_prompts,
    run_shootability_linter,
)
from app.core.visual_indexer import (
    MediaVisualIndexItem,
    index_media_assets_v3,
    list_project_media_for_indexing,
    read_cached_visual_index,
)
from app.models.domain import MediaFile, PlanVersion, Project, Shot, ShotTake, utc_now_iso
from app.providers.billing import BillableProviderGateway

ShotSourceMode = Literal[
    "real_video_clip",
    "i2v_from_photo",
    "ai_creative_t2v",
    "photo_cinema_motion",
]

HybridMixStyle = Literal[
    "balanced_hybrid",
    "real_footage_first",
    "ai_cinema_heavy",
]

SOURCE_MODE_META: dict[ShotSourceMode, dict[str, str]] = {
    "real_video_clip": {
        "label": "原片高光实剪",
        "badge": "实拍视频",
        "cost_hint": "¥0.00（本机 FFmpeg 精准裁切）",
    },
    "i2v_from_photo": {
        "label": "实拍图 → AI 图生视频",
        "badge": "图生视频 I2V",
        "cost_hint": "按云端视频模型秒数计费（未配 Key 时降级 4080 电影虚摄）",
    },
    "ai_creative_t2v": {
        "label": "AI 创意纯生成大片",
        "badge": "AI 创意生成",
        "cost_hint": "支持云端 T2V 或「云端文生创意图 + 4080 运镜」省钱模式",
    },
    "photo_cinema_motion": {
        "label": "实拍图 4080 电影虚摄",
        "badge": "4080 虚摄",
        "cost_hint": "¥0.00（本机 6 种电影虚拟摄影机，主体 100% 零漂移）",
    },
}

CINEMA_MOTIONS = ["推近特写", "缓拉全景", "环绕运镜", "水平横摇", "微距慢动作", "升格纵移"]

ProgressCallback = Callable[[int, str, dict[str, Any] | None], None]
CancelCheckCallback = Callable[[], None]


class HybridShotDraftLLM(BaseModel):
    beat_label: str = Field(..., min_length=1, max_length=60)
    duration_ms: int = Field(..., ge=1800, le=5000)
    shot_size: str = Field(default="中景", max_length=30)
    camera_motion: str = Field(default="缓慢推进", max_length=40)
    source_mode: ShotSourceMode = "photo_cinema_motion"
    source_media_id: str | None = None
    trim_in_ms: int | None = Field(default=None, ge=0)
    trim_out_ms: int | None = Field(default=None, ge=500)
    visual_desc: str = Field(..., min_length=6, max_length=600)
    narration_text: str = Field(default="", max_length=240)
    creative_rationale: str = Field(default="强化商业视觉节奏与主体表达", max_length=240)
    ai_generation_prompt: str = Field(default="", max_length=800)


class HybridDirectorLLMOutput(BaseModel):
    concept_title: str = Field(..., min_length=2, max_length=100)
    creative_hook: str = Field(..., min_length=6, max_length=260)
    narrative_structure: str = Field(..., min_length=8, max_length=400)
    visual_style_guide: str = Field(..., min_length=6, max_length=300)
    shots: list[HybridShotDraftLLM] = Field(..., min_length=3, max_length=30)


def _extract_aivs3_meta(shot: Shot) -> dict[str, Any]:
    try:
        mp = json.loads(shot.model_prompts_json or "{}")
        if isinstance(mp, dict) and isinstance(mp.get("_aivs3"), dict):
            return dict(mp["_aivs3"])
    except Exception:
        pass
    return {}


def _write_aivs3_meta(shot: Shot, meta: dict[str, Any]) -> None:
    try:
        mp = json.loads(shot.model_prompts_json or "{}")
        if not isinstance(mp, dict):
            mp = {}
    except Exception:
        mp = {}
    mp["_aivs3"] = meta
    shot.model_prompts_json = json.dumps(mp, ensure_ascii=False)


def _estimate_hybrid_plan_cost(
    shots: list[dict[str, Any]],
    *,
    video_is_mock: bool,
    image_is_mock: bool,
    video_unit_cny_per_sec: float = 0.55,
    image_unit_cny: float = 0.22,
    prefer_t2i_plus_motion: bool = True,
) -> dict[str, Any]:
    counts: dict[str, int] = {
        "real_video_clip": 0,
        "i2v_from_photo": 0,
        "ai_creative_t2v": 0,
        "photo_cinema_motion": 0,
    }
    est_cny = 0.0
    for s in shots:
        mode = str(s.get("source_mode") or "photo_cinema_motion")
        if mode not in counts:
            mode = "photo_cinema_motion"
        counts[mode] += 1
        dur_s = max(1.5, float(s.get("duration_ms") or 3000) / 1000.0)
        if mode == "i2v_from_photo" and not video_is_mock:
            est_cny += dur_s * video_unit_cny_per_sec
        elif mode == "ai_creative_t2v":
            if prefer_t2i_plus_motion and not image_is_mock:
                est_cny += image_unit_cny
            elif not video_is_mock:
                est_cny += dur_s * video_unit_cny_per_sec
            elif not image_is_mock:
                est_cny += image_unit_cny
    return {
        "counts_by_source": counts,
        "estimated_cloud_cost_cny": round(est_cny, 2),
        "zero_cost_shots": counts["real_video_clip"] + counts["photo_cinema_motion"],
        "ai_generated_shots": counts["i2v_from_photo"] + counts["ai_creative_t2v"],
    }


def _build_deterministic_hybrid_plan(
    *,
    project: Project,
    creative_prompt: str,
    indexed_assets: list[MediaVisualIndexItem],
    mix_style: HybridMixStyle,
    target_duration_ms: int,
) -> HybridDirectorLLMOutput:
    """
    离线高保真四源创意混剪编排器（在未填 LLM Key 或降级时提供真实可用的多源混剪结构，
    严格区分原片实剪 / 实拍图 I2V / AI 创意特效空镜 / 4080 电影虚摄）。
    """
    videos = [a for a in indexed_assets if a.media_kind == "video"]
    images = [a for a in indexed_assets if a.media_kind == "image"]
    target_shots = max(5, min(20, int(round(target_duration_ms / 3400.0))))
    avg_dur = max(2400, min(4500, int(round(target_duration_ms / target_shots))))
    hook_hint = creative_prompt.strip()[:80] if creative_prompt.strip() else f"{project.title}高定商业视觉体验"

    shots: list[HybridShotDraftLLM] = []
    img_idx = 0
    vid_idx = 0

    for i in range(target_shots):
        is_first = i == 0
        is_last = i == target_shots - 1
        dur = avg_dur if not is_last else max(2600, target_duration_ms - avg_dur * (target_shots - 1))
        dur = max(2000, min(4800, dur))
        motion = CINEMA_MOTIONS[i % len(CINEMA_MOTIONS)]

        # 依据混剪策略决定每个镜头的真实来源模式
        source_mode: ShotSourceMode
        chosen_media: MediaVisualIndexItem | None = None
        trim_in: int | None = None
        trim_out: int | None = None

        if is_first:
            if mix_style == "ai_cinema_heavy" or (not videos and not images):
                source_mode = "ai_creative_t2v"
            elif videos:
                source_mode = "real_video_clip"
                chosen_media = videos[vid_idx % len(videos)]
                vid_idx += 1
            elif images:
                source_mode = "i2v_from_photo"
                chosen_media = images[img_idx % len(images)]
                img_idx += 1
            else:
                source_mode = "ai_creative_t2v"
        elif is_last:
            # 品牌落版：优先用实拍图 4080 零漂移电影虚摄保字保商标
            if images:
                pack_img = next((x for x in images if x.recommended_role == "packshot_end"), images[-1])
                source_mode = "photo_cinema_motion"
                chosen_media = pack_img
            else:
                source_mode = "ai_creative_t2v"
        else:
            if mix_style == "real_footage_first":
                if videos and i % 2 == 1:
                    source_mode = "real_video_clip"
                    chosen_media = videos[vid_idx % len(videos)]
                    vid_idx += 1
                elif images and i % 4 != 3:
                    source_mode = "photo_cinema_motion"
                    chosen_media = images[img_idx % len(images)]
                    img_idx += 1
                else:
                    source_mode = "ai_creative_t2v"
            elif mix_style == "ai_cinema_heavy":
                if i % 3 == 0:
                    source_mode = "ai_creative_t2v"
                elif images and i % 3 == 1:
                    source_mode = "i2v_from_photo"
                    chosen_media = images[img_idx % len(images)]
                    img_idx += 1
                elif videos:
                    source_mode = "real_video_clip"
                    chosen_media = videos[vid_idx % len(videos)]
                    vid_idx += 1
                else:
                    source_mode = "ai_creative_t2v"
            else:
                # balanced_hybrid：原片实剪 + 实拍图 I2V + AI 创意特效镜 + 4080 稳健虚摄四源黄金交错
                slot_cycle = i % 4
                if slot_cycle == 1 and videos:
                    source_mode = "real_video_clip"
                    chosen_media = videos[vid_idx % len(videos)]
                    vid_idx += 1
                elif slot_cycle == 2 and images:
                    source_mode = "i2v_from_photo"
                    chosen_media = images[img_idx % len(images)]
                    img_idx += 1
                elif slot_cycle == 3:
                    source_mode = "ai_creative_t2v"
                elif images:
                    source_mode = "photo_cinema_motion"
                    chosen_media = images[img_idx % len(images)]
                    img_idx += 1
                else:
                    source_mode = "ai_creative_t2v"

        if source_mode == "real_video_clip" and chosen_media is not None:
            segs = chosen_media.highlight_segments
            if segs:
                seg = segs[(i // 2) % len(segs)]
                trim_in = seg.start_ms
                trim_out = min(chosen_media.duration_ms or (seg.start_ms + dur), seg.start_ms + dur)
            else:
                trim_in = 0
                trim_out = min(chosen_media.duration_ms or dur, dur)

        if source_mode == "real_video_clip" and chosen_media:
            beat = "实拍高光钩子" if is_first else f"实拍动感实剪 #{i + 1}"
            v_desc = f"精准截取原片「{chosen_media.original_name}」高光片段（{(trim_in or 0) / 1000:.1f}s-{(trim_out or dur) / 1000:.1f}s）：{chosen_media.scene_summary}"
            narration = f"真实镜头直击现场，感受{project.title}的非凡张力。"
            rationale = "直接使用真实原片高光段，零 AI 失真、零云端算力费，建立强烈可信度。"
            ai_prompt = f"Real footage highlight clip from {chosen_media.original_name}, cinematic color grading"
        elif source_mode == "i2v_from_photo" and chosen_media:
            beat = "核心主体唤醒" if is_first else f"实拍图 AI 动态化 #{i + 1}"
            v_desc = f"以实拍图「{chosen_media.original_name}」为首帧锚定，{motion}展现真实细节动态与电影光影流动，紧扣创意：{hook_hint}"
            narration = f"每一处细节都经得起特写凝视，质感在光影间跃然眼前。"
            rationale = "锁定用户实拍原图作为首帧，由云端 I2V 注入真实物理微动态，兼顾保真与冲击力。"
            ai_prompt = (
                f"Cinematic commercial video anchored strictly on the reference photo ({chosen_media.scene_summary}), "
                f"smooth {motion} camera movement, moody rim lighting, realistic depth of field, 4K film grain, theme: {hook_hint}"
            )
        elif source_mode == "ai_creative_t2v":
            beat = "电影感创意开场" if is_first else f"AI 创意特效转场 #{i + 1}"
            v_desc = f"AI 原创商业特效镜头：围绕「{hook_hint}」生成超现实微距粒子光影与电影慢动作转场，突破实拍物理限制。"
            narration = f"当灵感破界而出，重新定义{project.title}的高阶体验。"
            rationale = "素材库无法实拍的高概念视觉奇观，由 AI 创意生成补齐 4A 广告片质感。"
            ai_prompt = (
                f"Ultra-cinematic luxury commercial hero shot, {hook_hint}, dramatic obsidian and warm gold rim lighting, "
                f"slow-motion macro particles, anamorphic lens flare, smooth {motion}, 8K photorealistic commercial film"
            )
        else:
            beat = "品牌定版收尾" if is_last else f"实拍精修虚摄 #{i + 1}"
            ref_name = chosen_media.original_name if chosen_media else project.title
            v_desc = f"基于实拍图「{ref_name}」通过本机 4080 电影虚拟摄影机执行{motion}，画面 100% 稳定清晰，无文字畸变。"
            narration = f"{project.title}，期待你的亲临见证。" if is_last else f"空间、工艺与格调在此融合，呈现恰到好处的专业标准。"
            rationale = "采用本机 4080 电影虚摄（¥0 云费），确保主体/品牌标识 100% 零漂移且节省预算。"
            ai_prompt = f"Local RTX 4080 cinema virtual camera {motion} on {ref_name}"

        shots.append(
            HybridShotDraftLLM(
                beat_label=beat,
                duration_ms=dur,
                shot_size="特写" if source_mode == "ai_creative_t2v" else ("全景" if is_last else "中景"),
                camera_motion="原片实拍动感" if source_mode == "real_video_clip" else motion,
                source_mode=source_mode,
                source_media_id=chosen_media.media_id if chosen_media else None,
                trim_in_ms=trim_in,
                trim_out_ms=trim_out,
                visual_desc=v_desc,
                narration_text=narration,
                creative_rationale=rationale,
                ai_generation_prompt=ai_prompt,
            )
        )

    return HybridDirectorLLMOutput(
        concept_title=f"《{project.title}》3.0 多模态创意混剪版",
        creative_hook=f"前 3 秒融合「{hook_hint}」高冲击开场与真实实拍现场，迅速打破常规幻灯片观感。",
        narrative_structure="开场强钩子抓停 → 实拍原片建立信任 → 实拍图 I2V 放大主体质感 → AI 创意特效拉高情绪峰值 → 4080 稳健虚摄品牌定版。",
        visual_style_guide="黑金电影感高对比光影，冷暖层次分明，节奏张弛有度，确保实拍与 AI 镜头色彩与运镜无缝融合。",
        shots=shots,
    )


async def generate_hybrid_creative_plan(
    db: Session,
    *,
    project: Project,
    gateway: BillableProviderGateway,
    settings: Settings,
    creative_prompt: str,
    media_ids: list[str] | None = None,
    mix_style: HybridMixStyle = "balanced_hybrid",
    target_duration_sec: int | None = None,
    auto_index_missing: bool = True,
) -> dict[str, Any]:
    """
    AIVS 3.0 第二层：创意混剪总导演大脑。
    读取「创意提示词 + 已索引实拍图 + 已索引原片视频」，由聚合站 LLM 编排四源混剪分镜，
    自动通过广告法扫描 + 10 条可拍性 Linter，直接落盘为项目最新 PlanVersion + Shot 列表。
    """
    media_rows = list_project_media_for_indexing(db, media_ids)
    indexed_assets: list[MediaVisualIndexItem] = []
    missing_ids: list[str] = []
    for mf in media_rows:
        cached = read_cached_visual_index(mf)
        if cached:
            indexed_assets.append(cached)
        else:
            missing_ids.append(mf.id)

    if missing_ids and auto_index_missing:
        idx_res = await index_media_assets_v3(
            db,
            project=project,
            gateway=gateway,
            settings=settings,
            media_ids=missing_ids,
            creative_context=creative_prompt,
            force_reindex=False,
        )
        for item_raw in idx_res["items"]:
            indexed_assets.append(MediaVisualIndexItem.model_validate(item_raw))

    target_dur_ms = int(target_duration_sec * 1000) if target_duration_sec else int(project.target_duration_ms or 30_000)
    target_dur_ms = max(10_000, min(180_000, target_dur_ms))
    if target_duration_sec and project.target_duration_ms != target_dur_ms:
        project.target_duration_ms = target_dur_ms
        db.add(project)

    bible_map = _load_project_bible_map(db, project)
    valid_media_map = {a.media_id: a for a in indexed_assets}

    mix_instruction = {
        "balanced_hybrid": "平衡四源混剪：优先让实拍原片负责真实动感(real_video_clip)，核心产品/人物照片走图生视频(i2v_from_photo)，穿插 20%-35% AI 创意高概念特效镜(ai_creative_t2v)制造惊喜，门头/尾版走 4080 虚摄(photo_cinema_motion)防漂移。",
        "real_footage_first": "实拍优先省成本：70% 以上镜头使用原片实剪(real_video_clip)与实拍图 4080 电影虚摄(photo_cinema_motion)，仅在开场或高潮放 1~3 个 AI 创意点睛镜头(ai_creative_t2v/i2v_from_photo)。",
        "ai_cinema_heavy": "AI 创意大片为主：大量运用 AI 创意纯生成镜头(ai_creative_t2v)与实拍图图生视频(i2v_from_photo)打造 4A 级视觉奇观，关键真实场景穿插实拍原片/锚图保真。",
    }[mix_style]

    asset_catalog_lines = []
    for a in indexed_assets[:24]:
        if a.media_kind == "video":
            segs_txt = "; ".join(f"{s.start_ms}-{s.end_ms}ms({s.reason})" for s in a.highlight_segments)
            asset_catalog_lines.append(
                f"- [视频原片] media_id={a.media_id} | 文件={a.original_name} | 时长={a.duration_ms}ms | "
                f"评分={a.hero_score}/10 | 画面={a.scene_summary} | 推荐高光段=[{segs_txt}]"
            )
        else:
            asset_catalog_lines.append(
                f"- [实拍图片] media_id={a.media_id} | 文件={a.original_name} | 角色={a.recommended_role} | "
                f"评分={a.hero_score}/10 | 画面={a.scene_summary}"
            )

    bible_lines = [
        f"- 圣经[{b['asset_type']}] {b['name']}: {b['canonical_prompt'][:120]}"
        for b in bible_map.values()
    ]

    est_shots = max(5, min(20, int(round(target_dur_ms / 3500.0))))
    prompt = (
        f"你是 AIVS 3.0 顶级商业广告创意总监。请综合「用户创意提示词 + 实拍素材库 + 原片视频库」，创作一部总时长约 {target_dur_ms // 1000} 秒（约 {est_shots} 个原子镜头，每镜严格 2000~4800ms）的有创意、有情绪起伏的商业广告分镜方案。\n\n"
        f"【项目规格】\n"
        f"- 项目：{project.title} | 画幅：{project.aspect_ratio} | 平台：{project.target_platform} | 简报：{project.brief_text}\n"
        f"- 用户核心创意指令：{creative_prompt or '请基于素材主动构思有反差感与电影级质感的商业广告大片'}\n"
        f"- 混剪策略：{mix_instruction}\n\n"
        f"【已锁定圣经资产】\n{chr(10).join(bible_lines) if bible_lines else '无'}\n\n"
        f"【已视觉理解的可用实拍素材库】\n{chr(10).join(asset_catalog_lines) if asset_catalog_lines else '当前无实拍素材，请全部采用 ai_creative_t2v 纯创意生成'}\n\n"
        "【硬性导演规则】\n"
        "1. 严禁把广告做成机械幻灯片轮播！必须有 3 秒强钩子、叙事递进、视听高潮与克制高级的品牌落版。\n"
        "2. 每镜必须指定 source_mode：real_video_clip / i2v_from_photo / ai_creative_t2v / photo_cinema_motion。\n"
        "3. 当 source_mode=real_video_clip 时，source_media_id 必须从上方 [视频原片] 中挑选，并给出合理的 trim_in_ms 与 trim_out_ms。\n"
        "4. 当 source_mode=i2v_from_photo 或 photo_cinema_motion 时，source_media_id 必须从上方 [实拍图片] 中挑选。\n"
        "5. 当 source_mode=ai_creative_t2v 时，source_media_id 设为 null，并在 ai_generation_prompt 中写出电影级英文/中英混合文生图/视频提示词（含景别、光影、质感、运镜）。\n"
        "6. 口播 narration_text 必须严格避开《广告法》极限词（第一/最好/唯一/顶级/国家级等），每镜约 8~24 字匹配镜头时长。"
    )

    llm_adapter = gateway.registry.get_llm()
    ledgers = []
    if llm_adapter.is_mock:
        plan_out = _build_deterministic_hybrid_plan(
            project=project,
            creative_prompt=creative_prompt,
            indexed_assets=indexed_assets,
            mix_style=mix_style,
            target_duration_ms=target_dur_ms,
        )
    else:
        plan_out, ledgers = await gateway.invoke_llm_structured(
            db,
            project_id=project.id,
            stage="SCRIPT_APPROVED",
            prompt=prompt,
            response_schema=HybridDirectorLLMOutput,
            system_prompt="你是 4A 顶级商业广告创意总监兼电影剪辑指导，擅长将实拍原片、实拍照片与 AI 原创视觉混剪成爆款大片。",
            model_tier="pro",
        )

    # 校验并纠偏模型返回的 media_id 与来源模式合法性，杜绝幻觉引用
    sanitized_shots: list[HybridShotDraftLLM] = []
    images_only = [a for a in indexed_assets if a.media_kind == "image"]
    videos_only = [a for a in indexed_assets if a.media_kind == "video"]
    for idx, sh in enumerate(plan_out.shots):
        mode = sh.source_mode
        mid = sh.source_media_id if sh.source_media_id in valid_media_map else None
        trim_in = sh.trim_in_ms
        trim_out = sh.trim_out_ms

        if mode == "real_video_clip":
            if mid and valid_media_map[mid].media_kind != "video":
                mid = None
            if not mid:
                if videos_only:
                    mid = videos_only[idx % len(videos_only)].media_id
                else:
                    mode = "ai_creative_t2v"
            if mode == "real_video_clip" and mid:
                vm = valid_media_map[mid]
                vdur = max(2000, int(vm.duration_ms or 5000))
                st = max(0, min(int(trim_in or 0), max(0, vdur - 1500)))
                ed = min(vdur, max(st + 1500, int(trim_out or (st + sh.duration_ms))))
                trim_in, trim_out = st, ed

        if mode in ("i2v_from_photo", "photo_cinema_motion"):
            if mid and valid_media_map[mid].media_kind != "image":
                mid = None
            if not mid:
                if images_only:
                    mid = images_only[idx % len(images_only)].media_id
                else:
                    mode = "ai_creative_t2v"

        if mode == "ai_creative_t2v":
            mid = None
            trim_in = None
            trim_out = None

        sanitized_shots.append(
            sh.model_copy(
                update={
                    "source_mode": mode,
                    "source_media_id": mid,
                    "trim_in_ms": trim_in,
                    "trim_out_ms": trim_out,
                    "duration_ms": max(2000, min(5000, int(sh.duration_ms))),
                }
            )
        )

    # 拼装完整口播脚本 + 广告法扫描 + 创建新不可变 PlanVersion
    script_lines = [f"【{plan_out.concept_title}】", f"创意钩子：{plan_out.creative_hook}", ""]
    for idx, sh in enumerate(sanitized_shots):
        tag = SOURCE_MODE_META[sh.source_mode]["badge"]
        script_lines.append(
            f"镜 #{idx + 1} [{tag} · {sh.beat_label} · {sh.duration_ms / 1000:.1f}s]\n"
            f"画面：{sh.visual_desc}\n"
            f"口播：{sh.narration_text or '（纯视觉音乐过渡）'}"
        )
    script_text = "\n".join(script_lines)
    ad_warnings = scan_ad_law(script_text)

    max_ver = (
        db.execute(select(func.coalesce(func.max(PlanVersion.version_no), 0)).where(PlanVersion.project_id == project.id))
        .scalar_one()
    )
    direction_payload = [
        {
            "direction_index": 0,
            "style_tag": f"AIVS 3.0 · {mix_style}",
            "title": plan_out.concept_title,
            "hook_3s": plan_out.creative_hook,
            "narrative_arc": plan_out.narrative_structure,
            "visual_tone": plan_out.visual_style_guide,
            "cta_line": sanitized_shots[-1].narration_text or project.title,
        }
    ]
    pv = PlanVersion(
        project_id=project.id,
        version_no=int(max_ver) + 1,
        direction_index=0,
        directions_json=json.dumps(direction_payload, ensure_ascii=False),
        script_text=script_text,
        ad_law_warnings_json=json.dumps([w.model_dump() for w in ad_warnings], ensure_ascii=False),
        created_by=f"aivs3_director ({llm_adapter.provider_name}/{llm_adapter.model_name})",
        created_at=utc_now_iso(),
    )
    db.add(pv)
    db.flush()

    # 跑 10 条可拍性 Linter 自动合规化，并保留每个镜头的 AIVS 3.0 四源元数据
    bible_ids = list(bible_map.keys())
    specs = [
        ShotSpecInput(
            order_index=i,
            beat_label=s.beat_label,
            start_ms=0,
            duration_ms=s.duration_ms,
            shot_size=s.shot_size,
            camera_motion=s.camera_motion,
            visual_desc=s.visual_desc,
            narration_text=s.narration_text,
            bible_asset_ids=bible_ids[:2],
        )
        for i, s in enumerate(sanitized_shots)
    ]
    fixed_specs, fix_actions = auto_fix_shots(
        specs,
        target_duration_ms=target_dur_ms,
        blueprint_type=project.blueprint_type,
        bible_assets_by_id=bible_map,
        aspect_ratio=project.aspect_ratio,
    )
    lint_report = run_shootability_linter(
        fixed_specs,
        target_duration_ms=target_dur_ms,
        blueprint_type=project.blueprint_type,
        bible_assets_by_id=bible_map,
    )

    cursor_ms = 0
    persisted_shots: list[dict[str, Any]] = []
    for idx, sp in enumerate(fixed_specs):
        origin = sanitized_shots[min(idx, len(sanitized_shots) - 1)]
        dialects = compile_model_dialect_prompts(sp, bible_assets_by_id=bible_map, aspect_ratio=project.aspect_ratio)
        if origin.ai_generation_prompt:
            dialects["kling"] = origin.ai_generation_prompt
            dialects["seedance"] = origin.ai_generation_prompt
            dialects["veo"] = origin.ai_generation_prompt
            dialects["flux"] = origin.ai_generation_prompt

        aivs3_meta = {
            "source_mode": origin.source_mode,
            "source_media_id": origin.source_media_id,
            "trim_in_ms": origin.trim_in_ms,
            "trim_out_ms": origin.trim_out_ms,
            "creative_rationale": origin.creative_rationale,
            "ai_generation_prompt": origin.ai_generation_prompt or dialects.get("seedance", sp.visual_desc),
            "mix_style": mix_style,
            "creative_prompt": creative_prompt,
        }
        dialects["_aivs3"] = aivs3_meta  # type: ignore[assignment]

        kf_id = origin.source_media_id if origin.source_mode in ("i2v_from_photo", "photo_cinema_motion") else None
        shot_row = Shot(
            plan_version_id=pv.id,
            order_index=idx,
            beat_label=sp.beat_label,
            start_ms=cursor_ms,
            duration_ms=sp.duration_ms,
            shot_size=sp.shot_size,
            camera_motion=sp.camera_motion,
            visual_desc=sp.visual_desc,
            narration_text=sp.narration_text,
            bible_asset_ids_json=json.dumps(sp.bible_asset_ids, ensure_ascii=False),
            keyframe_media_id=kf_id,
            model_prompts_json=json.dumps(dialects, ensure_ascii=False),
            lint_warnings_json=json.dumps(
                [iss.model_dump() for iss in lint_report.issues if iss.shot_index == idx],
                ensure_ascii=False,
            ),
            qc_status="pending",
        )
        db.add(shot_row)
        db.flush()
        cursor_ms += sp.duration_ms
        persisted_shots.append(
            _serialize_hybrid_shot(shot_row, valid_media_map=valid_media_map, latest_take=None)
        )

    project.active_plan_version_id = pv.id
    project.updated_at = utc_now_iso()
    db.add(project)
    db.commit()

    vid_adapter = gateway.registry.get_video()
    img_adapter = gateway.registry.get_image()
    cost_summary = _estimate_hybrid_plan_cost(
        persisted_shots,
        video_is_mock=vid_adapter.is_mock,
        image_is_mock=img_adapter.is_mock,
    )

    return {
        "project_id": project.id,
        "plan_version_id": pv.id,
        "version_no": pv.version_no,
        "concept_title": plan_out.concept_title,
        "creative_hook": plan_out.creative_hook,
        "narrative_structure": plan_out.narrative_structure,
        "visual_style_guide": plan_out.visual_style_guide,
        "mix_style": mix_style,
        "creative_prompt": creative_prompt,
        "llm_provider": llm_adapter.provider_name,
        "llm_model": llm_adapter.model_name,
        "llm_cost_cny": round(sum(float(r.amount_cny) for r in ledgers), 4),
        "ad_law_warning_count": len(ad_warnings),
        "lint_passed": lint_report.passed,
        "fix_actions": fix_actions,
        "cost_summary": cost_summary,
        "shots": persisted_shots,
    }


def _serialize_hybrid_shot(
    shot: Shot,
    *,
    valid_media_map: dict[str, MediaVisualIndexItem] | None = None,
    media_file_map: dict[str, MediaFile] | None = None,
    latest_take: ShotTake | None = None,
) -> dict[str, Any]:
    meta = _extract_aivs3_meta(shot)
    source_mode: ShotSourceMode = meta.get("source_mode") or (
        "photo_cinema_motion" if shot.keyframe_media_id else "ai_creative_t2v"
    )
    if source_mode not in SOURCE_MODE_META:
        source_mode = "photo_cinema_motion"
    src_mid = meta.get("source_media_id") or (
        shot.keyframe_media_id if source_mode in ("i2v_from_photo", "photo_cinema_motion") else None
    )
    src_name = None
    src_kind = None
    if src_mid and valid_media_map and src_mid in valid_media_map:
        src_name = valid_media_map[src_mid].original_name
        src_kind = valid_media_map[src_mid].media_kind
    elif src_mid and media_file_map and src_mid in media_file_map:
        mf = media_file_map[src_mid]
        src_name = mf.original_name
        src_kind = "video" if mf.mime_type.startswith("video/") else "image"

    return {
        "shot_id": shot.id,
        "order_index": shot.order_index,
        "beat_label": shot.beat_label,
        "start_ms": shot.start_ms,
        "duration_ms": shot.duration_ms,
        "shot_size": shot.shot_size,
        "camera_motion": shot.camera_motion,
        "visual_desc": shot.visual_desc,
        "narration_text": shot.narration_text,
        "source_mode": source_mode,
        "source_mode_label": SOURCE_MODE_META[source_mode]["label"],
        "source_mode_badge": SOURCE_MODE_META[source_mode]["badge"],
        "source_media_id": src_mid,
        "source_media_name": src_name,
        "source_media_kind": src_kind,
        "source_media_stream_url": f"/api/v1/media/{src_mid}/stream" if src_mid else None,
        "trim_in_ms": meta.get("trim_in_ms"),
        "trim_out_ms": meta.get("trim_out_ms"),
        "creative_rationale": meta.get("creative_rationale") or "",
        "ai_generation_prompt": meta.get("ai_generation_prompt") or shot.visual_desc,
        "selected_take_id": shot.selected_take_id,
        "selected_take_stream_url": (
            f"/api/v1/media/{latest_take.raw_media_id}/stream"
            if latest_take and latest_take.raw_media_id
            else None
        ),
        "selected_take_provider": latest_take.provider if latest_take else None,
        "selected_take_model": latest_take.model_name if latest_take else None,
        "selected_take_cost_cny": round(float(latest_take.cost_cny), 4) if latest_take else 0.0,
    }


def get_hybrid_studio_overview(
    db: Session,
    *,
    project: Project,
    gateway: BillableProviderGateway,
) -> dict[str, Any]:
    """获取 AIVS 3.0 创意混剪导演台完整状态：已索引素材库、当前 4 源分镜表、云端通道就绪态与成本预估。"""
    media_rows = list_project_media_for_indexing(db)
    media_file_map = {m.id: m for m in media_rows}
    indexed_list: list[dict[str, Any]] = []
    unindexed_count = 0
    for mf in media_rows:
        cached = read_cached_visual_index(mf)
        if cached:
            d = cached.model_dump()
            d["stream_url"] = f"/api/v1/media/{mf.id}/stream"
            d["thumbnail_url"] = f"/api/v1/media/{mf.id}/thumbnail"
            indexed_list.append(d)
        else:
            unindexed_count += 1
            indexed_list.append(
                {
                    "media_id": mf.id,
                    "original_name": mf.original_name,
                    "media_kind": "video" if mf.mime_type.startswith("video/") else "image",
                    "scene_summary": "尚未执行 AI 视觉索引（点击上方一键看图/看视频建索引）",
                    "subjects": [],
                    "shot_size": "未分析",
                    "emotional_tone": "待识别",
                    "hero_score": 0,
                    "recommended_role": "environment_broll",
                    "suggested_camera_motion": "缓慢推进",
                    "duration_ms": mf.duration_ms,
                    "width": mf.width,
                    "height": mf.height,
                    "highlight_segments": [],
                    "engine_mode": "unindexed",
                    "stream_url": f"/api/v1/media/{mf.id}/stream",
                    "thumbnail_url": f"/api/v1/media/{mf.id}/thumbnail",
                }
            )

    pv: PlanVersion | None = None
    if project.active_plan_version_id:
        pv = db.get(PlanVersion, project.active_plan_version_id)
    if pv is None:
        pv = (
            db.execute(
                select(PlanVersion)
                .where(PlanVersion.project_id == project.id)
                .order_by(PlanVersion.version_no.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )

    shots_out: list[dict[str, Any]] = []
    concept_title = project.title
    creative_hook = ""
    narrative_structure = ""
    visual_style_guide = ""

    if pv is not None:
        try:
            dirs = json.loads(pv.directions_json or "[]")
            if isinstance(dirs, list) and dirs:
                d0 = dirs[0]
                concept_title = str(d0.get("title") or concept_title)
                creative_hook = str(d0.get("hook_3s") or "")
                narrative_structure = str(d0.get("narrative_arc") or "")
                visual_style_guide = str(d0.get("visual_tone") or "")
        except Exception:
            pass

        shot_rows = (
            db.execute(select(Shot).where(Shot.plan_version_id == pv.id).order_by(Shot.order_index.asc()))
            .scalars()
            .all()
        )
        sel_take_ids = [s.selected_take_id for s in shot_rows if s.selected_take_id]
        take_map: dict[str, ShotTake] = {}
        if sel_take_ids:
            for t in db.execute(select(ShotTake).where(ShotTake.id.in_(sel_take_ids))).scalars().all():
                take_map[t.id] = t
        # 补查引用到但不在前 40 里的媒体
        extra_mids = set()
        for s in shot_rows:
            m = _extract_aivs3_meta(s).get("source_media_id")
            if m and m not in media_file_map:
                extra_mids.add(m)
            if s.keyframe_media_id and s.keyframe_media_id not in media_file_map:
                extra_mids.add(s.keyframe_media_id)
        if extra_mids:
            for mf in db.execute(select(MediaFile).where(MediaFile.id.in_(extra_mids))).scalars().all():
                media_file_map[mf.id] = mf

        for s in shot_rows:
            lt = take_map.get(s.selected_take_id or "")
            shots_out.append(_serialize_hybrid_shot(s, media_file_map=media_file_map, latest_take=lt))

    llm_a = gateway.registry.get_llm()
    vis_a = gateway.registry.get_vision()
    img_a = gateway.registry.get_image()
    vid_a = gateway.registry.get_video()

    cost_summary = _estimate_hybrid_plan_cost(
        shots_out,
        video_is_mock=vid_a.is_mock,
        image_is_mock=img_a.is_mock,
    )

    return {
        "project_id": project.id,
        "project_title": project.title,
        "aspect_ratio": project.aspect_ratio,
        "target_duration_ms": project.target_duration_ms,
        "animatic_locked": bool(project.animatic_locked),
        "plan_version_id": pv.id if pv else None,
        "version_no": pv.version_no if pv else 0,
        "concept_title": concept_title,
        "creative_hook": creative_hook,
        "narrative_structure": narrative_structure,
        "visual_style_guide": visual_style_guide,
        "engine_readiness": {
            "llm": {"provider": llm_a.provider_name, "model": llm_a.model_name, "live": not llm_a.is_mock},
            "vision": {"provider": vis_a.provider_name, "model": vis_a.model_name, "live": not vis_a.is_mock},
            "image": {"provider": img_a.provider_name, "model": img_a.model_name, "live": not img_a.is_mock},
            "video": {"provider": vid_a.provider_name, "model": vid_a.model_name, "live": not vid_a.is_mock},
        },
        "media_pool": indexed_list,
        "unindexed_media_count": unindexed_count,
        "source_modes": [
            {"id": k, **v} for k, v in SOURCE_MODE_META.items()
        ],
        "cost_summary": cost_summary,
        "shots": shots_out,
    }


def patch_shot_hybrid_source(
    db: Session,
    *,
    project_id: str,
    shot_id: str,
    source_mode: ShotSourceMode | None = None,
    source_media_id: str | None = None,
    clear_source_media: bool = False,
    trim_in_ms: int | None = None,
    trim_out_ms: int | None = None,
    camera_motion: str | None = None,
    ai_generation_prompt: str | None = None,
    visual_desc: str | None = None,
    narration_text: str | None = None,
) -> Shot:
    shot = db.get(Shot, shot_id)
    if not shot:
        raise NotFoundError("原子镜头", shot_id)
    pv = db.get(PlanVersion, shot.plan_version_id)
    if not pv or pv.project_id != project_id:
        raise NotFoundError("原子镜头", shot_id)

    meta = _extract_aivs3_meta(shot)
    next_mode: ShotSourceMode = source_mode or meta.get("source_mode") or "photo_cinema_motion"
    meta["source_mode"] = next_mode

    if clear_source_media or next_mode == "ai_creative_t2v":
        meta["source_media_id"] = None
        meta["trim_in_ms"] = None
        meta["trim_out_ms"] = None
    elif source_media_id is not None:
        mf = db.get(MediaFile, source_media_id)
        if not mf:
            raise NotFoundError("媒体素材", source_media_id)
        if next_mode == "real_video_clip" and not mf.mime_type.startswith("video/"):
            raise ConflictError("「原片高光实剪」模式必须绑定视频素材（video/*）。")
        if next_mode in ("i2v_from_photo", "photo_cinema_motion") and not mf.mime_type.startswith("image/"):
            raise ConflictError("图生视频或电影虚摄模式必须绑定图片素材（image/*）。")
        meta["source_media_id"] = mf.id
        if next_mode in ("i2v_from_photo", "photo_cinema_motion"):
            shot.keyframe_media_id = mf.id

    if trim_in_ms is not None:
        meta["trim_in_ms"] = max(0, int(trim_in_ms))
    if trim_out_ms is not None:
        meta["trim_out_ms"] = max(int(meta.get("trim_in_ms") or 0) + 500, int(trim_out_ms))
    if ai_generation_prompt is not None:
        meta["ai_generation_prompt"] = ai_generation_prompt.strip()
    if camera_motion is not None and camera_motion.strip():
        shot.camera_motion = camera_motion.strip()
    if visual_desc is not None and visual_desc.strip():
        shot.visual_desc = visual_desc.strip()
    if narration_text is not None:
        shot.narration_text = narration_text.strip()

    _write_aivs3_meta(shot, meta)
    db.add(shot)
    db.commit()
    db.refresh(shot)
    return shot


# ============================================================================
# AIVS 3.0 第三层：四源混合镜头物理生产执行器（原片实剪 + I2V + AI 创意 + 4080 虚摄）
# ============================================================================
def _resolve_target_canvas(aspect_ratio: str) -> tuple[int, int]:
    ar = (aspect_ratio or "9:16").strip()
    if ar == "16:9":
        return 1280, 720
    if ar == "1:1":
        return 1080, 1080
    return 720, 1280


def _render_local_cinema_clip(
    *,
    out_path: Path,
    first_frame: Path | None,
    prompt: str,
    duration_s: float,
    width: int,
    height: int,
    settings: Settings,
) -> Path:
    """使用本机 RTX 4080 NVENC / x264 电影虚拟摄影机（6 种运镜 + 0-B-frame CFR）将图片或概念画布渲染为流畅 MP4。"""
    from PIL import Image, ImageDraw
    from app.core.cinema_camera import (
        compute_affine_matrix,
        detect_best_h264_encoder,
        extract_camera_motion_from_prompt,
        prepare_cinematic_source,
    )

    fps = 30
    safe_dur = max(1.5, min(10.0, float(duration_s)))
    n_frames = max(24, int(round(safe_dur * fps)))
    ss_w, ss_h = width * 2, height * 2
    motion_hint = extract_camera_motion_from_prompt(prompt)

    if first_frame is not None and first_frame.is_file():
        with Image.open(first_frame) as raw_f:
            im_first, cam_mode = prepare_cinematic_source(raw_f, motion=motion_hint, ss_w=ss_w, ss_h=ss_h)
    else:
        # 无实拍锚图时的黑金电影概念预览画布（供离线零成本全链路验证）
        canvas = Image.new("RGB", (width, height), (14, 16, 22))
        draw = ImageDraw.Draw(canvas)
        for y in range(0, height, 6):
            glow = int(18 + 26 * (1.0 - abs(y - height * 0.45) / max(1, height * 0.55)))
            draw.line([(0, y), (width, y)], fill=(glow, int(glow * 0.85), int(glow * 0.52)), width=6)
        cx, cy = width // 2, height // 2
        r = min(width, height) // 4
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(242, 201, 76), width=4)
        draw.ellipse([cx - r // 2, cy - r // 2, cx + r // 2, cy + r // 2], outline=(96, 165, 250), width=2)
        im_first, cam_mode = prepare_cinematic_source(canvas, motion=motion_hint, ss_w=ss_w, ss_h=ss_h)

    ffmpeg = find_media_binary("ffmpeg") or "ffmpeg"
    enc_name = detect_best_h264_encoder(ffmpeg)
    enc_args = (
        ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "20", "-bf", "0", "-g", str(fps)]
        if enc_name == "h264_nvenc"
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-bf", "0", "-g", str(fps)]
    )
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0",
        *enc_args,
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(out_path),
    ]
    src_w, src_h = im_first.size
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        denom = float(max(1, n_frames - 1))
        for fi in range(n_frames):
            t = fi / denom
            matrix = compute_affine_matrix(
                mode=cam_mode,
                src_w=src_w,
                src_h=src_h,
                out_w=width,
                out_h=height,
                t=t,
                variant_offset=0,
            )
            frame = im_first.transform((width, height), Image.Transform.AFFINE, matrix, resample=Image.Resampling.BICUBIC)
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        proc.wait(timeout=90)
    finally:
        if proc.poll() is None:
            proc.kill()
    if not out_path.is_file() or out_path.stat().st_size < 1024:
        raise RuntimeError("本地电影虚拟摄影机渲染失败")
    return out_path


def _cut_real_video_clip_ffmpeg(
    *,
    src_video: Path,
    out_mp4: Path,
    trim_in_ms: int,
    target_duration_ms: int,
    width: int,
    height: int,
    settings: Settings,
) -> Path:
    """
    从用户实拍原片视频精准裁切并统一为 0-B-frame 30fps CFR 标准镜头 MP4（¥0.00 云端费）：
    - 保留主体不畸变（先按目标画幅居中高质量填充裁切）
    - 若原片截取区间比目标镜头短，自动平滑微调播放速度对齐 target_duration_ms，零黑帧！
    """
    probe = probe_media_file(src_video, "video", settings)
    src_dur_ms = max(1000, int(probe.duration_ms or 5000))
    st_ms = max(0, min(trim_in_ms, max(0, src_dur_ms - 800)))
    avail_ms = max(800, src_dur_ms - st_ms)
    target_s = max(1.2, target_duration_ms / 1000.0)
    clip_s = min(target_s, avail_ms / 1000.0)

    # 若原片剩余片段比目标镜头略短，用 setpts 平滑减速对齐时长（上限 1.8x 慢放，极具电影感）
    pts_factor = 1.0
    if clip_s < target_s - 0.05:
        pts_factor = min(1.8, target_s / max(0.5, clip_s))

    vf_parts = [
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos",
        f"crop={width}:{height}",
        f"setpts={pts_factor:.4f}*(PTS-STARTPTS)",
        "fps=30",
        "format=yuv420p",
    ]
    vf = ",".join(vf_parts)

    cmd = [
        find_media_binary("ffmpeg") or "ffmpeg",
        "-y",
        "-ss",
        f"{st_ms / 1000.0:.3f}",
        "-t",
        f"{clip_s:.3f}",
        "-i",
        str(src_video),
        "-an",
        "-vf",
        vf,
        "-t",
        f"{target_s:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "19",
        "-bf",
        "0",
        "-g",
        "30",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=90)
    if proc.returncode != 0 or not out_mp4.is_file() or out_mp4.stat().st_size < 1024:
        raise RuntimeError(f"原片实剪 FFmpeg 失败：{proc.stderr[-300:]}")
    return out_mp4


def run_hybrid_production_pipeline(
    *,
    job_id: str,
    project_id: str,
    shot_ids: list[str] | None,
    prefer_t2i_plus_motion: bool,
    auto_lock_animatic: bool,
    db_manager: DatabaseManager,
    settings: Settings,
    provider_gateway: BillableProviderGateway,
    reservations: BudgetReservationRegistry,
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> dict[str, Any]:
    """
    AIVS 3.0 四源混合镜头一键生产流水线：
    - real_video_clip      → 本机 FFmpeg 精准原片实剪（¥0）
    - i2v_from_photo       → 聚合站/云端 I2V 图生视频（未配视频 Key 时诚实降级为 4080 电影虚摄）
    - ai_creative_t2v      → 聚合站云端文生创意图 + 4080 电影运镜（省钱高质）或直接云端 T2V 文生视频
    - photo_cinema_motion  → 本机 4080 6 种电影虚拟摄影机（¥0，主体 100% 零漂移）
    """
    def _emit(pct: int, msg: str, detail: dict[str, Any] | None = None) -> None:
        if check_cancelled:
            check_cancelled()
        if report_progress:
            report_progress(pct, msg, detail)

    with db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        if not project:
            raise NotFoundError("制片项目", project_id)
        if not project.animatic_locked:
            if auto_lock_animatic:
                project.animatic_locked = 1
                project.updated_at = utc_now_iso()
                db.add(project)
                db.commit()
            else:
                raise ConflictError("请先在 Step 4 锁定预演，或勾选「确认创意分镜并自动锁稿生产」。")

        pv_id = project.active_plan_version_id
        if not pv_id:
            raise ConflictError("项目尚未生成有效分镜版本，请先点击「生成 3.0 创意混剪分镜」。")
        q = select(Shot).where(Shot.plan_version_id == pv_id).order_by(Shot.order_index.asc())
        all_shots = list(db.execute(q).scalars().all())
        if shot_ids:
            target_shots = [s for s in all_shots if s.id in set(shot_ids)]
        else:
            target_shots = all_shots
        if not target_shots:
            raise NotFoundError("待生产镜头", ",".join(shot_ids or []))

        width, height = _resolve_target_canvas(project.aspect_ratio)
        shot_jobs = []
        for s in target_shots:
            meta = _extract_aivs3_meta(s)
            shot_jobs.append(
                {
                    "shot_id": s.id,
                    "order_index": s.order_index,
                    "duration_ms": s.duration_ms,
                    "camera_motion": s.camera_motion or "推近特写",
                    "visual_desc": s.visual_desc,
                    "source_mode": meta.get("source_mode") or ("photo_cinema_motion" if s.keyframe_media_id else "ai_creative_t2v"),
                    "source_media_id": meta.get("source_media_id") or s.keyframe_media_id,
                    "trim_in_ms": int(meta.get("trim_in_ms") or 0),
                    "ai_prompt": meta.get("ai_generation_prompt") or s.visual_desc,
                }
            )

    out_root = (settings.resolved_storage_dir / "renders" / "hybrid_v3" / project_id).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    _emit(5, f"启动 AIVS 3.0 四源混合镜头生产（共 {len(shot_jobs)} 个镜头）")

    async def _produce_all() -> list[dict[str, Any]]:
        produced: list[dict[str, Any]] = []
        total = len(shot_jobs)
        for idx, sj in enumerate(shot_jobs):
            pct = 8 + int((idx / max(1, total)) * 86)
            mode: ShotSourceMode = sj["source_mode"]
            shot_id = sj["shot_id"]
            dur_ms = int(sj["duration_ms"])
            dur_s = max(1.5, min(10.0, dur_ms / 1000.0))
            shot_dir = out_root / shot_id
            shot_dir.mkdir(parents=True, exist_ok=True)
            _emit(pct, f"正在生产镜 #{sj['order_index'] + 1}/{total} [{SOURCE_MODE_META.get(mode, {}).get('badge', mode)}]")

            with db_manager.session_factory() as db:
                project_row = db.get(Project, project_id)
                shot_row = db.get(Shot, shot_id)
                assert project_row is not None and shot_row is not None

                src_path: Path | None = None
                if sj["source_media_id"]:
                    src_mf = db.get(MediaFile, sj["source_media_id"])
                    if src_mf and Path(src_mf.abs_path).is_file():
                        src_path = Path(src_mf.abs_path)

                existing_max = (
                    db.execute(select(func.coalesce(func.max(ShotTake.take_no), 0)).where(ShotTake.shot_id == shot_id))
                    .scalar_one()
                )
                take_no = int(existing_max) + 1
                cost_cny = 0.0
                provider_used = "local_4080_hybrid"
                model_used = mode
                actual_engine = mode
                out_video_path: Path

                vid_adapter = provider_gateway.registry.get_video()
                img_adapter = provider_gateway.registry.get_image()

                if mode == "real_video_clip" and src_path is not None:
                    out_video_path = shot_dir / f"shot{sj['order_index'] + 1:02d}_realclip_t{take_no}.mp4"
                    await asyncio.to_thread(
                        _cut_real_video_clip_ffmpeg,
                        src_video=src_path,
                        out_mp4=out_video_path,
                        trim_in_ms=int(sj["trim_in_ms"]),
                        target_duration_ms=dur_ms,
                        width=width,
                        height=height,
                        settings=settings,
                    )
                    provider_used = "ffmpeg_real_clip"
                    model_used = "real-video-cut-v3"
                    actual_engine = "real_video_clip"

                elif mode == "i2v_from_photo" and not vid_adapter.is_mock:
                    est = float(vid_adapter.estimate_cost_cny(duration_s=dur_s, tier="draft_720p"))
                    if est > 0:
                        assert_within_budget_cap(db, project_row, est, reservation_registry=reservations)
                    prompt_with_motion = f"[camera_motion={sj['camera_motion']}] {sj['ai_prompt']}"
                    art, ledgers = await provider_gateway.invoke_video_generate(
                        db,
                        project_id=project_id,
                        stage="SHOT_PRODUCTION",
                        prompt=prompt_with_motion,
                        first_frame=src_path,
                        duration_s=dur_s,
                        tier="draft_720p",
                        output_dir=shot_dir,
                        job_id=job_id,
                    )
                    out_video_path = art.local_path
                    cost_cny = round(sum(float(r.amount_cny) for r in ledgers), 4)
                    provider_used = ledgers[0].provider if ledgers else vid_adapter.provider_name
                    model_used = ledgers[0].model_name if ledgers else vid_adapter.model_name
                    actual_engine = "cloud_i2v"

                elif mode == "ai_creative_t2v":
                    if prefer_t2i_plus_motion and not img_adapter.is_mock:
                        # 商业性价比最优路径：聚合站云端文生创意高清图（~¥0.20）+ 本机 4080 电影运镜（¥0）
                        est_img = float(img_adapter.estimate_cost_cny(1))
                        if est_img > 0:
                            assert_within_budget_cap(db, project_row, est_img, reservation_registry=reservations)
                        img_art, img_ledgers = await provider_gateway.invoke_image_generate(
                            db,
                            project_id=project_id,
                            stage="SHOT_PRODUCTION",
                            prompt=sj["ai_prompt"],
                            width=width,
                            height=height,
                            output_dir=shot_dir,
                            job_id=job_id,
                        )
                        cost_cny = round(sum(float(r.amount_cny) for r in img_ledgers), 4)
                        provider_used = img_ledgers[0].provider if img_ledgers else img_adapter.provider_name
                        model_used = f"{img_adapter.model_name}+4080-motion"
                        actual_engine = "cloud_t2i_plus_4080_motion"
                        out_video_path = shot_dir / f"shot{sj['order_index'] + 1:02d}_ait2i_t{take_no}.mp4"
                        await asyncio.to_thread(
                            _render_local_cinema_clip,
                            out_path=out_video_path,
                            first_frame=img_art.local_path,
                            prompt=f"[camera_motion={sj['camera_motion']}] {sj['ai_prompt']}",
                            duration_s=dur_s,
                            width=width,
                            height=height,
                            settings=settings,
                        )
                    elif not vid_adapter.is_mock:
                        est_v = float(vid_adapter.estimate_cost_cny(duration_s=dur_s, tier="draft_720p"))
                        if est_v > 0:
                            assert_within_budget_cap(db, project_row, est_v, reservation_registry=reservations)
                        art, ledgers = await provider_gateway.invoke_video_generate(
                            db,
                            project_id=project_id,
                            stage="SHOT_PRODUCTION",
                            prompt=f"[camera_motion={sj['camera_motion']}] {sj['ai_prompt']}",
                            first_frame=None,
                            duration_s=dur_s,
                            tier="draft_720p",
                            output_dir=shot_dir,
                            job_id=job_id,
                        )
                        out_video_path = art.local_path
                        cost_cny = round(sum(float(r.amount_cny) for r in ledgers), 4)
                        provider_used = ledgers[0].provider if ledgers else vid_adapter.provider_name
                        model_used = ledgers[0].model_name if ledgers else vid_adapter.model_name
                        actual_engine = "cloud_t2v"
                    else:
                        # 全本地零成本预演兜底
                        out_video_path = shot_dir / f"shot{sj['order_index'] + 1:02d}_local_creative_t{take_no}.mp4"
                        await asyncio.to_thread(
                            _render_local_cinema_clip,
                            out_path=out_video_path,
                            first_frame=src_path,
                            prompt=f"[camera_motion={sj['camera_motion']}] {sj['ai_prompt']}",
                            duration_s=dur_s,
                            width=width,
                            height=height,
                            settings=settings,
                        )
                        provider_used = "local_4080_cinema"
                        model_used = "local-creative-preview-v3"
                        actual_engine = "local_cinema_fallback"

                else:
                    # photo_cinema_motion 或未配云端视频 Key 时的 i2v_from_photo 4080 电影虚摄兜底
                    out_video_path = shot_dir / f"shot{sj['order_index'] + 1:02d}_cinema_t{take_no}.mp4"
                    await asyncio.to_thread(
                        _render_local_cinema_clip,
                        out_path=out_video_path,
                        first_frame=src_path,
                        prompt=f"[camera_motion={sj['camera_motion']}] {sj['visual_desc']}",
                        duration_s=dur_s,
                        width=width,
                        height=height,
                        settings=settings,
                    )
                    provider_used = "local_4080_cinema"
                    model_used = "virtual-cinema-cam-v3"
                    actual_engine = "photo_cinema_motion" if mode == "photo_cinema_motion" else "local_i2v_fallback"

                raw_bytes = out_video_path.read_bytes()
                sha = hashlib.sha256(raw_bytes).hexdigest()
                probe = probe_media_file(out_video_path, "video", settings)

                mf = MediaFile(
                    sha256=sha,
                    original_name=out_video_path.name,
                    storage_mode="generated",
                    abs_path=str(out_video_path.resolve()),
                    mime_type="video/mp4",
                    size_bytes=len(raw_bytes),
                    duration_ms=probe.duration_ms or dur_ms,
                    width=probe.width or width,
                    height=probe.height or height,
                    fps=probe.fps or 30.0,
                    license_status="owned",
                    license_holder=f"AIVS 3.0 四源混剪引擎 ({provider_used}/{model_used})",
                    metadata_json=json.dumps(
                        {
                            **probe.metadata,
                            "shot_id": shot_id,
                            "source_mode": mode,
                            "actual_engine": actual_engine,
                            "take_no": take_no,
                        },
                        ensure_ascii=False,
                    ),
                    created_at=utc_now_iso(),
                )
                db.add(mf)
                db.flush()

                # 将旧 Take 标为非选中，自动定稿当前最新混合生产 Take
                old_takes = db.execute(select(ShotTake).where(ShotTake.shot_id == shot_id)).scalars().all()
                for ot in old_takes:
                    ot.is_selected = 0
                    db.add(ot)

                take_row = ShotTake(
                    shot_id=shot_id,
                    take_no=take_no,
                    provider=provider_used,
                    model_name=model_used,
                    tier="draft_720p",
                    seed=None,
                    raw_media_id=mf.id,
                    consistency_score=0.96 if mode in ("real_video_clip", "photo_cinema_motion") else 0.91,
                    cost_cny=cost_cny,
                    is_selected=1,
                    is_wasted=0,
                    created_at=utc_now_iso(),
                )
                db.add(take_row)
                db.flush()
                shot_row.selected_take_id = take_row.id
                db.add(shot_row)
                db.commit()

                produced.append(
                    {
                        "shot_id": shot_id,
                        "order_index": sj["order_index"],
                        "source_mode": mode,
                        "actual_engine": actual_engine,
                        "take_id": take_row.id,
                        "media_id": mf.id,
                        "stream_url": f"/api/v1/media/{mf.id}/stream",
                        "provider": provider_used,
                        "model_name": model_used,
                        "cost_cny": cost_cny,
                        "duration_ms": mf.duration_ms,
                    }
                )
        return produced

    produced_items = asyncio.run(_produce_all())
    total_cost = round(sum(float(x["cost_cny"]) for x in produced_items), 4)
    _emit(99, f"AIVS 3.0 四源混合生产完成：{len(produced_items)} 镜全部定稿，总云端实耗 ¥{total_cost:.2f}")
    return {
        "project_id": project_id,
        "produced_count": len(produced_items),
        "total_cost_cny": total_cost,
        "items": produced_items,
    }
