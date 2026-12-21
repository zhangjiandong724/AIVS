from __future__ import annotations

import json
import math
import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageFilter, ImageStat
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.animatic_renderer import PlatformSafeZoneSpec, get_safe_zone_spec
from app.core.budget import BudgetReservationRegistry, assert_within_budget_cap
from app.core.compliance import evaluate_compliance_gate
from app.core.config import Settings
from app.core.errors import BudgetExceededError, ConflictError, NotFoundError
from app.core.job_engine import JobEngine
from app.core.master_packager import load_master_render_batches
from app.core.media_probe import find_media_binary
from app.core.timeline_mixer import (
    AIVSTimelineIR,
    TimelineClipIR,
    compile_project_timeline_ir,
    load_saved_timeline_ir,
    measure_audio_ebur128,
    save_timeline_ir,
)
from app.models.domain import BibleAsset, MediaFile, PlanVersion, Project, Shot, utc_now_iso
from app.providers.registry import ProviderRegistry

QCIssueSeverity = Literal["critical", "warning", "info"]
QCLayer = Literal[
    "hard_probe",
    "hard_safe_zone",
    "hard_audio",
    "hard_ocr_sharpness",
    "hard_compliance",
    "soft_vlm_anchor",
]
QCReworkActionType = Literal[
    "regenerate_shot_takes",
    "fix_subtitle_safe_zone",
    "remix_three_track_audio",
    "rerender_master",
    "verify_media_license",
]
ShotQCStatus = Literal["pass", "warn", "fail"]


# ============================================================================
# 1. 强 Schema 数据契约
# ============================================================================
class QCIssueItem(BaseModel):
    issue_id: str
    code: str
    layer: QCLayer
    severity: QCIssueSeverity
    shot_id: str | None = None
    shot_index: int | None = None
    clip_id: str | None = None
    title: str
    detail: str
    measured_value: str
    threshold: str
    recommended_action: QCReworkActionType
    auto_fixable: bool = True
    rework_task_id: str | None = None


class ShotQCScoreCard(BaseModel):
    shot_id: str | None = None
    shot_index: int
    clip_id: str
    label: str
    source_kind: str
    duration_ms: int
    media_path: str | None = None
    black_frame_count: int = 0
    black_duration_sec: float = 0.0
    freeze_frame_count: int = 0
    mean_luma: float = 0.0
    p95_luma: float = 0.0
    sharpness_score: float = 0.0
    anchor_consistency_score: float = 0.0
    visual_quality_score: float = 0.0
    subtitle_clip_id: str | None = None
    subtitle_text: str | None = None
    subtitle_y_norm: float | None = None
    subtitle_safe_zone_ok: bool = True
    overall_score: float = 0.0
    status: ShotQCStatus = "pass"
    vlm_comment: str = ""
    issue_ids: list[str] = Field(default_factory=list)


class AudioMasterQCSummary(BaseModel):
    checked: bool = False
    audio_source: str = "none"
    integrated_lufs: float | None = None
    true_peak_dbtp: float | None = None
    lufs_within_spec: bool = False
    true_peak_within_spec: bool = False
    master_sync_verified: bool | None = None
    master_black_frames: int = 0
    passed: bool = False
    note: str = ""


class QCReworkTaskRecord(BaseModel):
    task_id: str
    project_id: str
    report_id: str
    issue_id: str | None = None
    shot_id: str | None = None
    shot_index: int | None = None
    action: QCReworkActionType
    status: Literal["completed", "dispatched", "queued_ticket"]
    job_id: str | None = None
    summary: str
    before_value: str | None = None
    after_value: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)


class QCReportRecord(BaseModel):
    report_id: str
    project_id: str
    project_title: str
    target_platform: str
    platform_label: str
    safe_zone_spec: PlatformSafeZoneSpec
    overall_passed: bool
    overall_score: float
    hard_gate_passed: bool
    soft_vlm_score: float
    total_shots: int
    passed_shots: int
    warn_shots: int
    failed_shots: int
    critical_count: int
    warning_count: int
    audio_summary: AudioMasterQCSummary
    ocr_engine: str
    vlm_engine: str
    issues: list[QCIssueItem] = Field(default_factory=list)
    shots: list[ShotQCScoreCard] = Field(default_factory=list)
    elapsed_ms: int = 0
    created_at: str = Field(default_factory=utc_now_iso)


class QCOverviewResponse(BaseModel):
    project_id: str
    project_title: str
    target_platform: str
    platform_label: str
    has_timeline_ir: bool
    latest_report: QCReportRecord | None = None
    history: list[QCReportRecord] = Field(default_factory=list)
    rework_tasks: list[QCReworkTaskRecord] = Field(default_factory=list)


# ============================================================================
# 2. 持久化存储（QC 报告台账 + 局部返工工单）
# ============================================================================
def _qc_reports_path(settings: Settings, project_id: str) -> Path:
    d = settings.resolved_storage_dir / "qc_reports"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{project_id}.json"


def _qc_rework_path(settings: Settings, project_id: str) -> Path:
    d = settings.resolved_storage_dir / "qc_reworks"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{project_id}.json"


def load_qc_reports(settings: Settings, project_id: str) -> list[QCReportRecord]:
    p = _qc_reports_path(settings, project_id)
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return [QCReportRecord.model_validate(x) for x in raw]
    except Exception:
        return []


def save_qc_reports(settings: Settings, project_id: str, items: list[QCReportRecord]) -> None:
    p = _qc_reports_path(settings, project_id)
    p.write_text(json.dumps([x.model_dump() for x in items[:15]], ensure_ascii=False, indent=2), encoding="utf-8")


def append_qc_report(settings: Settings, rec: QCReportRecord) -> None:
    items = load_qc_reports(settings, rec.project_id)
    items.insert(0, rec)
    save_qc_reports(settings, rec.project_id, items)


def load_qc_rework_tasks(settings: Settings, project_id: str) -> list[QCReworkTaskRecord]:
    p = _qc_rework_path(settings, project_id)
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return [QCReworkTaskRecord.model_validate(x) for x in raw]
    except Exception:
        return []


def append_qc_rework_task(settings: Settings, task: QCReworkTaskRecord) -> None:
    items = load_qc_rework_tasks(settings, task.project_id)
    items.insert(0, task)
    p = _qc_rework_path(settings, task.project_id)
    p.write_text(json.dumps([x.model_dump() for x in items[:30]], ensure_ascii=False, indent=2), encoding="utf-8")


# ============================================================================
# 3. 物理硬检探针（黑帧 / 冻帧 / 抽帧 / 锐度 / 锚图视觉一致性）
# ============================================================================
_BLACK_DUR_RE = re.compile(r"black_duration:([0-9.]+)")
_FREEZE_DUR_RE = re.compile(r"freeze_duration:([0-9.]+)")


def _probe_video_black_and_freeze(
    ffmpeg_bin: str | None,
    video_path: Path,
    duration_ms: int,
) -> tuple[int, float, int]:
    """对单条视频镜头同时执行 FFmpeg blackdetect 与 freezedetect 物理探测。"""
    if not ffmpeg_bin or not video_path.is_file():
        return 0, 0.0, 0

    black_count = 0
    black_dur = 0.0
    try:
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-i",
                str(video_path),
                "-vf",
                "blackdetect=d=0.10:pix_th=0.10",
                "-an",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        stderr = proc.stderr or ""
        matches = _BLACK_DUR_RE.findall(stderr)
        black_count = len(matches)
        black_dur = round(sum(float(x) for x in matches), 3)
    except Exception:
        pass

    freeze_count = 0
    if duration_ms >= 1600:
        try:
            proc_f = subprocess.run(
                [
                    ffmpeg_bin,
                    "-hide_banner",
                    "-i",
                    str(video_path),
                    "-vf",
                    "freezedetect=n=-60dB:d=1.2",
                    "-an",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            f_matches = _FREEZE_DUR_RE.findall(proc_f.stderr or "")
            # 仅当非全黑且冻帧占比超过镜头时长 85% 时判定为严重静帧卡顿
            freeze_dur = sum(float(x) for x in f_matches)
            if f_matches and black_count == 0 and freeze_dur >= max(1.2, (duration_ms / 1000.0) * 0.85):
                freeze_count = len(f_matches)
        except Exception:
            pass

    return black_count, black_dur, freeze_count


def _extract_sample_image(ffmpeg_bin: str | None, media_path: Path, tmp_dir: Path, tag: str) -> Image.Image | None:
    if not media_path.is_file():
        return None
    suffix = media_path.suffix.lower()
    if suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        try:
            with Image.open(media_path) as im:
                return im.convert("RGB").copy()
        except Exception:
            return None

    if not ffmpeg_bin:
        return None
    out_jpg = tmp_dir / f"{tag}.jpg"
    try:
        # 优先抽取 0.45 秒处稳定画面，若短片则回退首帧
        subprocess.run(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-y",
                "-ss",
                "0.45",
                "-i",
                str(media_path),
                "-frames:v",
                "1",
                "-q:v",
                "3",
                str(out_jpg),
            ],
            capture_output=True,
            timeout=15,
            check=False,
        )
        if not out_jpg.is_file() or out_jpg.stat().st_size < 100:
            subprocess.run(
                [
                    ffmpeg_bin,
                    "-hide_banner",
                    "-y",
                    "-i",
                    str(media_path),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "3",
                    str(out_jpg),
                ],
                capture_output=True,
                timeout=15,
                check=False,
            )
        if out_jpg.is_file():
            with Image.open(out_jpg) as im:
                return im.convert("RGB").copy()
    except Exception:
        return None
    return None


def _analyze_frame_metrics(im: Image.Image) -> tuple[float, float, float, float]:
    """
    计算画面物理统计特征：
    - mean_luma: 平均亮度 (0..255)
    - p95_luma: 95 分位亮度 (用于精准识别黑帧，避免暗黑影棚正常画面被误判)
    - sharpness_score: 基于高频边缘梯度的清晰度/文字防糊分 (0..100)
    - visual_quality_score: 曝光 + 对比度 + 清晰度综合画面质量分 (0..100)
    """
    small = im.resize((128, 128), Image.Resampling.BILINEAR)
    gray = small.convert("L")
    raw_px = gray.get_flattened_data() if hasattr(gray, "get_flattened_data") else gray.getdata()
    pixels = sorted(raw_px)
    n = len(pixels)
    mean_luma = sum(pixels) / max(1, n)
    p95_luma = float(pixels[min(n - 1, int(n * 0.95))])
    p10_luma = float(pixels[min(n - 1, int(n * 0.10))])
    dyn_range = max(0.0, p95_luma - p10_luma)

    # 拉普拉斯/边缘滤波测量文字与纹理锐度
    edges = gray.filter(ImageFilter.FIND_EDGES)
    edge_stat = ImageStat.Stat(edges)
    edge_mean = float(edge_stat.mean[0]) if edge_stat.mean else 0.0
    # 商业清晰画面 edge_mean 通常在 14..55，映射到 0..100
    sharpness = max(0.0, min(100.0, (edge_mean / 32.0) * 100.0))

    # 全黑/过曝强惩罚
    if mean_luma < 12.0 and p95_luma < 24.0:
        return round(mean_luma, 2), round(p95_luma, 2), round(sharpness, 1), 8.0
    exposure_score = 100.0
    if mean_luma < 18.0:
        exposure_score = max(35.0, (mean_luma / 18.0) * 82.0)
    elif mean_luma > 235.0:
        exposure_score = max(35.0, ((255.0 - mean_luma) / 20.0) * 82.0)
    contrast_score = min(100.0, (dyn_range / 110.0) * 100.0)

    visual_q = 0.40 * exposure_score + 0.30 * contrast_score + 0.30 * max(40.0, sharpness)
    return round(mean_luma, 2), round(p95_luma, 2), round(sharpness, 1), round(max(0.0, min(100.0, visual_q)), 1)


def _compute_anchor_similarity(sample_im: Image.Image, anchor_images: list[Image.Image]) -> float:
    """
    零网络确定性视觉裁判：计算镜头抽帧与项目锁定圣经锚图的最佳视觉一致度（0..100）：
    - 融合 RGB 16-bin 直方图巴氏系数（色彩氛围/打光一致性）与 32x32 灰度结构相关度。
    """
    if not anchor_images:
        return 84.0

    def _hist_norm(img: Image.Image) -> list[float]:
        rgb = img.resize((64, 64), Image.Resampling.BILINEAR).convert("RGB")
        h = rgb.histogram()  # 768 bins (R256 + G256 + B256)
        # 压缩为 3*16=48 bins 抵抗微小曝光波动
        bins: list[float] = []
        for ch in range(3):
            base = ch * 256
            for b in range(16):
                bins.append(float(sum(h[base + b * 16 : base + (b + 1) * 16])))
        tot = sum(bins) or 1.0
        return [v / tot for v in bins]

    def _gray_vec(img: Image.Image) -> list[float]:
        g = img.resize((32, 32), Image.Resampling.BILINEAR).convert("L")
        raw = g.get_flattened_data() if hasattr(g, "get_flattened_data") else g.getdata()
        return [float(p) for p in raw]

    s_hist = _hist_norm(sample_im)
    s_vec = _gray_vec(sample_im)
    s_mean = sum(s_vec) / len(s_vec)
    s_var = sum((x - s_mean) ** 2 for x in s_vec)

    best_score = 0.0
    for anc in anchor_images:
        a_hist = _hist_norm(anc)
        # 巴氏系数 [0..1]
        bc = sum(math.sqrt(max(0.0, p * q)) for p, q in zip(s_hist, a_hist))
        # 结构皮尔逊相关 [-1..1] -> [0..1]
        a_vec = _gray_vec(anc)
        a_mean = sum(a_vec) / len(a_vec)
        a_var = sum((x - a_mean) ** 2 for x in a_vec)
        if s_var > 1e-3 and a_var > 1e-3:
            cov = sum((x - s_mean) * (y - a_mean) for x, y in zip(s_vec, a_vec))
            corr = max(-1.0, min(1.0, cov / math.sqrt(s_var * a_var)))
            struct_sim = (corr + 1.0) / 2.0
        else:
            struct_sim = 0.25 if (s_var <= 1e-3 and a_var > 1e-3) else 0.85

        score = (0.68 * bc + 0.32 * struct_sim) * 100.0
        if score > best_score:
            best_score = score

    return round(max(0.0, min(100.0, best_score)), 1)


def _load_project_anchor_images(db: Session, project_id: str) -> list[Image.Image]:
    assets = (
        db.execute(select(BibleAsset).where(BibleAsset.project_id == project_id))
        .scalars()
        .all()
    )
    media_ids: list[str] = []
    # 优先 product / character 锁定圣经锚图
    assets_sorted = sorted(
        assets,
        key=lambda a: (0 if a.locked else 1, 0 if a.asset_type == "product" else 1),
    )
    for a in assets_sorted:
        try:
            ids = json.loads(a.anchor_media_ids_json or "[]")
            if isinstance(ids, list):
                for mid in ids:
                    if isinstance(mid, str) and mid not in media_ids:
                        media_ids.append(mid)
        except Exception:
            continue

    images: list[Image.Image] = []
    if not media_ids:
        return images
    mfs = db.execute(select(MediaFile).where(MediaFile.id.in_(media_ids))).scalars().all()
    for mf in mfs[:6]:
        p = Path(mf.abs_path)
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            try:
                with Image.open(p) as im:
                    images.append(im.convert("RGB").copy())
            except Exception:
                continue
    return images


# ============================================================================
# 4. 字幕安全区手动微调接口（同时支持工作台调位与红队测试）
# ============================================================================
def update_timeline_subtitle_position(
    db: Session,
    *,
    settings: Settings,
    project_id: str,
    shot_id: str | None = None,
    clip_id: str | None = None,
    safe_zone_y_norm: float,
) -> dict[str, Any]:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    ir = load_saved_timeline_ir(settings, project.id)
    if ir is None:
        ir = compile_project_timeline_ir(db, project=project, settings=settings, auto_populate_sfx=True)

    v3 = next((t for t in ir.tracks if t.id == "V3"), None)
    if not v3 or not v3.clips:
        raise NotFoundError("V3 字幕轨道", project_id)

    target: TimelineClipIR | None = None
    for c in v3.clips:
        if clip_id and c.clip_id == clip_id:
            target = c
            break
        if shot_id and c.shot_id == shot_id:
            target = c
            break
    if target is None:
        raise NotFoundError("目标字幕片段", clip_id or shot_id or "")

    before = target.safe_zone_y_norm
    target.safe_zone_y_norm = round(max(0.02, min(0.98, float(safe_zone_y_norm))), 4)
    save_timeline_ir(settings, ir)
    return {
        "project_id": project.id,
        "clip_id": target.clip_id,
        "shot_id": target.shot_id,
        "text": target.text,
        "before_y_norm": before,
        "after_y_norm": target.safe_zone_y_norm,
    }


# ============================================================================
# 5. 双层自动质检主引擎（Hard Gate + Soft VLM Judge）
# ============================================================================
def run_project_dual_layer_qc(
    db: Session,
    *,
    settings: Settings,
    project_id: str,
    refresh_timeline_if_missing: bool = True,
) -> QCReportRecord:
    """
    执行 AIVS 2.0 Phase 4 Step 4.4 双层自动 QC 质检门禁：
    - Layer 1 硬检：逐镜 FFmpeg blackdetect + 像素亮度核验 / freezedetect / ebur128 (-14±1 LUFS & ≤-1 dBTP)
      / 平台安全区（抖音/视频号/小红书/YouTube）几何碰撞 / 锐度与产品清晰度 / 版权合规门禁；
    - Layer 2 软检：抽帧比对锁定圣经锚图的真实视觉一致性与构图打分，精准定位违规镜号并生成可一键执行的单镜局部返工建议。
    """
    started = time.perf_counter()
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)

    ir = load_saved_timeline_ir(settings, project.id)
    if ir is None and refresh_timeline_if_missing:
        ir = compile_project_timeline_ir(db, project=project, settings=settings, auto_populate_sfx=True)

    v1 = next((t for t in ir.tracks if t.id == "V1"), None) if ir else None
    if not ir or not v1 or not v1.clips:
        raise ConflictError(
            "当前项目尚未编译 6 轨 Timeline IR（无 V1 镜头片段），无法执行双层自动 QC 质检。",
            detail={"reason": "NO_TIMELINE_CLIPS"},
        )

    safe_spec = get_safe_zone_spec(project.target_platform)
    ffmpeg_bin = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    anchor_images = _load_project_anchor_images(db, project.id)

    # 预构建 V3 字幕映射（优先按 shot_id，次选时间重叠）
    v3 = next((t for t in ir.tracks if t.id == "V3"), None)
    sub_by_shot: dict[str, TimelineClipIR] = {}
    if v3:
        for sc in v3.clips:
            if sc.shot_id and sc.shot_id not in sub_by_shot:
                sub_by_shot[sc.shot_id] = sc

    # 查询数据库 Shot 顺序号以便精确标明第几镜
    shot_order_map: dict[str, int] = {}
    if project.active_plan_version_id:
        db_shots = (
            db.execute(select(Shot).where(Shot.plan_version_id == project.active_plan_version_id))
            .scalars()
            .all()
        )
        for s in db_shots:
            shot_order_map[s.id] = int(s.order_index) + 1

    issues: list[QCIssueItem] = []
    shot_cards: list[ShotQCScoreCard] = []

    def _add_issue(**kwargs: Any) -> str:
        iid = f"qci_{uuid.uuid4().hex[:8]}"
        issues.append(QCIssueItem(issue_id=iid, **kwargs))
        return iid

    with tempfile.TemporaryDirectory(prefix="aivs_qc_") as td:
        tmp_dir = Path(td)
        for idx, clip in enumerate(v1.clips, start=1):
            shot_idx = shot_order_map.get(clip.shot_id or "", idx)
            mpath = Path(clip.media_path) if clip.media_path else None
            is_video = bool(mpath and mpath.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm"))
            shot_issue_ids: list[str] = []

            black_count = 0
            black_dur = 0.0
            freeze_count = 0
            mean_luma = 0.0
            p95_luma = 0.0
            sharpness = 0.0
            visual_q = 0.0
            anchor_sim = 0.0

            if not mpath or not mpath.is_file():
                iid = _add_issue(
                    code="MISSING_SHOT_MEDIA",
                    layer="hard_probe",
                    severity="critical",
                    shot_id=clip.shot_id,
                    shot_index=shot_idx,
                    clip_id=clip.clip_id,
                    title=f"第 #{shot_idx} 镜物理素材缺失",
                    detail=f"时间轴引用的镜头媒体文件不存在：{clip.media_path or '未绑定'}",
                    measured_value="文件缺失",
                    threshold="本地物理文件完整可读",
                    recommended_action="regenerate_shot_takes",
                    auto_fixable=True,
                )
                shot_issue_ids.append(iid)
            else:
                if is_video:
                    black_count, black_dur, freeze_count = _probe_video_black_and_freeze(
                        ffmpeg_bin, mpath, clip.duration_ms
                    )
                sample_im = _extract_sample_image(ffmpeg_bin, mpath, tmp_dir, f"s{shot_idx}")
                if sample_im is not None:
                    mean_luma, p95_luma, sharpness, visual_q = _analyze_frame_metrics(sample_im)
                    anchor_sim = _compute_anchor_similarity(sample_im, anchor_images)
                    # 纯黑图或极短黑片补兜底：像素均值 < 12 且 95% 像素 < 22 直接判定黑帧！
                    if mean_luma < 12.0 and p95_luma < 22.0 and black_count == 0:
                        black_count = 1
                        black_dur = round(clip.duration_ms / 1000.0, 2)
                else:
                    iid = _add_issue(
                        code="UNDECODABLE_MEDIA",
                        layer="hard_probe",
                        severity="critical",
                        shot_id=clip.shot_id,
                        shot_index=shot_idx,
                        clip_id=clip.clip_id,
                        title=f"第 #{shot_idx} 镜视频/图像无法解码",
                        detail=f"FFmpeg/Pillow 无法从 {mpath.name} 抽取有效画面帧。",
                        measured_value="解码失败",
                        threshold="首帧/中点帧可正常解码",
                        recommended_action="regenerate_shot_takes",
                        auto_fixable=True,
                    )
                    shot_issue_ids.append(iid)

                # 硬检 1：黑帧检测
                if black_count > 0:
                    iid = _add_issue(
                        code="BLACK_FRAME_DETECTED",
                        layer="hard_probe",
                        severity="critical",
                        shot_id=clip.shot_id,
                        shot_index=shot_idx,
                        clip_id=clip.clip_id,
                        title=f"第 #{shot_idx} 镜检出黑帧/死黑画面",
                        detail=(
                            f"FFmpeg blackdetect 与像素亮度复核发现第 #{shot_idx} 镜（{clip.label}）存在 "
                            f"{black_count} 段黑帧（累计 {black_dur:.2f}s，均值亮度 {mean_luma:.1f} / P95 {p95_luma:.1f}），"
                            "严禁交付客户，请一键局部重抽该镜。"
                        ),
                        measured_value=f"{black_count} 段黑帧 ({black_dur:.2f}s, Luma={mean_luma:.1f})",
                        threshold="0 黑帧且有效画面亮度 P95 ≥ 22",
                        recommended_action="regenerate_shot_takes",
                        auto_fixable=True,
                    )
                    shot_issue_ids.append(iid)

                # 硬检 2：视频冻帧检测
                if freeze_count > 0:
                    iid = _add_issue(
                        code="FREEZE_FRAME_DETECTED",
                        layer="hard_probe",
                        severity="warning",
                        shot_id=clip.shot_id,
                        shot_index=shot_idx,
                        clip_id=clip.clip_id,
                        title=f"第 #{shot_idx} 镜存在长时间画面静止冻帧",
                        detail=f"FFmpeg freezedetect 检出第 #{shot_idx} 镜视频画面冻结（{freeze_count} 处），建议重抽增加运镜动态。",
                        measured_value=f"{freeze_count} 处冻帧",
                        threshold="动态视频无 ≥85% 时长静止冻帧",
                        recommended_action="regenerate_shot_takes",
                        auto_fixable=True,
                    )
                    shot_issue_ids.append(iid)

                # 硬检 3：产品纹理/文字糊化检测（排除已报黑帧的镜头）
                if black_count == 0 and sample_im is not None and sharpness < 11.0:
                    iid = _add_issue(
                        code="PRODUCT_OCR_BLUR_DISTORTION",
                        layer="hard_ocr_sharpness",
                        severity="warning",
                        shot_id=clip.shot_id,
                        shot_index=shot_idx,
                        clip_id=clip.clip_id,
                        title=f"第 #{shot_idx} 镜产品细节与文字边缘疑似糊化畸变",
                        detail=(
                            f"边缘梯度锐度仅 {sharpness:.1f}/100，低于商业产品特写清晰度红线（≥ 11.0），"
                            "可能导致品牌商标/机身文字涂抹失真。"
                        ),
                        measured_value=f"锐度 {sharpness:.1f}/100",
                        threshold="锐度 ≥ 11.0",
                        recommended_action="regenerate_shot_takes",
                        auto_fixable=True,
                    )
                    shot_issue_ids.append(iid)

                # 软检：圣经锚图一致性漂移检测（排除黑帧）
                if black_count == 0 and anchor_images and anchor_sim < 40.0:
                    iid = _add_issue(
                        code="ANCHOR_DRIFT_WARNING",
                        layer="soft_vlm_anchor",
                        severity="warning",
                        shot_id=clip.shot_id,
                        shot_index=shot_idx,
                        clip_id=clip.clip_id,
                        title=f"第 #{shot_idx} 镜与圣经锚图视觉一致性偏低",
                        detail=(
                            f"锚图视觉裁判评分 {anchor_sim:.1f}/100，色温/材质影调与项目锁定圣经资产存在明显漂移，"
                            "建议锁定首尾帧锚图后局部重抽。"
                        ),
                        measured_value=f"锚图一致度 {anchor_sim:.1f}/100",
                        threshold="一致度 ≥ 40.0/100",
                        recommended_action="regenerate_shot_takes",
                        auto_fixable=True,
                    )
                    shot_issue_ids.append(iid)

            # 硬检 4：平台安全区字幕几何碰撞检测
            sub_clip = sub_by_shot.get(clip.shot_id or "")
            if sub_clip is None and v3:
                clip_mid = clip.timeline_start_ms + clip.duration_ms // 2
                sub_clip = next(
                    (
                        sc
                        for sc in v3.clips
                        if sc.timeline_start_ms <= clip_mid <= (sc.timeline_start_ms + sc.duration_ms)
                    ),
                    None,
                )

            sub_safe_ok = True
            sub_y: float | None = None
            sub_txt: str | None = None
            sub_cid: str | None = None
            if sub_clip and (sub_clip.text or "").strip():
                sub_cid = sub_clip.clip_id
                sub_txt = sub_clip.text.strip()
                sub_y = float(
                    sub_clip.safe_zone_y_norm
                    if sub_clip.safe_zone_y_norm is not None
                    else (safe_spec.subtitle_y_start + safe_spec.subtitle_y_end) / 2.0
                )
                half_box = 0.025
                hits_bottom = (sub_y + half_box) > safe_spec.bottom_blocked_start
                hits_top = (sub_y - half_box) < safe_spec.top_blocked_end
                if hits_bottom or hits_top:
                    sub_safe_ok = False
                    zone_desc = (
                        f"{safe_spec.label}底部遮挡区 [y ≥ {safe_spec.bottom_blocked_start:.2f}]"
                        if hits_bottom
                        else f"{safe_spec.label}顶部状态栏遮挡区 [y ≤ {safe_spec.top_blocked_end:.2f}]"
                    )
                    iid = _add_issue(
                        code="SAFE_ZONE_SUBTITLE_BLOCKED",
                        layer="hard_safe_zone",
                        severity="critical",
                        shot_id=clip.shot_id,
                        shot_index=shot_idx,
                        clip_id=sub_cid,
                        title=f"第 #{shot_idx} 镜字幕落入{safe_spec.label}遮挡禁区",
                        detail=(
                            f"字幕「{sub_txt[:22]}」中心 Y={sub_y:.3f}（底沿 {sub_y + half_box:.3f}）"
                            f"已侵入{zone_desc}！请一键将第 #{shot_idx} 镜字幕归位至安全带 "
                            f"[{safe_spec.subtitle_y_start:.2f}..{safe_spec.subtitle_y_end:.2f}]。"
                        ),
                        measured_value=f"y={sub_y:.3f}",
                        threshold=f"安全带 [{safe_spec.subtitle_y_start:.2f}..{safe_spec.subtitle_y_end:.2f}] (底禁区 ≥ {safe_spec.bottom_blocked_start:.2f})",
                        recommended_action="fix_subtitle_safe_zone",
                        auto_fixable=True,
                    )
                    shot_issue_ids.append(iid)

            # 综合镜头得分与 VLM 评语
            has_crit = any(
                iss.severity == "critical" for iss in issues if iss.issue_id in shot_issue_ids
            )
            has_warn = any(
                iss.severity == "warning" for iss in issues if iss.issue_id in shot_issue_ids
            )
            raw_score = 0.50 * anchor_sim + 0.50 * visual_q
            if black_count > 0:
                overall_s = min(15.0, raw_score * 0.2)
            elif not sub_safe_ok:
                overall_s = min(48.0, raw_score * 0.6)
            elif has_crit:
                overall_s = min(35.0, raw_score * 0.45)
            elif has_warn:
                overall_s = min(76.0, raw_score * 0.88)
            else:
                overall_s = raw_score

            st: ShotQCStatus = "fail" if has_crit else ("warn" if has_warn else "pass")
            if black_count > 0:
                comment = f"严重缺陷：检出黑帧（Luma={mean_luma:.1f}），必须局部重抽替换第 #{shot_idx} 镜。"
            elif not sub_safe_ok:
                comment = f"构图通过，但字幕坐标 y={sub_y:.3f} 落入{safe_spec.label}遮挡区，支持一键零成本安全区归位。"
            elif has_warn:
                comment = f"画质基本可用，建议微调细节（锚图一致度 {anchor_sim:.0f} / 锐度 {sharpness:.0f}）。"
            else:
                comment = (
                    f"通过：影棚曝光与对比度均衡（均值亮度 {mean_luma:.0f}），"
                    f"与锁定圣经锚图高度一致（{anchor_sim:.0f}/100），字幕严格落入{safe_spec.label}安全区。"
                )

            shot_cards.append(
                ShotQCScoreCard(
                    shot_id=clip.shot_id,
                    shot_index=shot_idx,
                    clip_id=clip.clip_id,
                    label=clip.label,
                    source_kind=clip.source_kind,
                    duration_ms=clip.duration_ms,
                    media_path=clip.media_path,
                    black_frame_count=black_count,
                    black_duration_sec=black_dur,
                    freeze_frame_count=freeze_count,
                    mean_luma=mean_luma,
                    p95_luma=p95_luma,
                    sharpness_score=sharpness,
                    anchor_consistency_score=anchor_sim,
                    visual_quality_score=visual_q,
                    subtitle_clip_id=sub_cid,
                    subtitle_text=sub_txt,
                    subtitle_y_norm=sub_y,
                    subtitle_safe_zone_ok=sub_safe_ok,
                    overall_score=round(overall_s, 1),
                    status=st,
                    vlm_comment=comment,
                    issue_ids=shot_issue_ids,
                )
            )

    # 硬检 5：广播音频响度 (-14 ± 1.0 LUFS / True Peak ≤ -1.0 dBTP) 与多比例母版同步态
    audio_summary = AudioMasterQCSummary()
    batches = load_master_render_batches(settings, project.id)
    latest_batch = batches[0] if batches else None
    if latest_batch and latest_batch.artifacts:
        art = latest_batch.artifacts[0]
        lufs_ok = bool(art.lufs_within_spec)
        tp_ok = bool(art.true_peak_within_spec)
        sync_ok = bool(art.sync_verified)
        audio_summary = AudioMasterQCSummary(
            checked=True,
            audio_source=f"master_mp4_{art.aspect_ratio}",
            integrated_lufs=art.integrated_lufs,
            true_peak_dbtp=art.true_peak_dbtp,
            lufs_within_spec=lufs_ok,
            true_peak_within_spec=tp_ok,
            master_sync_verified=sync_ok,
            master_black_frames=art.black_frame_count,
            passed=(lufs_ok and tp_ok and sync_ok and art.black_frame_count == 0),
            note=f"最新母版批次 {latest_batch.batch_id} ({art.aspect_ratio}) 实测 {art.integrated_lufs} LUFS / {art.true_peak_dbtp} dBTP",
        )
    elif ir.last_mix_report is not None:
        mr = ir.last_mix_report
        audio_summary = AudioMasterQCSummary(
            checked=True,
            audio_source="three_track_master_wav",
            integrated_lufs=mr.integrated_lufs,
            true_peak_dbtp=mr.true_peak_dbtp,
            lufs_within_spec=mr.lufs_within_spec,
            true_peak_within_spec=mr.true_peak_within_spec,
            master_sync_verified=None,
            master_black_frames=0,
            passed=(mr.lufs_within_spec and mr.true_peak_within_spec),
            note=f"三轨母带 WAV 实测 {mr.integrated_lufs} LUFS / {mr.true_peak_dbtp} dBTP（闪避深度 {mr.bgm_ducking_depth_db} dB）",
        )
    else:
        # 尝试直接对 A1 配音实时测 ebur128
        a1 = next((t for t in ir.tracks if t.id == "A1"), None)
        if a1 and a1.clips and a1.clips[0].media_path and Path(a1.clips[0].media_path).is_file() and ffmpeg_bin:
            try:
                m = measure_audio_ebur128(ffmpeg_bin, Path(a1.clips[0].media_path))
                lufs = float(m["integrated_lufs"])
                tp = float(m["true_peak_dbtp"])
                lufs_ok = -15.0 <= lufs <= -13.0
                tp_ok = tp <= -1.0
                audio_summary = AudioMasterQCSummary(
                    checked=True,
                    audio_source="a1_raw_voice_probe",
                    integrated_lufs=lufs,
                    true_peak_dbtp=tp,
                    lufs_within_spec=lufs_ok,
                    true_peak_within_spec=tp_ok,
                    passed=(lufs_ok and tp_ok),
                    note=f"尚未混音三轨母带，已实时抽测 A1 原声：{lufs} LUFS / {tp} dBTP",
                )
            except Exception:
                pass

    if audio_summary.checked and not (audio_summary.lufs_within_spec and audio_summary.true_peak_within_spec):
        _add_issue(
            code="AUDIO_LOUDNESS_OUT_OF_SPEC",
            layer="hard_audio",
            severity="critical",
            title="音频响度或真峰值超出广播商业红线",
            detail=(
                f"实测响度 {audio_summary.integrated_lufs} LUFS / True Peak {audio_summary.true_peak_dbtp} dBTP，"
                "未满足 -15.0 ~ -13.0 LUFS 且 ≤ -1.0 dBTP 标准，请一键重新执行三轨 -14 LUFS 混音。"
            ),
            measured_value=f"{audio_summary.integrated_lufs} LUFS / {audio_summary.true_peak_dbtp} dBTP",
            threshold="-15.0 ~ -13.0 LUFS 且 ≤ -1.0 dBTP",
            recommended_action="remix_three_track_audio",
            auto_fixable=True,
        )
    elif not audio_summary.checked:
        _add_issue(
            code="AUDIO_MASTER_NOT_MIXED",
            layer="hard_audio",
            severity="warning",
            title="尚未生成三轨 -14 LUFS 广播混音母带",
            detail="建议在交付前一键执行三轨闪避混音以锁定全片响度与防削波。",
            measured_value="未混音",
            threshold="-14 ± 1.0 LUFS 三轨母带",
            recommended_action="remix_three_track_audio",
            auto_fixable=True,
        )

    # 硬检 6：物理版权合规核验
    gate = evaluate_compliance_gate(db, project)
    if gate.watermark_enforced:
        _add_issue(
            code="UNLICENSED_MEDIA_PRESENT",
            layer="hard_compliance",
            severity="warning",
            title=f"项目存在 {len(gate.blocked_items)} 项未核验版权素材",
            detail="未核验素材将触发物理版权门禁，商用母版与干净剪辑工程导出会被自动拦截或强制打预览水印。",
            measured_value=f"{len(gate.blocked_items)} 项未核验",
            threshold="0 项未核验素材",
            recommended_action="verify_media_license",
            auto_fixable=False,
        )

    crit_cnt = sum(1 for i in issues if i.severity == "critical")
    warn_cnt = sum(1 for i in issues if i.severity == "warning")
    passed_shots = sum(1 for s in shot_cards if s.status == "pass")
    warn_shots = sum(1 for s in shot_cards if s.status == "warn")
    failed_shots = sum(1 for s in shot_cards if s.status == "fail")

    hard_passed = crit_cnt == 0
    soft_vlm_score = round(
        sum(s.anchor_consistency_score for s in shot_cards) / max(1, len(shot_cards)),
        1,
    )
    overall_score = round(
        sum(s.overall_score for s in shot_cards) / max(1, len(shot_cards)),
        1,
    )
    if not hard_passed:
        overall_score = round(min(overall_score, 62.0), 1)

    report = QCReportRecord(
        report_id=f"qc_{uuid.uuid4().hex[:10]}",
        project_id=project.id,
        project_title=project.title,
        target_platform=project.target_platform,
        platform_label=safe_spec.label,
        safe_zone_spec=safe_spec,
        overall_passed=(hard_passed and failed_shots == 0),
        overall_score=overall_score,
        hard_gate_passed=hard_passed,
        soft_vlm_score=soft_vlm_score,
        total_shots=len(shot_cards),
        passed_shots=passed_shots,
        warn_shots=warn_shots,
        failed_shots=failed_shots,
        critical_count=crit_cnt,
        warning_count=warn_cnt,
        audio_summary=audio_summary,
        ocr_engine="Pillow Sobel-Edge + High-Freq Text Integrity Probe",
        vlm_engine="AIVS Deterministic Anchor-Histogram & Structure Visual Judge v2",
        issues=issues,
        shots=shot_cards,
        elapsed_ms=int((time.perf_counter() - started) * 1000),
        created_at=utc_now_iso(),
    )
    append_qc_report(settings, report)
    return report


# ============================================================================
# 6. Shot-Level 一键局部返工补丁执行器
# ============================================================================
def execute_qc_rework_patch(
    db: Session,
    *,
    settings: Settings,
    job_engine: JobEngine,
    provider_registry: ProviderRegistry,
    reservations: BudgetReservationRegistry,
    project_id: str,
    report_id: str | None = None,
    issue_id: str | None = None,
    shot_id: str | None = None,
    action: QCReworkActionType | None = None,
    dispatch_live_job: bool = True,
) -> QCReworkTaskRecord:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)

    reports = load_qc_reports(settings, project.id)
    report: QCReportRecord | None = None
    if report_id:
        report = next((r for r in reports if r.report_id == report_id), None)
    elif reports:
        report = reports[0]
    if report is None:
        raise NotFoundError("QC 质检报告", report_id or project_id)

    issue: QCIssueItem | None = None
    if issue_id:
        issue = next((i for i in report.issues if i.issue_id == issue_id), None)
        if issue is None:
            raise NotFoundError("QC 缺陷条目", issue_id)

    resolved_action: QCReworkActionType = action or (issue.recommended_action if issue else "regenerate_shot_takes")
    resolved_shot_id = shot_id or (issue.shot_id if issue else None)
    resolved_shot_index = issue.shot_index if issue else None
    if resolved_shot_index is None and resolved_shot_id:
        sc = next((s for s in report.shots if s.shot_id == resolved_shot_id), None)
        if sc:
            resolved_shot_index = sc.shot_index

    task_id = f"qcrw_{uuid.uuid4().hex[:10]}"

    # 分支 1：字幕安全区一键局部归位（毫秒级原地物理修复 Timeline IR）
    if resolved_action == "fix_subtitle_safe_zone":
        safe_spec = get_safe_zone_spec(project.target_platform)
        golden_y = round((safe_spec.subtitle_y_start + safe_spec.subtitle_y_end) / 2.0, 4)
        res = update_timeline_subtitle_position(
            db,
            settings=settings,
            project_id=project.id,
            shot_id=resolved_shot_id,
            clip_id=issue.clip_id if issue else None,
            safe_zone_y_norm=golden_y,
        )
        task = QCReworkTaskRecord(
            task_id=task_id,
            project_id=project.id,
            report_id=report.report_id,
            issue_id=issue.issue_id if issue else None,
            shot_id=res["shot_id"],
            shot_index=resolved_shot_index,
            action="fix_subtitle_safe_zone",
            status="completed",
            job_id=None,
            summary=(
                f"已完成第 #{resolved_shot_index or '?'} 镜字幕安全区归位："
                f"y={res['before_y_norm']} → {res['after_y_norm']}（{safe_spec.label}黄金安全带）"
            ),
            before_value=f"y={res['before_y_norm']}",
            after_value=f"y={res['after_y_norm']}",
            created_at=utc_now_iso(),
        )

    # 分支 2：单镜局部重抽返工任务（仅重抽该 shot_id，绝不重跑全片）
    elif resolved_action == "regenerate_shot_takes":
        if not resolved_shot_id:
            raise ConflictError("单镜局部返工缺少目标 shot_id。")
        shot = db.get(Shot, resolved_shot_id)
        if not shot:
            raise NotFoundError("原子镜头", resolved_shot_id)
        pv = db.get(PlanVersion, shot.plan_version_id)
        if not pv or pv.project_id != project.id:
            raise NotFoundError("原子镜头", resolved_shot_id)

        shot_no = int(shot.order_index) + 1
        reason_hint = issue.title if issue else f"第 #{shot_no} 镜局部质检返工"
        base_prompt = (getattr(shot, "visual_desc", "") or getattr(shot, "beat_label", "") or "").strip()
        patched_prompt = (
            f"{base_prompt} "
            f"[QC 局部返工修正：{reason_hint}；严禁黑帧与冻帧，保持影棚清晰高光与产品文字锐利可辨]"
        ).strip()

        dispatched_job_id: str | None = None
        task_status: Literal["completed", "dispatched", "queued_ticket"] = "queued_ticket"
        summary_msg = ""

        if dispatch_live_job and project.animatic_locked:
            vid_adapter = provider_registry.get_video()
            dur_s = max(1.5, min(10.0, shot.duration_ms / 1000.0))
            est_total = round(float(vid_adapter.estimate_cost_cny(duration_s=dur_s, tier="draft_720p")) * 2, 4)
            try:
                if est_total > 0:
                    assert_within_budget_cap(db, project, est_total, reservation_registry=reservations)
                job = job_engine.enqueue(
                    job_type="shot_takes_generate",
                    project_id=project.id,
                    requires_local_gpu=False,
                    payload={
                        "project_id": project.id,
                        "shot_id": shot.id,
                        "take_count": 2,
                        "tier": "draft_720p",
                        "custom_prompt": patched_prompt,
                        "use_endframe": True,
                        "qc_rework_task_id": task_id,
                    },
                    max_retries=0,
                )
                dispatched_job_id = job.id
                task_status = "dispatched"
                summary_msg = (
                    f"已精准派发第 #{shot_no} 镜局部重抽任务（Job {job.id[:8]} · 2 路候选 Take），"
                    "其余合格镜头 100% 保留不重跑。"
                )
            except BudgetExceededError as exc:
                task_status = "queued_ticket"
                summary_msg = (
                    f"已生成第 #{shot_no} 镜局部返工工单（触发预算熔断未自动扣费：{exc.message}），"
                    "请先提额签字后前往「05 视频工厂」执行。"
                )
        else:
            task_status = "queued_ticket"
            why = "项目尚未锁定动态预演" if not project.animatic_locked else "工单确认模式"
            summary_msg = f"已生成第 #{shot_no} 镜局部返工工单（{why}），已附带防黑帧修正提示词。"

        task = QCReworkTaskRecord(
            task_id=task_id,
            project_id=project.id,
            report_id=report.report_id,
            issue_id=issue.issue_id if issue else None,
            shot_id=shot.id,
            shot_index=shot_no,
            action="regenerate_shot_takes",
            status=task_status,
            job_id=dispatched_job_id,
            summary=summary_msg,
            before_value=issue.measured_value if issue else "质检未通过",
            after_value=f"已派发单镜返工 Job {dispatched_job_id}" if dispatched_job_id else "局部返工工单就绪",
            created_at=utc_now_iso(),
        )

    # 分支 3：三轨音频一键重混校准 -14 LUFS
    elif resolved_action == "remix_three_track_audio":
        job = job_engine.enqueue(
            job_type="timeline_audio_mix",
            project_id=project.id,
            requires_local_gpu=False,
            payload={"project_id": project.id, "target_lufs": -14.0, "true_peak_dbtp": -1.5},
            max_retries=0,
        )
        task = QCReworkTaskRecord(
            task_id=task_id,
            project_id=project.id,
            report_id=report.report_id,
            issue_id=issue.issue_id if issue else None,
            shot_id=None,
            shot_index=None,
            action="remix_three_track_audio",
            status="dispatched",
            job_id=job.id,
            summary=f"已派发三轨 -14 LUFS 响度校准重混任务（Job {job.id[:8]}）。",
            before_value=issue.measured_value if issue else "响度超标",
            after_value="-14.0 LUFS / ≤ -1.0 dBTP 目标校准中",
            created_at=utc_now_iso(),
        )

    else:
        task = QCReworkTaskRecord(
            task_id=task_id,
            project_id=project.id,
            report_id=report.report_id,
            issue_id=issue.issue_id if issue else None,
            shot_id=resolved_shot_id,
            shot_index=resolved_shot_index,
            action=resolved_action,
            status="queued_ticket",
            job_id=None,
            summary=f"已登记人工处理返工工单：{issue.title if issue else resolved_action}。",
            before_value=issue.measured_value if issue else None,
            after_value="待人工确认",
            created_at=utc_now_iso(),
        )

    append_qc_rework_task(settings, task)

    # 回写关联 rework_task_id 至当前报告
    if issue is not None:
        issue.rework_task_id = task.task_id
        save_qc_reports(settings, project.id, reports)

    return task


def build_qc_overview(
    db: Session,
    *,
    project: Project,
    settings: Settings,
) -> QCOverviewResponse:
    ir = load_saved_timeline_ir(settings, project.id)
    reports = load_qc_reports(settings, project.id)
    tasks = load_qc_rework_tasks(settings, project.id)
    spec = get_safe_zone_spec(project.target_platform)
    return QCOverviewResponse(
        project_id=project.id,
        project_title=project.title,
        target_platform=project.target_platform,
        platform_label=spec.label,
        has_timeline_ir=ir is not None,
        latest_report=reports[0] if reports else None,
        history=reports,
        rework_tasks=tasks,
    )
