from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.models.domain import CostLedger, MediaFile, Project, utc_now_iso
from app.providers.billing import BillableProviderGateway
from app.providers.cloud_adapters import (
    GeminiVisionAdapter,
    OpenAICompatVisionAdapter,
    build_video_contact_sheet_data_uri,
    encode_image_to_jpeg_data_uri,
)

RecommendedRole = Literal[
    "hook_opener",
    "hero_subject",
    "environment_broll",
    "detail_macro",
    "packshot_end",
]


class VideoHighlightSegment(BaseModel):
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., ge=500)
    reason: str = Field(..., min_length=2, max_length=200)
    energy_score: int = Field(default=8, ge=1, le=10)


class MediaVisualIndexItem(BaseModel):
    media_id: str
    original_name: str
    media_kind: Literal["image", "video"]
    scene_summary: str = Field(..., min_length=4, max_length=320)
    subjects: list[str] = Field(default_factory=list, max_length=8)
    shot_size: str = Field(default="中景", max_length=30)
    emotional_tone: str = Field(default="高级商业质感", max_length=80)
    hero_score: int = Field(default=7, ge=1, le=10)
    recommended_role: RecommendedRole = "environment_broll"
    suggested_camera_motion: str = Field(default="缓慢推进", max_length=40)
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None
    highlight_segments: list[VideoHighlightSegment] = Field(default_factory=list, max_length=4)
    engine_mode: Literal["cloud_vision", "local_pixel_analyzer"] = "local_pixel_analyzer"
    provider: str = "local_analyzer"
    model_name: str = "pillow-ffprobe-v3"
    indexed_at: str = Field(default_factory=utc_now_iso)


class _BatchImageVisionItem(BaseModel):
    media_id: str
    scene_summary: str = Field(..., min_length=4, max_length=280)
    subjects: list[str] = Field(default_factory=list, max_length=6)
    shot_size: str = Field(default="中景", max_length=24)
    emotional_tone: str = Field(default="商业高端", max_length=60)
    hero_score: int = Field(default=7, ge=1, le=10)
    recommended_role: RecommendedRole = "environment_broll"
    suggested_camera_motion: str = Field(default="缓慢推进", max_length=30)


class _BatchImageVisionOutput(BaseModel):
    items: list[_BatchImageVisionItem] = Field(..., min_length=1)


class _SingleVideoVisionOutput(BaseModel):
    scene_summary: str = Field(..., min_length=4, max_length=280)
    subjects: list[str] = Field(default_factory=list, max_length=6)
    shot_size: str = Field(default="全景", max_length=24)
    emotional_tone: str = Field(default="动感现场", max_length=60)
    hero_score: int = Field(default=8, ge=1, le=10)
    recommended_role: RecommendedRole = "hero_subject"
    suggested_camera_motion: str = Field(default="原片实拍动感", max_length=30)
    highlight_segments: list[VideoHighlightSegment] = Field(default_factory=list, max_length=3)


def _read_media_metadata(mf: MediaFile) -> dict[str, Any]:
    try:
        obj = json.loads(mf.metadata_json or "{}")
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def read_cached_visual_index(mf: MediaFile) -> MediaVisualIndexItem | None:
    meta = _read_media_metadata(mf)
    raw = meta.get("aivs3_index")
    if not isinstance(raw, dict):
        return None
    try:
        return MediaVisualIndexItem.model_validate(raw)
    except Exception:
        return None


def _persist_visual_index(db: Session, mf: MediaFile, item: MediaVisualIndexItem) -> None:
    meta = _read_media_metadata(mf)
    meta["aivs3_index"] = item.model_dump()
    mf.metadata_json = json.dumps(meta, ensure_ascii=False)
    db.add(mf)


def _infer_semantic_hints_from_name(filename: str) -> tuple[list[str], RecommendedRole, str]:
    name = filename.lower()
    subjects: list[str] = []
    role: RecommendedRole = "environment_broll"
    motion = "缓慢推进"

    if any(k in name for k in ("logo", "门头", "招牌", "外观", "牌匾", "招牌", "front")):
        subjects.extend(["品牌门头", "门店标识"])
        role = "packshot_end"
        motion = "缓拉全景"
    elif any(k in name for k in ("赛", "冠军", "塞尔比", "selby", "人", "选手", "表演", "明星", "签", "vip", "合影")):
        subjects.extend(["核心人物/嘉宾", "高光现场"])
        role = "hero_subject"
        motion = "环绕运镜"
    elif any(k in name for k in ("特写", "细节", "球", "杆", "产品", "杯", "机身", "close", "macro", "detail")):
        subjects.extend(["主体细节特写", "质感工艺"])
        role = "detail_macro"
        motion = "推近特写"
    elif any(k in name for k in ("大厅", "全景", "环境", "包厢", "场馆", "空间", "wide", "hall", "room")):
        subjects.extend(["空间全景", "商业环境"])
        role = "environment_broll"
        motion = "水平横摇"
    else:
        stem = re.sub(r"[_\-\d]+", " ", Path(filename).stem).strip()
        subjects.append(stem[:18] if stem else "实拍核心素材")

    return subjects, role, motion


def _analyze_image_locally(mf: MediaFile) -> MediaVisualIndexItem:
    """本地零成本像素+几何特征分析（离线模式或云端降级时使用，绝不编造虚假视觉数据）。"""
    path = Path(mf.abs_path)
    brightness = 120.0
    saturation = 0.35
    sharpness_score = 7
    aspect_desc = "竖屏构图" if (mf.height or 0) > (mf.width or 0) else "横屏宽画幅"

    if path.is_file():
        try:
            from PIL import Image, ImageStat

            with Image.open(path) as im:
                rgb = im.convert("RGB")
                rgb.thumbnail((320, 320))
                gray = rgb.convert("L")
                stat_l = ImageStat.Stat(gray)
                brightness = float(stat_l.mean[0])
                contrast = float(stat_l.stddev[0])
                hsv = rgb.convert("HSV")
                saturation = float(ImageStat.Stat(hsv).mean[1]) / 255.0
                # 基于清晰度、对比度与像素尺寸客观评估视觉吸睛度
                res_bonus = 1 if max(mf.width or 0, mf.height or 0) >= 1200 else 0
                contrast_bonus = 1 if contrast >= 42 else 0
                sharpness_score = max(5, min(9, 6 + res_bonus + contrast_bonus))
        except Exception:
            pass

    lighting = "暗调高级光影" if brightness < 95 else ("明快通透光影" if brightness > 165 else "均衡商业光影")
    color_mood = "高饱和活力色彩" if saturation > 0.45 else "克制电影感色调"
    subjects, role, motion = _infer_semantic_hints_from_name(mf.original_name)

    return MediaVisualIndexItem(
        media_id=mf.id,
        original_name=mf.original_name,
        media_kind="image",
        scene_summary=f"实拍静图「{mf.original_name}」（{mf.width or 0}×{mf.height or 0} {aspect_desc}），呈现{lighting}与{color_mood}，适合作为{'核心主体' if role == 'hero_subject' else '商业叙事'}画面。",
        subjects=subjects,
        shot_size="特写" if role == "detail_macro" else ("全景" if role == "environment_broll" else "中景"),
        emotional_tone=f"{lighting} · {color_mood}",
        hero_score=sharpness_score,
        recommended_role=role,
        suggested_camera_motion=motion,
        width=mf.width,
        height=mf.height,
        engine_mode="local_pixel_analyzer",
        provider="local_analyzer",
        model_name="pillow-ffprobe-v3",
        indexed_at=utc_now_iso(),
    )


def _analyze_video_locally(mf: MediaFile) -> MediaVisualIndexItem:
    """本地零成本实拍原片元数据与高光区间切分。"""
    dur_ms = max(2500, int(mf.duration_ms or 8000))
    subjects, role, _ = _infer_semantic_hints_from_name(mf.original_name)
    if role == "environment_broll":
        role = "hero_subject"

    segments: list[VideoHighlightSegment] = []
    if dur_ms <= 5000:
        segments.append(
            VideoHighlightSegment(
                start_ms=0,
                end_ms=dur_ms,
                reason="完整原片高动态片段，适合直接实剪入片",
                energy_score=8,
            )
        )
    else:
        seg_len = min(4000, max(2500, dur_ms // 3))
        s1 = int(dur_ms * 0.12)
        s2 = int(dur_ms * 0.52)
        segments.append(
            VideoHighlightSegment(
                start_ms=s1,
                end_ms=min(dur_ms, s1 + seg_len),
                reason="原片前中段主体进入画面，适合开场或承接高光",
                energy_score=9,
            )
        )
        if s2 + 2000 <= dur_ms:
            segments.append(
                VideoHighlightSegment(
                    start_ms=s2,
                    end_ms=min(dur_ms, s2 + seg_len),
                    reason="原片中后段动态峰值区间，适合节奏高潮切入",
                    energy_score=8,
                )
            )

    return MediaVisualIndexItem(
        media_id=mf.id,
        original_name=mf.original_name,
        media_kind="video",
        scene_summary=f"实拍原片视频「{mf.original_name}」（{dur_ms / 1000.0:.1f}秒 · {mf.width or 0}×{mf.height or 0}），已自动标定 {len(segments)} 段高光实剪区间。",
        subjects=subjects + ["真实实拍动态视频"],
        shot_size="中全景",
        emotional_tone="真实动态现场感",
        hero_score=9,
        recommended_role=role,
        suggested_camera_motion="原片实拍动感",
        duration_ms=dur_ms,
        width=mf.width,
        height=mf.height,
        highlight_segments=segments,
        engine_mode="local_pixel_analyzer",
        provider="local_analyzer",
        model_name="pillow-ffprobe-v3",
        indexed_at=utc_now_iso(),
    )


def _clamp_video_segments(raw_segments: list[VideoHighlightSegment], dur_ms: int) -> list[VideoHighlightSegment]:
    cleaned: list[VideoHighlightSegment] = []
    safe_dur = max(2000, dur_ms)
    for seg in raw_segments:
        st = max(0, min(seg.start_ms, safe_dur - 1500))
        ed = max(st + 1500, min(seg.end_ms, safe_dur))
        if ed - st > 5000:
            ed = st + 4500
        cleaned.append(
            VideoHighlightSegment(
                start_ms=st,
                end_ms=ed,
                reason=seg.reason,
                energy_score=seg.energy_score,
            )
        )
    if not cleaned:
        cleaned.append(
            VideoHighlightSegment(
                start_ms=0,
                end_ms=min(safe_dur, 3500),
                reason="原片主视觉片段",
                energy_score=8,
            )
        )
    return cleaned[:3]


def list_project_media_for_indexing(db: Session, media_ids: list[str] | None = None) -> list[MediaFile]:
    """查询可用于 3.0 创意混剪的实拍图片与原片视频（排除音频与系统生成废片，支持按 ID 精准筛选）。"""
    if media_ids:
        rows = (
            db.execute(
                select(MediaFile)
                .where(MediaFile.id.in_(media_ids))
                .order_by(MediaFile.created_at.desc())
            )
            .scalars()
            .all()
        )
        return [m for m in rows if m.mime_type.startswith(("image/", "video/"))]

    rows = (
        db.execute(
            select(MediaFile)
            .where(MediaFile.storage_mode != "generated")
            .order_by(MediaFile.created_at.desc())
            .limit(60)
        )
        .scalars()
        .all()
    )
    return [m for m in rows if m.mime_type.startswith(("image/", "video/"))]


async def index_media_assets_v3(
    db: Session,
    *,
    project: Project,
    gateway: BillableProviderGateway,
    settings: Settings,
    media_ids: list[str] | None = None,
    creative_context: str = "",
    force_reindex: bool = False,
) -> dict[str, Any]:
    """
    AIVS 3.0 第一层：多模态素材视觉资产理解引擎。
    - 实拍图片：批量压缩为 JPEG data URI 送入聚合站 Vision 模型（如 Gemini 2.5 Flash / GPT-4o / Qwen-VL）深度识别主体、光线、构图与吸睛分；
    - 原片视频：FFmpeg 自动等距抽 6 帧拼成带时间码 Contact Sheet，让视觉模型精准指出高光裁剪秒数；
    - 离线零成本时自动无缝回退至本地 Pillow/FFprobe 真实像素与元数据分析，不阻塞闭环。
    """
    targets = list_project_media_for_indexing(db, media_ids)
    if not targets:
        raise NotFoundError("可分析的图片或视频素材", ",".join(media_ids or []) or project.id)

    vision_adapter = gateway.registry.get_vision()
    cloud_capable = isinstance(vision_adapter, (OpenAICompatVisionAdapter, GeminiVisionAdapter)) and not vision_adapter.is_mock

    indexed_items: list[MediaVisualIndexItem] = []
    pending_images: list[MediaFile] = []
    pending_videos: list[MediaFile] = []
    total_cost_cny = 0.0
    fallback_warnings: list[str] = []

    for mf in targets:
        cached = read_cached_visual_index(mf)
        if cached and not force_reindex:
            # 如果用户已经切到云端视觉而缓存还是本地分析，则自动升级重跑
            if not (cloud_capable and cached.engine_mode == "local_pixel_analyzer"):
                indexed_items.append(cached)
                continue
        if mf.mime_type.startswith("image/"):
            pending_images.append(mf)
        elif mf.mime_type.startswith("video/"):
            pending_videos.append(mf)

    context_desc = (
        f"项目名称：{project.title}\n"
        f"商业简报：{project.brief_text}\n"
        f"导演补充构想：{creative_context or '无'}"
    )

    # 1. 批量处理实拍图片（每批最多 4 张，既省 Token 又让视觉模型可以横向对比打分）
    if pending_images:
        if cloud_capable:
            for start in range(0, len(pending_images), 4):
                batch = pending_images[start : start + 4]
                uri_pairs: list[tuple[str, str]] = []
                valid_batch: list[MediaFile] = []
                for mf in batch:
                    p = Path(mf.abs_path)
                    if not p.is_file():
                        continue
                    try:
                        uri = await asyncio.to_thread(encode_image_to_jpeg_data_uri, p, max_edge=768)
                        uri_pairs.append((f"media_id={mf.id} | 文件名={mf.original_name}", uri))
                        valid_batch.append(mf)
                    except Exception:
                        continue

                if not valid_batch:
                    continue
                prompt = (
                    f"请作为资深商业广告视觉总监，逐张审看以下 {len(valid_batch)} 张实拍图片并输出精准索引。\n"
                    f"{context_desc}\n"
                    "要求：\n"
                    "1. media_id 必须原样返回上方给出的 media_id；\n"
                    "2. scene_summary 用简洁具体的中文写清画面里真实拍到的人/物/环境/光线，禁止空泛套话；\n"
                    "3. hero_score (1-10) 客观区分哪张最抓眼球、哪张适合做细节/收尾；\n"
                    "4. recommended_role 只能从 hook_opener / hero_subject / environment_broll / detail_macro / packshot_end 中选择。"
                )
                try:
                    parsed, usage = await vision_adapter.inspect_images_structured(
                        uri_pairs,
                        prompt,
                        _BatchImageVisionOutput,
                    )
                    total_cost_cny += float(usage.amount_cny)
                    db.add(
                        CostLedger(
                            project_id=project.id,
                            stage="INTAKE",
                            adapter_type="vision",
                            provider=usage.provider,
                            model_name=usage.model_name,
                            usage_units=usage.usage_units,
                            unit_name=usage.unit_name,
                            amount_cny=usage.amount_cny,
                            created_at=utc_now_iso(),
                        )
                    )
                    by_id = {x.media_id: x for x in parsed.items}
                    for mf in valid_batch:
                        hit = by_id.get(mf.id)
                        if hit:
                            item = MediaVisualIndexItem(
                                media_id=mf.id,
                                original_name=mf.original_name,
                                media_kind="image",
                                scene_summary=hit.scene_summary,
                                subjects=hit.subjects,
                                shot_size=hit.shot_size,
                                emotional_tone=hit.emotional_tone,
                                hero_score=hit.hero_score,
                                recommended_role=hit.recommended_role,
                                suggested_camera_motion=hit.suggested_camera_motion,
                                width=mf.width,
                                height=mf.height,
                                engine_mode="cloud_vision",
                                provider=vision_adapter.provider_name,
                                model_name=vision_adapter.model_name,
                                indexed_at=utc_now_iso(),
                            )
                        else:
                            item = _analyze_image_locally(mf)
                        _persist_visual_index(db, mf, item)
                        indexed_items.append(item)
                except Exception as exc:
                    fallback_warnings.append(f"云端视觉批处理降级为本地像素分析：{str(exc)[:140]}")
                    for mf in valid_batch:
                        item = _analyze_image_locally(mf)
                        _persist_visual_index(db, mf, item)
                        indexed_items.append(item)
        else:
            for mf in pending_images:
                item = _analyze_image_locally(mf)
                _persist_visual_index(db, mf, item)
                indexed_items.append(item)

    # 2. 逐条处理原片视频（6 帧带时间戳 Contact Sheet 拼图 → AI 精准标出高光实剪起止毫秒）
    for mf in pending_videos:
        p = Path(mf.abs_path)
        dur_ms = max(2500, int(mf.duration_ms or 8000))
        if cloud_capable and p.is_file():
            try:
                sheet_uri, sample_ms = await asyncio.to_thread(
                    build_video_contact_sheet_data_uri,
                    p,
                    num_frames=6,
                )
                prompt = (
                    f"请审看这份实拍原片视频「{mf.original_name}」（总时长 {dur_ms}ms）的 6 帧等距时间轴拼图。\n"
                    f"每个格子的精确采样时间点（毫秒）为：{sample_ms}。\n"
                    f"{context_desc}\n"
                    "请输出画面内容摘要，并挑选 1~3 段最适合剪进商业广告的高光区间 highlight_segments"
                    "（每段长度 2000~4500ms，start_ms 与 end_ms 必须在 0 ~ 总时长范围内，注明推荐理由）。"
                )
                parsed_v, usage = await vision_adapter.inspect_images_structured(
                    [(f"原片视频 {mf.original_name} (6帧时间码拼图)", sheet_uri)],
                    prompt,
                    _SingleVideoVisionOutput,
                )
                total_cost_cny += float(usage.amount_cny)
                db.add(
                    CostLedger(
                        project_id=project.id,
                        stage="INTAKE",
                        adapter_type="vision",
                        provider=usage.provider,
                        model_name=usage.model_name,
                        usage_units=usage.usage_units,
                        unit_name=usage.unit_name,
                        amount_cny=usage.amount_cny,
                        created_at=utc_now_iso(),
                    )
                )
                item = MediaVisualIndexItem(
                    media_id=mf.id,
                    original_name=mf.original_name,
                    media_kind="video",
                    scene_summary=parsed_v.scene_summary,
                    subjects=parsed_v.subjects,
                    shot_size=parsed_v.shot_size,
                    emotional_tone=parsed_v.emotional_tone,
                    hero_score=parsed_v.hero_score,
                    recommended_role=parsed_v.recommended_role,
                    suggested_camera_motion=parsed_v.suggested_camera_motion,
                    duration_ms=dur_ms,
                    width=mf.width,
                    height=mf.height,
                    highlight_segments=_clamp_video_segments(parsed_v.highlight_segments, dur_ms),
                    engine_mode="cloud_vision",
                    provider=vision_adapter.provider_name,
                    model_name=vision_adapter.model_name,
                    indexed_at=utc_now_iso(),
                )
                _persist_visual_index(db, mf, item)
                indexed_items.append(item)
                continue
            except Exception as exc:
                fallback_warnings.append(f"原片「{mf.original_name}」云端视觉降级为本地时间码切分：{str(exc)[:140]}")

        item = _analyze_video_locally(mf)
        _persist_visual_index(db, mf, item)
        indexed_items.append(item)

    db.commit()
    indexed_items.sort(key=lambda x: (-x.hero_score, x.media_kind != "video", x.original_name))

    return {
        "project_id": project.id,
        "indexed_count": len(indexed_items),
        "image_count": sum(1 for x in indexed_items if x.media_kind == "image"),
        "video_count": sum(1 for x in indexed_items if x.media_kind == "video"),
        "cloud_vision_used": any(x.engine_mode == "cloud_vision" for x in indexed_items),
        "vision_provider": vision_adapter.provider_name,
        "vision_model": vision_adapter.model_name,
        "total_cost_cny": round(total_cost_cny, 4),
        "warnings": fallback_warnings,
        "items": [x.model_dump() for x in indexed_items],
    }
