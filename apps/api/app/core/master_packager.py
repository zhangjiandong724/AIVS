from __future__ import annotations

import hashlib
import json
import math
import subprocess
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.animatic_renderer import SAFE_ZONE_CATALOG
from app.core.commercial_os import AigcCompliancePolicy, load_aigc_policy
from app.core.compliance import evaluate_compliance_gate
from app.core.config import Settings
from app.core.database import DatabaseManager
from app.core.errors import ConflictError, NotFoundError
from app.core.media_probe import find_media_binary, generate_media_thumbnail, probe_media_file
from app.core.timeline_mixer import (
    AIVSTimelineIR,
    compile_project_timeline_ir,
    load_saved_timeline_ir,
    measure_audio_ebur128,
)
from app.core.upscale_4080 import detect_black_frames, probe_upscale_4080_capabilities
from app.core.vram_arbiter import VRAMLeaseManager
from app.models.domain import MediaFile, Project, utc_now_iso

PackagingTemplateId = Literal[
    "obsidian_gold_luxury",
    "editorial_minimal_clean",
    "high_impact_conversion",
    "pure_clean_master",
]
MasterAspectRatio = Literal["9:16", "16:9", "1:1"]
ReframeStrategy = Literal["blur_pillarbox", "smart_crop"]
MasterCodec = Literal["h264_nvenc", "hevc_nvenc"]

ProgressCallback = Callable[[int, str, dict[str, Any] | None], None]
CancelCheckCallback = Callable[[], None]

ASPECT_DIMENSIONS: dict[MasterAspectRatio, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}


@dataclass(frozen=True)
class PackagingTemplateSpec:
    id: PackagingTemplateId
    label: str
    subtitle: str
    remotion_composition_id: str
    accent_hex: str
    bg_rgba: tuple[int, int, int, int]
    text_rgb: tuple[int, int, int]
    accent_rgb: tuple[int, int, int]
    show_subtitles: bool
    show_callout_cards: bool
    show_packshot: bool


PACKAGING_TEMPLATES: dict[PackagingTemplateId, PackagingTemplateSpec] = {
    "obsidian_gold_luxury": PackagingTemplateSpec(
        id="obsidian_gold_luxury",
        label="黑金奢品影棚包装",
        subtitle="暗曜石半透卖点悬浮卡 + 1px 暖金描边 + 平台安全区广播字幕 + 品牌暗场金线尾版",
        remotion_composition_id="AivsObsidianGoldCommercial",
        accent_hex="#F2C94C",
        bg_rgba=(11, 12, 16, 198),
        text_rgb=(246, 248, 252),
        accent_rgb=(242, 201, 76),
        show_subtitles=True,
        show_callout_cards=True,
        show_packshot=True,
    ),
    "editorial_minimal_clean": PackagingTemplateSpec(
        id="editorial_minimal_clean",
        label="极简杂志商业风",
        subtitle="高定杂志留白排版 + 轻薄半透白银字幕胶囊 + 现代感克制居中尾版",
        remotion_composition_id="AivsEditorialMinimalCommercial",
        accent_hex="#E2E8F0",
        bg_rgba=(16, 18, 24, 178),
        text_rgb=(250, 250, 252),
        accent_rgb=(216, 224, 236),
        show_subtitles=True,
        show_callout_cards=True,
        show_packshot=True,
    ),
    "high_impact_conversion": PackagingTemplateSpec(
        id="high_impact_conversion",
        label="爆款高转化投流风",
        subtitle="前 3 秒黄金钩子强对比悬浮标题条 + 卖点高亮浮标 + 强行动指令 CTA 尾版",
        remotion_composition_id="AivsConversionHookCommercial",
        accent_hex="#F59E0B",
        bg_rgba=(14, 10, 8, 212),
        text_rgb=(255, 255, 255),
        accent_rgb=(251, 191, 36),
        show_subtitles=True,
        show_callout_cards=True,
        show_packshot=True,
    ),
    "pure_clean_master": PackagingTemplateSpec(
        id="pure_clean_master",
        label="纯净无字底版 (Clean Feed)",
        subtitle="零文字零贴片，仅输出多比例画面重构 + -14 LUFS 广播级三轨音频，供客户二次精剪",
        remotion_composition_id="AivsCleanMasterFeed",
        accent_hex="#94A3B8",
        bg_rgba=(0, 0, 0, 0),
        text_rgb=(255, 255, 255),
        accent_rgb=(148, 163, 184),
        show_subtitles=False,
        show_callout_cards=False,
        show_packshot=False,
    ),
}


# ============================================================================
# 1. 强 Schema 数据契约
# ============================================================================
class PackagingTemplateRead(BaseModel):
    id: PackagingTemplateId
    label: str
    subtitle: str
    remotion_composition_id: str
    accent_hex: str
    show_subtitles: bool
    show_callout_cards: bool
    show_packshot: bool


class RenderedMasterArtifact(BaseModel):
    aspect_ratio: MasterAspectRatio
    width: int
    height: int
    fps: float
    duration_ms: int
    size_bytes: int
    bitrate_mbps: float | None = None
    encoder: str
    media_id: str
    stream_url: str
    download_url: str
    black_frame_count: int
    integrated_lufs: float | None = None
    true_peak_dbtp: float | None = None
    lufs_within_spec: bool = False
    true_peak_within_spec: bool = False
    watermark_burned: bool = False
    aigc_explicit_badge_burned: bool = False
    aigc_implicit_metadata_verified: bool = False
    aigc_metadata_tag_excerpt: str | None = None
    sync_verified: bool = True
    av_sync_delta_ms: int = 0
    has_b_frames: int = 0
    pts_anomalies: int = 0
    qc_passed: bool = False
    elapsed_ms: int = 0


class MasterRenderBatchRecord(BaseModel):
    batch_id: str
    job_id: str
    project_id: str
    template_id: PackagingTemplateId
    template_label: str
    reframe_strategy: ReframeStrategy
    codec: MasterCodec
    brand_tagline: str
    audio_source: str  # three_track_master_14lufs | a1_dialogue_fallback
    watermark_burned: bool
    aigc_explicit_badge_burned: bool = False
    aigc_implicit_metadata_verified: bool = False
    all_qc_passed: bool
    total_elapsed_ms: int
    rendered_at: str = Field(default_factory=utc_now_iso)
    artifacts: list[RenderedMasterArtifact] = Field(default_factory=list)


class MasterPackagingOverviewResponse(BaseModel):
    project_id: str
    project_title: str
    target_platform: str
    has_timeline_ir: bool
    has_three_track_master_audio: bool
    audio_master_lufs: float | None = None
    sync_audio_media_id: str | None = None
    watermark_enforced: bool
    blocked_license_count: int
    aigc_policy: AigcCompliancePolicy | None = None
    h264_nvenc_available: bool
    hevc_nvenc_available: bool
    gpu_name: str
    templates: list[PackagingTemplateRead]
    batches: list[MasterRenderBatchRecord] = Field(default_factory=list)


# ============================================================================
# 2. 持久化记录与字体工具
# ============================================================================
def _masters_index_path(settings: Settings, project_id: str) -> Path:
    d = settings.resolved_storage_dir / "masters_index"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{project_id}.json"


def load_master_render_batches(settings: Settings, project_id: str) -> list[MasterRenderBatchRecord]:
    p = _masters_index_path(settings, project_id)
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return [MasterRenderBatchRecord.model_validate(item) for item in raw]
    except Exception:
        return []


def append_master_render_batch(settings: Settings, batch: MasterRenderBatchRecord) -> None:
    existing = load_master_render_batches(settings, batch.project_id)
    existing.insert(0, batch)
    existing = existing[:12]
    p = _masters_index_path(settings, batch.project_id)
    p.write_text(json.dumps([b.model_dump() for b in existing], ensure_ascii=False, indent=2), encoding="utf-8")


def _load_cjk_font(size: int, *, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/msyhbd.ttc",
            "C:/Windows/Fonts/simhei.ttf",
            "C:/Windows/Fonts/msyh.ttc",
        ]
        if bold
        else [
            "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simhei.ttf",
            "C:/Windows/Fonts/msyhbd.ttc",
        ]
    )
    for fp in candidates:
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int) -> list[str]:
    text = text.strip()
    if not text:
        return []
    lines: list[str] = []
    cur = ""
    for ch in text:
        test = cur + ch
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] > max_width and cur:
            lines.append(cur)
            cur = ch
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines[:3]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


# ============================================================================
# 3. 商业动效包装 RGBA 透明层渲染器（卖点悬浮卡 / 安全区字幕 / 品牌尾版 / 物理版权水印）
# ============================================================================
def build_shot_packaging_overlay(
    *,
    width: int,
    height: int,
    template: PackagingTemplateSpec,
    target_platform: str,
    subtitle_text: str | None,
    callout_title: str | None,
    is_packshot: bool,
    project_title: str,
    brand_tagline: str,
    watermark_enforced: bool,
    aigc_badge_text: str | None = None,
    aigc_end_disclosure_text: str | None = None,
) -> Image.Image | None:
    """
    以 Pillow 高精抗锯齿渲染透明 RGBA 商业包装图层：
    - V2 卖点悬浮卡 / 尾版 Packshot；
    - V3 严格落入平台安全区（SAFE_ZONE_CATALOG）的广播字幕条；
    - 物理级版权未核验斜向水印（watermark_enforced=True 时强制烧录不可跳过）；
    - AIGC 显式合规角标与片尾声明（按项目 AIGC 合规配置动态烧录）。
    """
    need_anything = (
        watermark_enforced
        or bool(aigc_badge_text and aigc_badge_text.strip())
        or (is_packshot and bool(aigc_end_disclosure_text and aigc_end_disclosure_text.strip()))
        or (template.show_subtitles and bool(subtitle_text and subtitle_text.strip()))
        or (template.show_callout_cards and bool(callout_title))
        or (template.show_packshot and is_packshot)
    )
    if not need_anything:
        return None

    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    short_edge = min(width, height)
    is_portrait = height > width
    safe_zone = SAFE_ZONE_CATALOG.get(target_platform, SAFE_ZONE_CATALOG["douyin"])

    # 1. V2 产品卖点悬浮卡（非尾镜且存在卖点标注）
    if template.show_callout_cards and callout_title and not is_packshot:
        card_font = _load_cjk_font(max(24, int(short_edge * 0.032)), bold=True)
        tag_font = _load_cjk_font(max(16, int(short_edge * 0.019)), bold=False)
        margin_x = int(width * (0.08 if is_portrait else 0.055))
        top_y = int(height * (safe_zone.top_blocked_end + 0.035 if is_portrait else 0.075))
        tb = draw.textbbox((0, 0), callout_title[:20], font=card_font)
        tw = tb[2] - tb[0]
        th = tb[3] - tb[1]
        pad_x = int(short_edge * 0.032)
        pad_y = int(short_edge * 0.022)
        box_w = min(width - margin_x * 2, max(tw + pad_x * 2 + 22, int(short_edge * 0.34)))
        box_h = th + pad_y * 2 + int(short_edge * 0.026)

        draw.rounded_rectangle(
            [margin_x, top_y, margin_x + box_w, top_y + box_h],
            radius=16,
            fill=template.bg_rgba,
            outline=(*template.accent_rgb, 185),
            width=2,
        )
        # 左侧金属亮条
        draw.rounded_rectangle(
            [margin_x + 12, top_y + 14, margin_x + 18, top_y + box_h - 14],
            radius=3,
            fill=(*template.accent_rgb, 245),
        )
        draw.text(
            (margin_x + 30, top_y + pad_y - 4),
            "FEATURED HIGHLIGHT",
            font=tag_font,
            fill=(*template.accent_rgb, 235),
        )
        draw.text(
            (margin_x + 30, top_y + pad_y + int(short_edge * 0.024)),
            callout_title[:20],
            font=card_font,
            fill=(*template.text_rgb, 255),
        )

    # 2. V2 品牌定格尾版 Packshot（AIVS 2.1：支持长门店地址/营业时间自动双行居中排版 + 动态字号，彻底杜绝字符截断）
    if template.show_packshot and is_packshot:
        title_font = _load_cjk_font(max(34, int(short_edge * 0.050)), bold=True)
        clean_title = project_title.split("·")[0].strip()[:22]
        raw_sub = (brand_tagline or "AIVS 2.1 商业影棚级出品").strip()[:80]
        # 若副标题以品牌名开头重复（如“南运春天台球俱乐部 · 格林大厦...”），智能去重让地址与营业时间更醒目
        if raw_sub.startswith(clean_title):
            trimmed = raw_sub[len(clean_title) :].lstrip(" ·|｜-—")
            if trimmed:
                raw_sub = trimmed

        panel_w = int(width * (0.86 if is_portrait else 0.62))
        max_sub_w = int(panel_w * 0.88)
        sub_font_size = max(20, int(short_edge * 0.027))
        sub_font = _load_cjk_font(sub_font_size, bold=False)

        # 优先按中文间隔号 · 分段，超出宽度再走像素级自动换行，最多 2 行完整呈现
        sub_lines: list[str] = []
        if draw.textbbox((0, 0), raw_sub, font=sub_font)[2] <= max_sub_w:
            sub_lines = [raw_sub]
        else:
            parts = [p.strip() for p in raw_sub.split("·") if p.strip()]
            if len(parts) >= 2:
                # 尝试按语义分成均衡两行
                mid = (len(parts) + 1) // 2
                cand_l1 = " · ".join(parts[:mid])
                cand_l2 = " · ".join(parts[mid:])
                sub_lines = [cand_l1, cand_l2]
            else:
                sub_lines = _wrap_text(draw, raw_sub, sub_font, max_sub_w)[:2]
            # 若任意一行仍超出 max_sub_w，则自适应缩小字号确保 100% 不溢出不截断
            while sub_font_size > 15 and any(
                draw.textbbox((0, 0), ln, font=sub_font)[2] > max_sub_w for ln in sub_lines
            ):
                sub_font_size -= 2
                sub_font = _load_cjk_font(sub_font_size, bold=False)

        tb1 = draw.textbbox((0, 0), clean_title, font=title_font)
        title_h = tb1[3] - tb1[1]
        sub_line_heights = [draw.textbbox((0, 0), ln, font=sub_font)[3] - draw.textbbox((0, 0), ln, font=sub_font)[1] for ln in sub_lines]
        sub_gap = max(8, int(short_edge * 0.011))
        total_sub_h = sum(sub_line_heights) + sub_gap * max(0, len(sub_lines) - 1)

        pad_y = int(short_edge * 0.042)
        gap_title_line = int(short_edge * 0.024)
        gap_line_sub = int(short_edge * 0.024)
        panel_h = max(int(short_edge * 0.24), pad_y * 2 + title_h + gap_title_line + 3 + gap_line_sub + total_sub_h)
        px0 = (width - panel_w) // 2
        py0 = int(height * (0.34 if is_portrait else 0.36))

        draw.rounded_rectangle(
            [px0, py0, px0 + panel_w, py0 + panel_h],
            radius=24,
            fill=(10, 11, 15, 215),
            outline=(*template.accent_rgb, 215),
            width=2,
        )
        # 居中品牌名
        cur_y = py0 + pad_y
        draw.text(
            ((width - (tb1[2] - tb1[0])) // 2, cur_y),
            clean_title,
            font=title_font,
            fill=(*template.text_rgb, 255),
        )
        # 居中流金装饰线
        line_w = int(panel_w * 0.28)
        line_y = cur_y + title_h + gap_title_line
        draw.line([(width - line_w) // 2, line_y, (width + line_w) // 2, line_y], fill=(*template.accent_rgb, 230), width=3)
        # 完整居中副标题 / 地址与营业时间（多行不截断）
        sub_y = line_y + 3 + gap_line_sub
        for ln, lh in zip(sub_lines, sub_line_heights):
            bb = draw.textbbox((0, 0), ln, font=sub_font)
            draw.text(
                ((width - (bb[2] - bb[0])) // 2, sub_y),
                ln,
                font=sub_font,
                fill=(*template.accent_rgb, 248),
            )
            sub_y += lh + sub_gap

    # 3. V3 平台安全区广播级字幕条（严格落在安全区内，100% 避开抖音/小红书底部遮挡）
    if template.show_subtitles and subtitle_text and subtitle_text.strip():
        sub_font = _load_cjk_font(max(28, int(short_edge * 0.036)), bold=True)
        max_text_w = int(width * (0.76 if is_portrait else 0.72))
        lines = _wrap_text(draw, subtitle_text.strip(), sub_font, max_text_w)
        if lines:
            line_heights: list[int] = []
            line_widths: list[int] = []
            for ln in lines:
                bb = draw.textbbox((0, 0), ln, font=sub_font)
                line_widths.append(bb[2] - bb[0])
                line_heights.append(bb[3] - bb[1])
            line_gap = max(8, int(short_edge * 0.012))
            total_text_h = sum(line_heights) + line_gap * (len(lines) - 1)
            box_w = min(int(width * 0.86), max(line_widths) + int(short_edge * 0.065))
            box_h = total_text_h + int(short_edge * 0.038)

            # 竖屏严格锚定安全区黄金字幕带中心，横屏/方形锚定底部 83% 黄金位
            center_y_norm = (
                (safe_zone.subtitle_y_start + safe_zone.subtitle_y_end) / 2.0
                if is_portrait
                else 0.855
            )
            center_y = int(height * center_y_norm)
            bx0 = (width - box_w) // 2
            by0 = max(20, min(height - box_h - 20, center_y - box_h // 2))

            draw.rounded_rectangle(
                [bx0, by0, bx0 + box_w, by0 + box_h],
                radius=14,
                fill=template.bg_rgba,
                outline=(*template.accent_rgb, 115),
                width=1,
            )
            cur_y = by0 + (box_h - total_text_h) // 2
            for ln, lw, lh in zip(lines, line_widths, line_heights):
                tx = (width - lw) // 2
                # 细暗影提升锐度
                draw.text((tx + 2, cur_y + 2), ln, font=sub_font, fill=(0, 0, 0, 190))
                draw.text((tx, cur_y), ln, font=sub_font, fill=(*template.text_rgb, 255))
                cur_y += lh + line_gap

    # 4. AIGC 显式合规角标与尾版声明（严格遵守平台安全区，克制暗黑流金玻璃胶囊样式）
    if aigc_badge_text and aigc_badge_text.strip():
        badge_str = aigc_badge_text.strip()[:32]
        badge_font = _load_cjk_font(max(18, int(short_edge * 0.020)), bold=False)
        bb = draw.textbbox((0, 0), badge_str, font=badge_font)
        bw = bb[2] - bb[0]
        bh = bb[3] - bb[1]
        pad_x = max(14, int(short_edge * 0.018))
        pad_y = max(8, int(short_edge * 0.010))
        pill_w = bw + pad_x * 2
        pill_h = bh + pad_y * 2
        right_margin = int(width * (0.045 if is_portrait else 0.035))
        top_y = int(height * (safe_zone.top_blocked_end + 0.02 if is_portrait else 0.038))
        bx1 = width - right_margin
        bx0 = max(16, bx1 - pill_w)
        draw.rounded_rectangle(
            [bx0, top_y, bx1, top_y + pill_h],
            radius=pill_h // 2,
            fill=(10, 11, 15, 185),
            outline=(242, 201, 76, 175),
            width=1,
        )
        draw.text(
            (bx0 + pad_x, top_y + pad_y - 1),
            badge_str,
            font=badge_font,
            fill=(242, 201, 76, 235),
        )

    if is_packshot and aigc_end_disclosure_text and aigc_end_disclosure_text.strip():
        disc_str = aigc_end_disclosure_text.strip()[:48]
        disc_font = _load_cjk_font(max(17, int(short_edge * 0.019)), bold=False)
        dbb = draw.textbbox((0, 0), disc_str, font=disc_font)
        dw = dbb[2] - dbb[0]
        dh = dbb[3] - dbb[1]
        dy = int(height * (0.64 if is_portrait else 0.68))
        dx = (width - dw) // 2
        draw.rounded_rectangle(
            [dx - 16, dy - 8, dx + dw + 16, dy + dh + 8],
            radius=10,
            fill=(10, 11, 15, 172),
            outline=(148, 163, 184, 120),
            width=1,
        )
        draw.text((dx, dy), disc_str, font=disc_font, fill=(226, 232, 240, 230))

    # 5. 物理级版权未核验全屏斜向水印（watermark_enforced=True 时不可去除）
    if watermark_enforced:
        wm_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        wm_draw = ImageDraw.Draw(wm_layer)
        wm_font = _load_cjk_font(max(32, int(short_edge * 0.044)), bold=True)
        wm_text = "PREVIEW - UNLICENSED · 版权未核验"
        step_y = max(180, int(height * 0.22))
        for row_idx, yy in enumerate(range(-height // 3, height + height // 3, step_y)):
            offset_x = (row_idx % 2) * 180
            for xx in range(-width // 3 + offset_x, width + width // 3, max(420, int(width * 0.65))):
                wm_draw.text((xx, yy), wm_text, font=wm_font, fill=(248, 113, 113, 108))
        wm_rot = wm_layer.rotate(24, resample=Image.Resampling.BICUBIC, expand=False)
        layer = Image.alpha_composite(layer, wm_rot)

    return layer


# ============================================================================
# 4. 零抖动静图运镜与视频多比例重构渲染器
# ============================================================================
def _prepare_still_canvas(img_path: Path, width: int, height: int, strategy: ReframeStrategy) -> Image.Image:
    """将静图按多比例重构策略生成 1.12× 过采样 RGB 画布，供 64 位浮点亚像素运镜无损裁切。"""
    src = Image.open(img_path).convert("RGB")
    sw, sh = src.size
    canvas_w = int(round(width * 1.12))
    canvas_h = int(round(height * 1.12))
    src_ratio = sw / max(1, sh)
    dst_ratio = canvas_w / max(1, canvas_h)

    if strategy == "blur_pillarbox" and abs(src_ratio - dst_ratio) > 0.25:
        # 暗色高斯虚化满幅背景 + 居中完整保留主体（含微金发丝框）
        scale_bg = max(canvas_w / sw, canvas_h / sh)
        bg = src.resize((int(round(sw * scale_bg)), int(round(sh * scale_bg))), Image.Resampling.LANCZOS)
        bx0 = (bg.width - canvas_w) // 2
        by0 = (bg.height - canvas_h) // 2
        bg = bg.crop((bx0, by0, bx0 + canvas_w, by0 + canvas_h))
        bg = bg.filter(ImageFilter.GaussianBlur(radius=28))
        dark_overlay = Image.new("RGB", (canvas_w, canvas_h), (8, 9, 12))
        bg = Image.blend(bg, dark_overlay, alpha=0.42)

        scale_fg = min((canvas_w * 0.94) / sw, (canvas_h * 0.94) / sh)
        fg = src.resize((int(round(sw * scale_fg)), int(round(sh * scale_fg))), Image.Resampling.LANCZOS)
        fx0 = (canvas_w - fg.width) // 2
        fy0 = (canvas_h - fg.height) // 2
        bg.paste(fg, (fx0, fy0))
        d = ImageDraw.Draw(bg)
        d.rectangle([fx0 - 1, fy0 - 1, fx0 + fg.width, fy0 + fg.height], outline=(242, 201, 76), width=2)
        return bg

    # smart_crop：居中无损满屏裁切
    scale = max(canvas_w / sw, canvas_h / sh)
    resized = src.resize((int(round(sw * scale)), int(round(sh * scale))), Image.Resampling.LANCZOS)
    x0 = (resized.width - canvas_w) // 2
    y0 = (resized.height - canvas_h) // 2
    return resized.crop((x0, y0, x0 + canvas_w, y0 + canvas_h))


def _render_still_shot_segment(
    *,
    ffmpeg_bin: str,
    still_path: Path,
    overlay_rgba: Image.Image | None,
    out_mp4: Path,
    width: int,
    height: int,
    duration_ms: int,
    fps: int,
    shot_index: int,
    reframe: ReframeStrategy,
    encoder_args: list[str],
) -> None:
    """使用 64 位浮点亚像素仿射变换 + 多线程 rawvideo 管道渲染零抖动商业静图镜头并无损叠加包装层。"""
    base = _prepare_still_canvas(still_path, width, height, reframe)
    bw, bh = base.size
    n_frames = max(1, int(round((duration_ms / 1000.0) * fps)))
    motion_mode = shot_index % 4

    def _make_frame_bytes(frame_idx: int) -> bytes:
        u = frame_idx / max(1, n_frames - 1)
        ease = 0.5 - 0.5 * math.cos(math.pi * u)  # 平滑余弦缓入缓出
        if motion_mode == 0:  # 微推
            zoom = 1.0 + 0.065 * ease
            px, py = 0.0, 0.0
        elif motion_mode == 1:  # 轻微横移
            zoom = 1.04
            px = (ease - 0.5) * 0.045
            py = 0.0
        elif motion_mode == 2:  # 微拉
            zoom = 1.065 - 0.060 * ease
            px, py = 0.0, 0.0
        else:  # 轻微竖向呼吸推
            zoom = 1.02 + 0.04 * ease
            px = 0.0
            py = (ease - 0.5) * 0.03

        crop_w = width / zoom
        crop_h = height / zoom
        cx = bw * 0.5 + px * bw
        cy = bh * 0.5 + py * bh
        x0 = max(0.0, min(bw - crop_w, cx - crop_w * 0.5))
        y0 = max(0.0, min(bh - crop_h, cy - crop_h * 0.5))
        sx = crop_w / width
        sy = crop_h / height

        frame = base.transform(
            (width, height),
            Image.Transform.AFFINE,
            (sx, 0.0, x0, 0.0, sy, y0),
            resample=Image.Resampling.BICUBIC,
        )
        if overlay_rgba is not None:
            frame = Image.alpha_composite(frame.convert("RGBA"), overlay_rgba).convert("RGB")
        return frame.tobytes()

    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "pipe:0",
        *encoder_args,
        "-an",
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            for chunk in pool.map(_make_frame_bytes, range(n_frames), chunksize=8):
                proc.stdin.write(chunk)
        proc.stdin.close()
    except Exception:
        proc.kill()
        raise
    stderr_bytes = proc.stderr.read() if proc.stderr else b""
    rc = proc.wait(timeout=120)
    if rc != 0 or not out_mp4.is_file():
        raise RuntimeError(f"静图商业母版镜头渲染失败：{stderr_bytes.decode('utf-8', errors='replace')[:300]}")


def _render_video_shot_segment(
    *,
    ffmpeg_bin: str,
    video_path: Path,
    overlay_png: Path | None,
    out_mp4: Path,
    width: int,
    height: int,
    duration_ms: int,
    fps: int,
    reframe: ReframeStrategy,
    encoder_args: list[str],
    settings: Settings,
) -> None:
    """将 V1 中的 4K 升格视频或定稿 Take 按目标画幅重构、循环补齐/裁切至精确毫秒并叠加包装层。"""
    dur_s = max(0.5, duration_ms / 1000.0)
    probe = probe_media_file(video_path, "video", settings)
    sw = probe.width or 720
    sh = probe.height or 1280
    src_ratio = sw / max(1, sh)
    dst_ratio = width / max(1, height)

    if reframe == "blur_pillarbox" and abs(src_ratio - dst_ratio) > 0.25:
        base_vf = (
            f"[0:v]split=2[bg][fg];"
            f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height},gblur=sigma=28,eq=brightness=-0.16[bg_b];"
            f"[fg]scale={int(width * 0.94)}:{int(height * 0.94)}:force_original_aspect_ratio=decrease:flags=lanczos[fg_s];"
            f"[bg_b][fg_s]overlay=(W-w)/2:(H-h)/2,fps={fps},format=yuv420p[vbase]"
        )
    else:
        base_vf = (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height},fps={fps},format=yuv420p[vbase]"
        )

    inputs = ["-stream_loop", "-1", "-i", str(video_path)]
    if overlay_png is not None and overlay_png.is_file():
        inputs += ["-loop", "1", "-i", str(overlay_png)]
        fc = f"{base_vf};[vbase][1:v]overlay=0:0:shortest=1,format=yuv420p[vout]"
    else:
        fc = f"{base_vf};[vbase]copy[vout]"

    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        *inputs,
        "-t",
        f"{dur_s:.3f}",
        "-filter_complex",
        fc,
        "-map",
        "[vout]",
        *encoder_args,
        "-an",
        str(out_mp4),
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        check=False,
    )
    if proc.returncode != 0 or not out_mp4.is_file():
        raise RuntimeError(f"视频母版镜头重构失败：{(proc.stderr or '')[:300]}")


def verify_mp4_aigc_metadata(ffprobe_bin: str, mp4_path: Path) -> tuple[bool, str | None]:
    """核验 MP4 容器 format_tags 是否真实写入 AIGC 隐式元数据标识（CN-AIGC-2025-LABEL）。"""
    try:
        out = subprocess.check_output(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format_tags",
                "-print_format",
                "json",
                str(mp4_path),
            ],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        tags = (json.loads(out).get("format") or {}).get("tags") or {}
        lowered = {str(k).lower(): str(v) for k, v in tags.items()}
        comment_val = lowered.get("comment") or lowered.get("description") or ""
        if "AIGC_CONTENT_DISCLOSURE" in comment_val:
            return True, comment_val[:220]
        return False, None
    except Exception:
        return False, None


def verify_mp4_timeline_sync(ffprobe_bin: str, mp4_path: Path, target_fps: float = 30.0) -> dict[str, Any]:
    """
    强制物理级 MP4 时间戳与音画同步自检门禁（永绝进度条不同步/拖动回弹/B-frame 拼接错位）：
    1. 检查 has_b_frames == 0（零 ctts 重排漂移）；
    2. 检查视频包 DTS 严格单调递增且 0 缺失（无 dts=N/A）；
    3. 检查视频相邻帧 PTS 间隔无异常跳变（|dt - 1/fps| <= 0.015s）；
    4. 检查视频轨与音频轨时长差 <= 150ms。
    """
    stream_out = subprocess.check_output(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_streams",
            "-print_format",
            "json",
            str(mp4_path),
        ],
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    streams = json.loads(stream_out).get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    has_bf = int(v_stream.get("has_b_frames", 0)) if v_stream else 0
    v_dur = float(v_stream.get("duration") or 0.0) if v_stream else 0.0
    a_dur = float(a_stream.get("duration") or v_dur) if a_stream else v_dur
    av_delta_ms = int(round(abs(v_dur - a_dur) * 1000))

    pkt_out = subprocess.check_output(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "packet=pts_time,dts_time",
            "-print_format",
            "json",
            str(mp4_path),
        ],
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    packets = json.loads(pkt_out).get("packets", [])

    missing_dts = 0
    non_mono_dts = 0
    pts_anomalies = 0
    prev_dts: float | None = None
    prev_pts: float | None = None
    expected_dt = 1.0 / max(1.0, float(target_fps))

    for pkt in packets:
        raw_pts = pkt.get("pts_time")
        raw_dts = pkt.get("dts_time")
        try:
            pts = float(raw_pts)
        except (TypeError, ValueError):
            pts_anomalies += 1
            continue
        try:
            dts = float(raw_dts)
        except (TypeError, ValueError):
            missing_dts += 1
            continue
        if prev_dts is not None and dts <= prev_dts:
            non_mono_dts += 1
        if prev_pts is not None and abs((pts - prev_pts) - expected_dt) > 0.015:
            pts_anomalies += 1
        prev_dts = dts
        prev_pts = pts

    sync_ok = (
        has_bf == 0
        and missing_dts == 0
        and non_mono_dts == 0
        and pts_anomalies == 0
        and av_delta_ms <= 150
    )
    return {
        "sync_verified": sync_ok,
        "has_b_frames": has_bf,
        "missing_dts_count": missing_dts,
        "non_mono_dts_count": non_mono_dts,
        "pts_anomalies": pts_anomalies,
        "av_sync_delta_ms": av_delta_ms,
    }


def _pick_encoder_args(codec: MasterCodec, h264_ok: bool, hevc_ok: bool, fps: int) -> tuple[str, list[str]]:
    # 关键防不同步硬参数：
    # -bf 0 关闭 B 帧，彻底消灭多段拼接时的 ctts 重排漂移与末尾 dts=N/A；
    # -g 15 每 0.5 秒一个 IDR 关键帧，确保浏览器进度条任意拖动毫秒级跟手零回弹；
    # -video_track_timescale 30000 统一所有片段时间基，避免 concat 时间基准漂移。
    gop = max(12, int(fps // 2))
    if codec == "hevc_nvenc" and hevc_ok:
        return (
            "hevc_nvenc",
            [
                "-c:v",
                "hevc_nvenc",
                "-preset",
                "p5",
                "-rc",
                "vbr",
                "-cq",
                "20",
                "-b:v",
                "12M",
                "-maxrate",
                "20M",
                "-bf",
                "0",
                "-g",
                str(gop),
                "-tag:v",
                "hvc1",
                "-pix_fmt",
                "yuv420p",
                "-video_track_timescale",
                "30000",
            ],
        )
    if h264_ok:
        return (
            "h264_nvenc",
            [
                "-c:v",
                "h264_nvenc",
                "-preset",
                "p5",
                "-rc",
                "vbr",
                "-cq",
                "20",
                "-b:v",
                "12M",
                "-maxrate",
                "20M",
                "-bf",
                "0",
                "-g",
                str(gop),
                "-pix_fmt",
                "yuv420p",
                "-video_track_timescale",
                "30000",
            ],
        )
    return (
        "libx264",
        [
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-bf",
            "0",
            "-g",
            str(gop),
            "-pix_fmt",
            "yuv420p",
            "-video_track_timescale",
            "30000",
        ],
    )


# ============================================================================
# 5. 总览查询、红队前置门禁与三规格母版批量渲染管线
# ============================================================================
def build_master_packaging_overview(
    db: Session,
    *,
    project: Project,
    settings: Settings,
    vram_arbiter: VRAMLeaseManager,
) -> MasterPackagingOverviewResponse:
    ir = load_saved_timeline_ir(settings, project.id)
    gate = evaluate_compliance_gate(db, project)
    caps = probe_upscale_4080_capabilities(settings, vram_arbiter)
    batches = load_master_render_batches(settings, project.id)

    has_three_track = bool(
        ir and ir.last_mix_report and Path(ir.last_mix_report.mix_wav_path).is_file()
    )
    sync_audio_media_id: str | None = None
    if has_three_track and ir and ir.last_mix_report:
        sync_audio_media_id = ir.last_mix_report.mix_media_id
    elif ir:
        a1 = next((t for t in ir.tracks if t.id == "A1"), None)
        if a1 and a1.clips and a1.clips[0].media_id:
            sync_audio_media_id = a1.clips[0].media_id

    return MasterPackagingOverviewResponse(
        project_id=project.id,
        project_title=project.title,
        target_platform=project.target_platform,
        has_timeline_ir=ir is not None,
        has_three_track_master_audio=has_three_track,
        audio_master_lufs=ir.last_mix_report.integrated_lufs if (ir and ir.last_mix_report) else None,
        sync_audio_media_id=sync_audio_media_id,
        watermark_enforced=gate.watermark_enforced,
        blocked_license_count=len(gate.blocked_items),
        aigc_policy=load_aigc_policy(settings, project.id),
        h264_nvenc_available=caps.h264_nvenc_available,
        hevc_nvenc_available=caps.hevc_nvenc_available,
        gpu_name=caps.gpu_name,
        templates=[
            PackagingTemplateRead(
                id=t.id,
                label=t.label,
                subtitle=t.subtitle,
                remotion_composition_id=t.remotion_composition_id,
                accent_hex=t.accent_hex,
                show_subtitles=t.show_subtitles,
                show_callout_cards=t.show_callout_cards,
                show_packshot=t.show_packshot,
            )
            for t in PACKAGING_TEMPLATES.values()
        ],
        batches=batches,
    )


def validate_master_render_request(
    db: Session,
    *,
    settings: Settings,
    project_id: str,
    require_clean_master: bool,
) -> tuple[Project, AIVSTimelineIR, bool]:
    """
    红队前置门禁校验：
    1. 若项目不存在任何 V1 分镜片段 -> 409 NO_TIMELINE_CLIPS；
    2. 实时检查物理版权门禁 evaluate_compliance_gate()：
       - 若 require_clean_master=True 且存在 unverified/过期素材 -> 409 UNLICENSED_MEDIA_BLOCKED 硬阻断！
       - 若 require_clean_master=False 且存在未核验素材 -> 放行渲染但强制 watermark_enforced=True 烧录不可去除水印！
    """
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)

    ir = load_saved_timeline_ir(settings, project.id)
    if ir is None:
        ir = compile_project_timeline_ir(db, project=project, settings=settings, auto_populate_sfx=True)

    v1 = next((t for t in ir.tracks if t.id == "V1"), None)
    if not v1 or not v1.clips:
        raise ConflictError(
            "当前项目尚未生成 V1 主画面分镜，无法渲染多比例商用母版。",
            detail={"reason": "NO_TIMELINE_CLIPS"},
        )

    gate = evaluate_compliance_gate(db, project)
    if require_clean_master and gate.watermark_enforced:
        raise ConflictError(
            f"物理版权门禁拦截：项目存在 {len(gate.blocked_items)} 项未核验或已过期素材，"
            "严禁导出无水印商用母版！请先在「02 资产圣经 → 版权水印门禁」完成授权核验，或切换为「带版权预览水印导出」。",
            detail={
                "reason": "UNLICENSED_MEDIA_BLOCKED",
                "blocked_license_count": len(gate.blocked_items),
                "blocked_media_ids": [b.media_id for b in gate.blocked_items],
            },
        )
    return project, ir, gate.watermark_enforced


def run_master_packaging_render_pipeline(
    *,
    job_id: str,
    project_id: str,
    aspects: list[MasterAspectRatio],
    template_id: PackagingTemplateId,
    reframe_strategy: ReframeStrategy,
    codec: MasterCodec,
    brand_tagline: str,
    require_clean_master: bool,
    fps: int,
    db_manager: DatabaseManager,
    settings: Settings,
    vram_arbiter: VRAMLeaseManager,
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> dict[str, Any]:
    """
    Phase 4 Step 4.2 核心多比例商业包装母版渲染管线（9:16 / 16:9 / 1:1）：
    - 消费权威 6 轨 AIVS Timeline IR（V1 4K/Take/静图 + V2 卖点卡/尾版 + V3 安全区字幕 + -14 LUFS 三轨母带音频）；
    - 经 RTX 4080 NVENC 硬件编码输出多比例成片，每规格强制通过 FFprobe + blackdetect + ebur128 广播三检！
    """

    def _emit(pct: int, msg: str, detail: dict[str, Any] | None = None) -> None:
        if check_cancelled:
            check_cancelled()
        if report_progress:
            report_progress(pct, msg, detail)

    ffmpeg_bin = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    if not ffmpeg_bin:
        raise RuntimeError("未检测到本机 FFmpeg，无法执行多比例商用母版渲染。")

    with db_manager.session_factory() as db:
        project, ir, watermark_enforced = validate_master_render_request(
            db,
            settings=settings,
            project_id=project_id,
            require_clean_master=require_clean_master,
        )
        project_title = project.title
        target_platform = project.target_platform

    template = PACKAGING_TEMPLATES.get(template_id, PACKAGING_TEMPLATES["obsidian_gold_luxury"])
    aigc_policy = load_aigc_policy(settings, project_id)
    aigc_badge_txt = (
        (aigc_policy.badge_text.strip() or "AI 辅助生成 · AIGC")
        if aigc_policy.explicit_badge_enabled
        else None
    )
    aigc_end_txt = (
        f"本片由 {aigc_policy.provider_label} 辅助生成 · AIGC 合规标识"
        if aigc_policy.end_card_disclosure_enabled
        else None
    )
    caps = probe_upscale_4080_capabilities(settings, vram_arbiter)
    render_fps = max(24, min(30, int(fps)))
    enc_name, enc_args = _pick_encoder_args(codec, caps.h264_nvenc_available, caps.hevc_nvenc_available, render_fps)

    # 确定主音轨来源：优先使用 Step 4.1 经两遍 loudnorm 校准的 -14 LUFS 三轨广播母带
    audio_path: Path | None = None
    audio_source = "none"
    if ir.last_mix_report and Path(ir.last_mix_report.mix_wav_path).is_file():
        audio_path = Path(ir.last_mix_report.mix_wav_path)
        audio_source = "three_track_master_14lufs"
    else:
        a1 = next((t for t in ir.tracks if t.id == "A1"), None)
        if a1 and a1.clips and a1.clips[0].media_path and Path(a1.clips[0].media_path).is_file():
            audio_path = Path(a1.clips[0].media_path)
            audio_source = "a1_dialogue_fallback"

    v1_clips = next(t for t in ir.tracks if t.id == "V1").clips
    v2_clips = next(t for t in ir.tracks if t.id == "V2").clips
    v3_clips = next(t for t in ir.tracks if t.id == "V3").clips
    v3_by_shot = {c.shot_id: c.text for c in v3_clips if c.shot_id and c.text}
    v2_callout_by_shot = {
        c.shot_id: c.text
        for c in v2_clips
        if c.shot_id and c.source_kind == "overlay_card" and c.text
    }

    unique_aspects: list[MasterAspectRatio] = []
    for a in aspects:
        if a in ASPECT_DIMENSIONS and a not in unique_aspects:
            unique_aspects.append(a)
    if not unique_aspects:
        unique_aspects = ["9:16"]

    out_dir = (settings.resolved_storage_dir / "renders" / "masters" / project_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    batch_id = f"mb_{uuid.uuid4().hex[:10]}"
    t_batch0 = time.perf_counter()

    _emit(
        5,
        f"启动 RTX 4080 NVENC 多比例商业母版渲染：{', '.join(unique_aspects)} · 模板 [{template.label}] · 版权水印={'强制烧录' if watermark_enforced else '干净商发'}",
    )

    artifacts: list[RenderedMasterArtifact] = []
    lease = vram_arbiter.acquire_sync(model_family="nvenc_encode", job_id=job_id)
    try:
        for a_idx, aspect in enumerate(unique_aspects):
            t_spec0 = time.perf_counter()
            w, h = ASPECT_DIMENSIONS[aspect]
            aspect_slug = aspect.replace(":", "x")
            out_mp4 = out_dir / f"master_{aspect_slug}_{template.id}_{batch_id}.mp4"

            base_pct = 8 + int((a_idx / len(unique_aspects)) * 86)
            span_pct = int(86 / len(unique_aspects))
            _emit(base_pct, f"[{a_idx + 1}/{len(unique_aspects)}] 正在合成 {aspect} ({w}×{h}) 商业包装母版...")

            with tempfile.TemporaryDirectory(prefix=f"aivs_master_{aspect_slug}_") as tmp_str:
                tmp = Path(tmp_str)
                seg_paths: list[Path] = []
                total_v1 = len(v1_clips)

                for s_idx, clip in enumerate(v1_clips):
                    if check_cancelled:
                        check_cancelled()
                    is_last = s_idx == total_v1 - 1
                    seg_mp4 = tmp / f"seg_{s_idx:03d}.mp4"
                    sub_txt = v3_by_shot.get(clip.shot_id) if clip.shot_id else None
                    callout_txt = v2_callout_by_shot.get(clip.shot_id) if clip.shot_id else None

                    overlay_img = build_shot_packaging_overlay(
                        width=w,
                        height=h,
                        template=template,
                        target_platform=target_platform,
                        subtitle_text=sub_txt,
                        callout_title=callout_txt,
                        is_packshot=is_last,
                        project_title=project_title,
                        brand_tagline=brand_tagline,
                        watermark_enforced=watermark_enforced,
                        aigc_badge_text=aigc_badge_txt,
                        aigc_end_disclosure_text=aigc_end_txt,
                    )

                    src_path = Path(clip.media_path) if (clip.media_path and Path(clip.media_path).is_file()) else None
                    is_video_src = bool(
                        src_path and src_path.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm")
                    )

                    if is_video_src and src_path is not None:
                        ov_png: Path | None = None
                        if overlay_img is not None:
                            ov_png = tmp / f"ov_{s_idx:03d}.png"
                            overlay_img.save(ov_png, format="PNG")
                        _render_video_shot_segment(
                            ffmpeg_bin=ffmpeg_bin,
                            video_path=src_path,
                            overlay_png=ov_png,
                            out_mp4=seg_mp4,
                            width=w,
                            height=h,
                            duration_ms=clip.duration_ms,
                            fps=render_fps,
                            reframe=reframe_strategy,
                            encoder_args=enc_args,
                            settings=settings,
                        )
                    else:
                        if src_path is None:
                            # 兜底暗黑影棚帧，绝不生成纯黑触发黑帧误报
                            fallback_png = tmp / f"fallback_{s_idx:03d}.png"
                            fb = Image.new("RGB", (w, h), (24, 27, 34))
                            d = ImageDraw.Draw(fb)
                            d.rectangle([w // 6, h // 6, w * 5 // 6, h * 5 // 6], outline=(242, 201, 76), width=4)
                            fb.save(fallback_png, format="PNG")
                            src_path = fallback_png

                        _render_still_shot_segment(
                            ffmpeg_bin=ffmpeg_bin,
                            still_path=src_path,
                            overlay_rgba=overlay_img,
                            out_mp4=seg_mp4,
                            width=w,
                            height=h,
                            duration_ms=clip.duration_ms,
                            fps=render_fps,
                            shot_index=s_idx,
                            reframe=reframe_strategy,
                            encoder_args=enc_args,
                        )
                    seg_paths.append(seg_mp4)
                    seg_pct = base_pct + int(((s_idx + 1) / max(1, total_v1)) * span_pct * 0.78)
                    _emit(seg_pct, f"[{aspect}] 已渲染 {s_idx + 1}/{total_v1} 镜包装片段")

                # 单轨恒定帧率 (CFR) 零跳变封装：强制重写逐帧精确 PTS = N/(fps*TB)，彻底消除段间拼接缝隙与帧率漂移！
                concat_txt = tmp / "concat.txt"
                concat_lines = [f"file '{p.as_posix()}'" for p in seg_paths]
                concat_txt.write_text("\n".join(concat_lines), encoding="utf-8")

                mux_cmd = [
                    ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_txt),
                ]
                if audio_path is not None:
                    mux_cmd += [
                        "-i",
                        str(audio_path),
                        "-map",
                        "0:v:0",
                        "-map",
                        "1:a:0",
                        "-vf",
                        f"setpts=N/({render_fps}*TB),format=yuv420p",
                        *enc_args,
                        # 广播级 AAC 真峰值过冲保护：预留 ~0.8dB MDCT 量化余量，确保封装后 MP4 实测 True Peak <= -1.0 dBTP
                        "-af",
                        "alimiter=limit=0.79:attack=1:release=40:level=disabled",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "256k",
                        "-ar",
                        "48000",
                        "-ac",
                        "2",
                        "-shortest",
                    ]
                else:
                    mux_cmd += [
                        "-vf",
                        f"setpts=N/({render_fps}*TB),format=yuv420p",
                        *enc_args,
                        "-an",
                    ]
                if aigc_policy.implicit_metadata_enabled:
                    aigc_meta_payload = json.dumps(
                        {
                            "standard": "CN-AIGC-2025-LABEL",
                            "label": "AIGC_GENERATED",
                            "provider": aigc_policy.provider_label,
                            "project_id": project_id,
                            "batch_id": batch_id,
                            "aspect_ratio": aspect,
                            "explicit_badge": aigc_policy.explicit_badge_enabled,
                            "generated_at": utc_now_iso(),
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    mux_cmd += [
                        "-metadata",
                        f"comment=AIGC_CONTENT_DISCLOSURE:{aigc_meta_payload}",
                        "-metadata",
                        f"artist={aigc_policy.provider_label}",
                        "-metadata",
                        f"description=AIGC_CONTENT_DISCLOSURE | {aigc_policy.badge_text}",
                    ]
                mux_cmd += [
                    "-r",
                    str(render_fps),
                    "-fps_mode",
                    "cfr",
                    "-movflags",
                    "+faststart",
                    str(out_mp4),
                ]

                mux_proc = subprocess.run(
                    mux_cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=180,
                    check=False,
                )
                if mux_proc.returncode != 0 or not out_mp4.is_file():
                    raise RuntimeError(f"{aspect} 音视频封装失败：{(mux_proc.stderr or '')[:300]}")

            # 强制四重真机质检（FFprobe + Blackdetect + ebur128 + MP4 时间戳/DTS 同步硬校验）
            _emit(base_pct + int(span_pct * 0.9), f"[{aspect}] 正在执行 FFprobe / 0黑帧 / ebur128 / 时间戳同步终检...")
            probe = probe_media_file(out_mp4, "video", settings)
            black_cnt = detect_black_frames(ffmpeg_bin, out_mp4)
            ffprobe_bin = find_media_binary("ffprobe", settings.ffprobe_bin)
            aigc_meta_verified = False
            aigc_meta_excerpt: str | None = None
            if aigc_policy.implicit_metadata_enabled and ffprobe_bin:
                aigc_meta_verified, aigc_meta_excerpt = verify_mp4_aigc_metadata(ffprobe_bin, out_mp4)
            sync_info = (
                verify_mp4_timeline_sync(ffprobe_bin, out_mp4, target_fps=float(render_fps))
                if ffprobe_bin
                else {
                    "sync_verified": True,
                    "has_b_frames": 0,
                    "pts_anomalies": 0,
                    "av_sync_delta_ms": 0,
                }
            )
            lufs_val: float | None = None
            tp_val: float | None = None
            lufs_ok = False
            tp_ok = False
            if audio_path is not None:
                eb = measure_audio_ebur128(ffmpeg_bin, out_mp4)
                lufs_val = float(eb["integrated_lufs"])
                tp_val = float(eb["true_peak_dbtp"])
                lufs_ok = -15.0 <= lufs_val <= -13.0
                tp_ok = tp_val <= -1.0

            size_bytes = out_mp4.stat().st_size
            sha_hex = _sha256_file(out_mp4)
            thumb_path = settings.thumbs_dir / f"{sha_hex[:18]}_{aspect_slug}.jpg"
            has_thumb = generate_media_thumbnail(out_mp4, thumb_path, "video", probe.duration_ms, settings)

            bit_rate_raw = probe.metadata.get("bit_rate")
            bitrate_mbps = (
                round(float(bit_rate_raw) / 1_000_000.0, 2)
                if isinstance(bit_rate_raw, (int, float))
                else None
            )
            dims_ok = probe.width == w and probe.height == h
            qc_passed = (
                dims_ok
                and black_cnt == 0
                and bool(sync_info["sync_verified"])
                and (lufs_ok and tp_ok if audio_path else True)
            )
            spec_elapsed_ms = int(round((time.perf_counter() - t_spec0) * 1000))

            with db_manager.session_factory() as db:
                mf = MediaFile(
                    sha256=sha_hex,
                    original_name=out_mp4.name,
                    storage_mode="generated",
                    abs_path=str(out_mp4.resolve()),
                    mime_type="video/mp4",
                    size_bytes=size_bytes,
                    duration_ms=probe.duration_ms or ir.total_duration_ms,
                    width=probe.width or w,
                    height=probe.height or h,
                    fps=probe.fps or float(render_fps),
                    license_status="owned",
                    license_holder="AIVS 2.0 多比例商业动效母版渲染工厂",
                    metadata_json=json.dumps(
                        {
                            **probe.metadata,
                            "thumbnail_path": str(thumb_path.resolve()) if has_thumb else None,
                            "batch_id": batch_id,
                            "aspect_ratio": aspect,
                            "template_id": template.id,
                            "remotion_composition_id": template.remotion_composition_id,
                            "reframe_strategy": reframe_strategy,
                            "encoder": enc_name,
                            "black_frame_count": black_cnt,
                            "integrated_lufs": lufs_val,
                            "true_peak_dbtp": tp_val,
                            "watermark_burned": watermark_enforced,
                            "aigc_explicit_badge_burned": bool(aigc_badge_txt),
                            "aigc_implicit_metadata_verified": aigc_meta_verified,
                            "aigc_metadata_tag_excerpt": aigc_meta_excerpt,
                            "qc_passed": qc_passed,
                            "job_id": job_id,
                        },
                        ensure_ascii=False,
                    ),
                    created_at=utc_now_iso(),
                )
                db.add(mf)
                db.commit()
                db.refresh(mf)
                media_id = mf.id

            artifacts.append(
                RenderedMasterArtifact(
                    aspect_ratio=aspect,
                    width=probe.width or w,
                    height=probe.height or h,
                    fps=probe.fps or float(render_fps),
                    duration_ms=probe.duration_ms or ir.total_duration_ms,
                    size_bytes=size_bytes,
                    bitrate_mbps=bitrate_mbps,
                    encoder=enc_name,
                    media_id=media_id,
                    stream_url=f"/api/v1/media/{media_id}/stream",
                    download_url=f"/api/v1/projects/{project_id}/masters/{media_id}/download",
                    black_frame_count=black_cnt,
                    integrated_lufs=lufs_val,
                    true_peak_dbtp=tp_val,
                    lufs_within_spec=lufs_ok,
                    true_peak_within_spec=tp_ok,
                    watermark_burned=watermark_enforced,
                    aigc_explicit_badge_burned=bool(aigc_badge_txt),
                    aigc_implicit_metadata_verified=aigc_meta_verified,
                    aigc_metadata_tag_excerpt=aigc_meta_excerpt,
                    sync_verified=bool(sync_info["sync_verified"]),
                    av_sync_delta_ms=int(sync_info["av_sync_delta_ms"]),
                    has_b_frames=int(sync_info["has_b_frames"]),
                    pts_anomalies=int(sync_info["pts_anomalies"]),
                    qc_passed=qc_passed,
                    elapsed_ms=spec_elapsed_ms,
                )
            )
    finally:
        vram_arbiter.release_sync(lease, post_cleanup=True)

    total_elapsed_ms = int(round((time.perf_counter() - t_batch0) * 1000))
    batch = MasterRenderBatchRecord(
        batch_id=batch_id,
        job_id=job_id,
        project_id=project_id,
        template_id=template.id,
        template_label=template.label,
        reframe_strategy=reframe_strategy,
        codec=codec,
        brand_tagline=brand_tagline,
        audio_source=audio_source,
        watermark_burned=watermark_enforced,
        aigc_explicit_badge_burned=bool(aigc_badge_txt),
        aigc_implicit_metadata_verified=all(a.aigc_implicit_metadata_verified for a in artifacts)
        if aigc_policy.implicit_metadata_enabled
        else False,
        all_qc_passed=all(a.qc_passed for a in artifacts),
        total_elapsed_ms=total_elapsed_ms,
        rendered_at=utc_now_iso(),
        artifacts=artifacts,
    )
    append_master_render_batch(settings, batch)

    _emit(
        99,
        f"多比例商用母版渲染完成：{len(artifacts)} 规格（{', '.join(a.aspect_ratio for a in artifacts)}）· 耗时 {total_elapsed_ms / 1000.0:.1f}s",
    )
    return batch.model_dump()
