from __future__ import annotations

import hashlib
import json
import secrets
import subprocess
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.blueprint_dags import (
    ShortDramaEpisodeRecord,
    TalkingHeadRunRecord,
    ViralABMatrixRecord,
    _load_bp_records,
)
from app.core.budget import BudgetReservationRegistry, assert_within_budget_cap
from app.core.config import Settings
from app.core.errors import AnimaticNotLockedError, ConflictError, DomainError, NotFoundError
from app.core.job_engine import JobEngine
from app.core.master_packager import load_master_render_batches
from app.core.media_probe import find_media_binary, probe_media_file
from app.core.timeline_mixer import load_saved_timeline_ir
from app.models.domain import ClientOrder, MediaFile, PlanVersion, Project, ReviewComment, Shot, utc_now_iso
from app.providers.registry import ProviderRegistry

ReviewMilestone = Literal["animatic", "rough_cut", "final_cut"]


class ReviewAccessDeniedError(DomainError):
    def __init__(self, message: str, *, detail: dict[str, Any] | None = None) -> None:
        super().__init__(
            code="REVIEW_TOKEN_INVALID",
            message=message,
            status_code=403,
            detail=detail,
        )


# ============================================================================
# 1. 强 Schema 数据契约
# ============================================================================
class ReviewSessionRecord(BaseModel):
    token: str
    project_id: str
    project_title: str
    client_name: str
    milestone: ReviewMilestone
    media_id: str
    sync_audio_media_id: str | None = None
    stream_url: str
    watermarked_media_id: str | None = None
    watermark_text: str
    physical_watermark_burned: bool = False
    portal_path: str
    expires_at: str
    revoked: bool = False
    allow_download: bool = False
    created_at: str = Field(default_factory=utc_now_iso)


class ReviewCommentRead(BaseModel):
    id: str
    project_id: str
    shot_id: str | None = None
    shot_index: int | None = None
    shot_label: str | None = None
    milestone: ReviewMilestone
    timestamp_ms: int
    timecode_str: str
    coord_x_norm: float | None = None
    coord_y_norm: float | None = None
    author_name: str
    comment_text: str
    resolved: bool
    rework_job_id: str | None = None
    rework_dispatched_at: str | None = None
    created_at: str


class CommentShotReworkResponse(BaseModel):
    comment_id: str
    project_id: str
    shot_id: str
    shot_index: int
    job_id: str
    status: str
    take_count: int
    estimated_cost_cny: float
    patched_prompt: str
    message: str


class MilestoneLockCertificate(BaseModel):
    certificate_id: str
    project_id: str
    token: str
    milestone: ReviewMilestone
    media_id: str
    approved_by: str
    approval_note: str = ""
    comment_count_at_lock: int = 0
    sha256_digest: str
    locked_at: str = Field(default_factory=utc_now_iso)


class ChangeOrderRecord(BaseModel):
    change_order_id: str
    project_id: str
    client_name: str
    round_no: int
    max_free_revisions: int
    extra_round_index: int
    suggested_fee_cny: float
    reason: str
    related_comment_ids: list[str] = Field(default_factory=list)
    status: Literal["pending_client_approval", "approved", "waived", "paid"] = "pending_client_approval"
    created_at: str = Field(default_factory=utc_now_iso)


class ProjectReviewOverviewResponse(BaseModel):
    project_id: str
    project_title: str
    max_free_revisions: int
    revision_count: int
    remaining_free_revisions: int
    over_revision_limit: bool
    sessions: list[ReviewSessionRecord] = Field(default_factory=list)
    comments: list[ReviewCommentRead] = Field(default_factory=list)
    certificates: list[MilestoneLockCertificate] = Field(default_factory=list)
    change_orders: list[ChangeOrderRecord] = Field(default_factory=list)


class PublicReviewPortalPayload(BaseModel):
    token: str
    project_id: str
    project_title: str
    client_name: str
    milestone: ReviewMilestone
    watermark_text: str
    physical_watermark_burned: bool
    media_id: str
    sync_audio_media_id: str | None = None
    stream_url: str
    duration_ms: int
    width: int
    height: int
    fps: float
    expires_at: str
    max_free_revisions: int
    revision_count: int
    remaining_free_revisions: int
    over_revision_limit: bool
    milestone_locked: bool
    lock_certificate: MilestoneLockCertificate | None = None
    comments: list[ReviewCommentRead] = Field(default_factory=list)
    change_orders: list[ChangeOrderRecord] = Field(default_factory=list)
    shots_timeline: list[dict[str, Any]] = Field(default_factory=list)


class RevisionSubmitResponse(BaseModel):
    project_id: str
    revision_count: int
    max_free_revisions: int
    remaining_free_revisions: int
    over_limit_alert: bool
    alert_message: str
    change_order: ChangeOrderRecord | None = None


# ============================================================================
# 2. 持久化索引（审片会话 + 全局 Token 索引 + 里程碑锁稿凭证 + 超次变更增补单）
# ============================================================================
def _review_dir(settings: Settings) -> Path:
    d = settings.resolved_storage_dir / "review_portal"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _project_review_state_path(settings: Settings, project_id: str) -> Path:
    return _review_dir(settings) / f"proj_{project_id}.json"


def _token_map_path(settings: Settings) -> Path:
    return _review_dir(settings) / "token_index.json"


def _load_project_review_state(settings: Settings, project_id: str) -> dict[str, Any]:
    p = _project_review_state_path(settings, project_id)
    if not p.is_file():
        return {"sessions": [], "certificates": [], "change_orders": []}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return {
            "sessions": raw.get("sessions", []),
            "certificates": raw.get("certificates", []),
            "change_orders": raw.get("change_orders", []),
            "comment_reworks": raw.get("comment_reworks", {}),
        }
    except Exception:
        return {"sessions": [], "certificates": [], "change_orders": [], "comment_reworks": {}}


def _save_project_review_state(settings: Settings, project_id: str, state: dict[str, Any]) -> None:
    p = _project_review_state_path(settings, project_id)
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _register_token_owner(settings: Settings, token: str, project_id: str) -> None:
    p = _token_map_path(settings)
    mapping: dict[str, str] = {}
    if p.is_file():
        try:
            mapping = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            mapping = {}
    mapping[token] = project_id
    p.write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")


def _lookup_project_id_by_token(settings: Settings, token: str) -> str | None:
    p = _token_map_path(settings)
    if not p.is_file():
        return None
    try:
        mapping = json.loads(p.read_text(encoding="utf-8"))
        val = mapping.get(token)
        return str(val) if val else None
    except Exception:
        return None


def format_timecode_ms(ms: int) -> str:
    safe = max(0, int(ms))
    mm = safe // 60_000
    rem = safe % 60_000
    ss = rem // 1000
    msec = rem % 1000
    return f"{mm:02d}:{ss:02d}.{msec:03d}"


# ============================================================================
# 3. 精准时间码 -> 本地 Shot 定位与视频素材解析
# ============================================================================
def _get_project_shot_windows(
    db: Session,
    *,
    settings: Settings,
    project: Project,
) -> list[dict[str, Any]]:
    windows: list[dict[str, Any]] = []
    # 优先用数据库 active_plan_version 的原子分镜表（严格带真实 shot_id 与 1-based 镜号）
    if project.active_plan_version_id:
        shots = (
            db.execute(
                select(Shot)
                .where(Shot.plan_version_id == project.active_plan_version_id)
                .order_by(Shot.order_index.asc())
            )
            .scalars()
            .all()
        )
        for s in shots:
            windows.append(
                {
                    "shot_id": s.id,
                    "shot_index": int(s.order_index) + 1,
                    "start_ms": int(s.start_ms),
                    "end_ms": int(s.start_ms + s.duration_ms),
                    "duration_ms": int(s.duration_ms),
                    "label": f"镜 #{int(s.order_index) + 1} · {s.beat_label}",
                    "narration": s.narration_text or "",
                }
            )
    if windows:
        return windows

    # 次选 Timeline IR V1 轨道窗口
    ir = load_saved_timeline_ir(settings, project.id)
    if ir:
        v1 = next((t for t in ir.tracks if t.id == "V1"), None)
        if v1:
            for idx, c in enumerate(v1.clips, start=1):
                windows.append(
                    {
                        "shot_id": c.shot_id,
                        "shot_index": idx,
                        "start_ms": int(c.timeline_start_ms),
                        "end_ms": int(c.timeline_start_ms + c.duration_ms),
                        "duration_ms": int(c.duration_ms),
                        "label": c.label,
                        "narration": "",
                    }
                )
    return windows


def resolve_shot_for_timestamp(
    db: Session,
    *,
    settings: Settings,
    project: Project,
    timestamp_ms: int,
) -> tuple[str | None, int | None, str | None]:
    windows = _get_project_shot_windows(db, settings=settings, project=project)
    if not windows:
        return None, None, None
    ts = max(0, int(timestamp_ms))
    for w in windows:
        if w["start_ms"] <= ts < w["end_ms"]:
            return w["shot_id"], w["shot_index"], w["label"]
    # 超出尾镜毫秒微差时吸附到最后一个镜头
    last = windows[-1]
    return last["shot_id"], last["shot_index"], last["label"]


def _resolve_best_review_media(
    db: Session,
    *,
    settings: Settings,
    project: Project,
    explicit_media_id: str | None = None,
) -> tuple[MediaFile, str | None]:
    """按优先级选取最适合外部客户审片的可播放视频（显式指定 > 最新商用母版 > 蓝图成片 > 任意项目视频）。"""
    if explicit_media_id:
        mf = db.get(MediaFile, explicit_media_id)
        if mf and Path(mf.abs_path).is_file():
            meta = {}
            try:
                meta = json.loads(mf.metadata_json or "{}")
            except Exception:
                meta = {}
            return mf, meta.get("sync_audio_media_id")

    # 1. 最新多比例母版批次
    batches = load_master_render_batches(settings, project.id)
    if batches and batches[0].artifacts:
        art = batches[0].artifacts[0]
        mf = db.get(MediaFile, art.media_id)
        if mf and Path(mf.abs_path).is_file():
            ir = load_saved_timeline_ir(settings, project.id)
            sync_aid = ir.last_mix_report.mix_media_id if (ir and ir.last_mix_report) else None
            return mf, sync_aid

    # 2. 专用蓝图成片（口播 / 短剧 / 投流矩阵）
    for kind, cls in (
        ("talking_head", TalkingHeadRunRecord),
        ("short_drama", ShortDramaEpisodeRecord),
        ("viral_ab", ViralABMatrixRecord),
    ):
        runs = _load_bp_records(settings, kind, project.id, cls)
        if runs:
            r0 = runs[0]
            art = r0.variants[0] if kind == "viral_ab" else r0.artifact
            mf = db.get(MediaFile, art.media_id)
            if mf and Path(mf.abs_path).is_file():
                return mf, art.sync_audio_media_id

    # 3. 兜底查找本地媒体库最近一条视频
    latest_v = (
        db.execute(
            select(MediaFile)
            .where(MediaFile.mime_type.like("video/%"))
            .order_by(MediaFile.created_at.desc())
        )
        .scalars()
        .first()
    )
    if latest_v and Path(latest_v.abs_path).is_file():
        return latest_v, None

    raise ConflictError(
        "当前项目尚未生成可审片视频，请先完成动态预演、商用母版或蓝图渲染后再创建外部审片链接。",
        detail={"reason": "NO_REVIEWABLE_VIDEO"},
    )


def _burn_dynamic_watermark_video(
    *,
    ffmpeg_bin: str,
    src_mp4: Path,
    out_mp4: Path,
    watermark_text: str,
) -> bool:
    """使用 FFmpeg drawtext 烧录缓慢游走的半透明防盗动态水印（客户名 + 日期 + 审片专用）。"""
    safe_txt = watermark_text.replace(":", r"\:").replace("'", "").replace("%", "%%")
    font_opt = ""
    for fpath in ("C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/simhei.ttf"):
        if Path(fpath).is_file():
            escaped = fpath.replace(":", r"\:")
            font_opt = f"fontfile='{escaped}':"
            break
    vf = (
        f"drawtext={font_opt}text='{safe_txt}':fontcolor=white@0.32:fontsize=28:"
        "x='mod(t*55,max(1,w-tw))':y='h*0.28 + sin(t*0.9)*h*0.18':box=1:boxcolor=black@0.22:boxborderw=8"
    )
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_mp4),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-bf",
            "0",
            "-g",
            "15",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )
    return proc.returncode == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 1000


# ============================================================================
# 4. 核心业务动作（签发加密外链 / 外部打点批注 / 里程碑锁定 / 超次变更增补单）
# ============================================================================
def create_review_session(
    db: Session,
    *,
    settings: Settings,
    project_id: str,
    client_name: str,
    milestone: ReviewMilestone = "rough_cut",
    media_id: str | None = None,
    expires_hours: int = 72,
    burn_physical_watermark: bool = False,
) -> ReviewSessionRecord:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)

    base_mf, sync_aid = _resolve_best_review_media(
        db, settings=settings, project=project, explicit_media_id=media_id
    )
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    wm_text = f"{client_name.strip()} · {date_str} · 审片专用"
    token = f"rv_{secrets.token_urlsafe(18)}"
    expires_at = (
        (datetime.now(timezone.utc) + timedelta(hours=max(1, min(720, expires_hours))))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )

    served_mf = base_mf
    wm_media_id: str | None = None
    burned_ok = False
    if burn_physical_watermark:
        ffmpeg_bin = find_media_binary("ffmpeg", settings.ffmpeg_bin)
        if ffmpeg_bin:
            wm_dir = _review_dir(settings) / "watermarked" / project.id
            wm_dir.mkdir(parents=True, exist_ok=True)
            wm_path = wm_dir / f"{token}_wm.mp4"
            if _burn_dynamic_watermark_video(
                ffmpeg_bin=ffmpeg_bin,
                src_mp4=Path(base_mf.abs_path),
                out_mp4=wm_path,
                watermark_text=wm_text,
            ):
                probe = probe_media_file(wm_path, "video", settings)
                h = hashlib.sha256(wm_path.read_bytes()).hexdigest()
                wm_mf = MediaFile(
                    sha256=h,
                    original_name=f"{token}_client_review_wm.mp4",
                    storage_mode="generated",
                    abs_path=str(wm_path.resolve()),
                    mime_type="video/mp4",
                    size_bytes=wm_path.stat().st_size,
                    duration_ms=probe.duration_ms or base_mf.duration_ms,
                    width=probe.width or base_mf.width,
                    height=probe.height or base_mf.height,
                    fps=probe.fps or base_mf.fps,
                    license_status="owned",
                    license_holder=f"审片水印副本 · {client_name}",
                    metadata_json=json.dumps({"review_token": token, "watermark_text": wm_text}, ensure_ascii=False),
                    created_at=utc_now_iso(),
                )
                db.add(wm_mf)
                db.commit()
                db.refresh(wm_mf)
                served_mf = wm_mf
                wm_media_id = wm_mf.id
                burned_ok = True

    rec = ReviewSessionRecord(
        token=token,
        project_id=project.id,
        project_title=project.title,
        client_name=client_name.strip(),
        milestone=milestone,
        media_id=served_mf.id,
        sync_audio_media_id=sync_aid,
        stream_url=f"/api/v1/media/{served_mf.id}/stream",
        watermarked_media_id=wm_media_id,
        watermark_text=wm_text,
        physical_watermark_burned=burned_ok,
        portal_path=f"/review/{token}",
        expires_at=expires_at,
        revoked=False,
        allow_download=False,
        created_at=utc_now_iso(),
    )

    state = _load_project_review_state(settings, project.id)
    state["sessions"].insert(0, rec.model_dump())
    state["sessions"] = state["sessions"][:20]
    _save_project_review_state(settings, project.id, state)
    _register_token_owner(settings, token, project.id)

    # 同步回写项目最新商业订单的 review_token（若存在订单）
    order = (
        db.execute(
            select(ClientOrder)
            .where(ClientOrder.project_id == project.id)
            .order_by(ClientOrder.updated_at.desc())
        )
        .scalars()
        .first()
    )
    if order is not None:
        order.review_token = token
        if order.status in ("pending", "deposit_paid", "in_production"):
            order.status = "reviewing"
        order.updated_at = utc_now_iso()
        db.add(order)
        db.commit()

    return rec


def _get_valid_session_by_token(
    db: Session,
    *,
    settings: Settings,
    token: str,
) -> tuple[Project, ReviewSessionRecord, dict[str, Any]]:
    pid = _lookup_project_id_by_token(settings, token)
    if not pid:
        raise ReviewAccessDeniedError("审片外链无效或不存在，请联系制片人重新签发。")
    project = db.get(Project, pid)
    if not project:
        raise NotFoundError("制片项目", pid)
    state = _load_project_review_state(settings, pid)
    sess_dict = next((s for s in state["sessions"] if s.get("token") == token), None)
    if not sess_dict:
        raise ReviewAccessDeniedError("审片外链记录不存在。")
    sess = ReviewSessionRecord.model_validate(sess_dict)
    if sess.revoked:
        raise ReviewAccessDeniedError("该审片链接已被制片方吊销失效。", detail={"reason": "TOKEN_REVOKED"})
    if sess.expires_at < utc_now_iso():
        raise ReviewAccessDeniedError("该审片链接已过有效期，请联系制片人续签。", detail={"reason": "TOKEN_EXPIRED"})
    return project, sess, state


def _serialize_comments(
    db: Session,
    *,
    settings: Settings,
    project: Project,
    milestone: ReviewMilestone | None = None,
) -> list[ReviewCommentRead]:
    stmt = (
        select(ReviewComment)
        .where(ReviewComment.project_id == project.id)
        .order_by(ReviewComment.timestamp_ms.asc(), ReviewComment.created_at.desc())
    )
    if milestone:
        stmt = stmt.where(ReviewComment.milestone == milestone)
    rows = db.execute(stmt).scalars().all()
    windows = _get_project_shot_windows(db, settings=settings, project=project)
    win_by_shot_id = {w["shot_id"]: w for w in windows if w["shot_id"]}
    state = _load_project_review_state(settings, project.id)
    reworks_map: dict[str, Any] = state.get("comment_reworks") or {}

    out: list[ReviewCommentRead] = []
    for r in rows:
        w = win_by_shot_id.get(r.shot_id) if r.shot_id else None
        shot_idx = w["shot_index"] if w else None
        shot_lbl = w["label"] if w else None
        if shot_idx is None:
            _sid, shot_idx, shot_lbl = resolve_shot_for_timestamp(
                db, settings=settings, project=project, timestamp_ms=r.timestamp_ms
            )
        rw_info = reworks_map.get(r.id) if isinstance(reworks_map, dict) else None
        out.append(
            ReviewCommentRead(
                id=r.id,
                project_id=r.project_id,
                shot_id=r.shot_id,
                shot_index=shot_idx,
                shot_label=shot_lbl,
                milestone=r.milestone,  # type: ignore[arg-type]
                timestamp_ms=int(r.timestamp_ms),
                timecode_str=format_timecode_ms(r.timestamp_ms),
                coord_x_norm=r.coord_x_norm,
                coord_y_norm=r.coord_y_norm,
                author_name=r.author_name,
                comment_text=r.comment_text,
                resolved=bool(r.resolved),
                rework_job_id=rw_info.get("job_id") if isinstance(rw_info, dict) else None,
                rework_dispatched_at=rw_info.get("dispatched_at") if isinstance(rw_info, dict) else None,
                created_at=r.created_at,
            )
        )
    return out


def get_public_review_portal_payload(
    db: Session,
    *,
    settings: Settings,
    token: str,
) -> PublicReviewPortalPayload:
    project, sess, state = _get_valid_session_by_token(db, settings=settings, token=token)
    mf = db.get(MediaFile, sess.media_id)
    if not mf:
        raise NotFoundError("审片视频", sess.media_id)

    comments = _serialize_comments(db, settings=settings, project=project)
    certs = [MilestoneLockCertificate.model_validate(c) for c in state["certificates"]]
    matched_cert = next((c for c in certs if c.milestone == sess.milestone), None)
    change_orders = [ChangeOrderRecord.model_validate(x) for x in state["change_orders"]]
    windows = _get_project_shot_windows(db, settings=settings, project=project)

    rem_free = max(0, int(project.max_free_revisions) - int(project.revision_count))
    return PublicReviewPortalPayload(
        token=sess.token,
        project_id=project.id,
        project_title=project.title,
        client_name=sess.client_name,
        milestone=sess.milestone,
        watermark_text=sess.watermark_text,
        physical_watermark_burned=sess.physical_watermark_burned,
        media_id=mf.id,
        sync_audio_media_id=sess.sync_audio_media_id,
        stream_url=sess.stream_url,
        duration_ms=int(mf.duration_ms or project.target_duration_ms),
        width=int(mf.width or 1080),
        height=int(mf.height or 1920),
        fps=float(mf.fps or 30.0),
        expires_at=sess.expires_at,
        max_free_revisions=int(project.max_free_revisions),
        revision_count=int(project.revision_count),
        remaining_free_revisions=rem_free,
        over_revision_limit=int(project.revision_count) > int(project.max_free_revisions),
        milestone_locked=matched_cert is not None,
        lock_certificate=matched_cert,
        comments=comments,
        change_orders=change_orders,
        shots_timeline=windows,
    )


def submit_portal_pin_comment(
    db: Session,
    *,
    settings: Settings,
    token: str,
    timestamp_ms: int,
    coord_x_norm: float | None,
    coord_y_norm: float | None,
    author_name: str | None,
    comment_text: str,
) -> ReviewCommentRead:
    project, sess, _state = _get_valid_session_by_token(db, settings=settings, token=token)
    shot_id, shot_idx, shot_lbl = resolve_shot_for_timestamp(
        db, settings=settings, project=project, timestamp_ms=timestamp_ms
    )

    row = ReviewComment(
        project_id=project.id,
        shot_id=shot_id,
        milestone=sess.milestone,
        timestamp_ms=max(0, int(timestamp_ms)),
        coord_x_norm=round(max(0.0, min(1.0, float(coord_x_norm))), 4) if coord_x_norm is not None else None,
        coord_y_norm=round(max(0.0, min(1.0, float(coord_y_norm))), 4) if coord_y_norm is not None else None,
        author_name=(author_name or sess.client_name).strip(),
        comment_text=comment_text.strip(),
        resolved=0,
        created_at=utc_now_iso(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    return ReviewCommentRead(
        id=row.id,
        project_id=row.project_id,
        shot_id=row.shot_id,
        shot_index=shot_idx,
        shot_label=shot_lbl,
        milestone=sess.milestone,
        timestamp_ms=int(row.timestamp_ms),
        timecode_str=format_timecode_ms(row.timestamp_ms),
        coord_x_norm=row.coord_x_norm,
        coord_y_norm=row.coord_y_norm,
        author_name=row.author_name,
        comment_text=row.comment_text,
        resolved=False,
        created_at=row.created_at,
    )


def submit_portal_revision_round(
    db: Session,
    *,
    settings: Settings,
    token: str,
    reason: str = "客户提交本轮画面与文案修改意见",
) -> RevisionSubmitResponse:
    """
    记录一轮正式改稿申请：
    - 递增 project.revision_count；
    - 当 revision_count > max_free_revisions（例如超过免费 2 轮进入第 3 轮改稿），
      自动触发超次变更预警并生成结构化商业变更增补单（ChangeOrderRecord）！
    """
    project, sess, state = _get_valid_session_by_token(db, settings=settings, token=token)
    project.revision_count = int(project.revision_count) + 1
    project.updated_at = utc_now_iso()
    db.add(project)
    db.commit()
    db.refresh(project)

    max_free = int(project.max_free_revisions)
    cur_round = int(project.revision_count)
    rem_free = max(0, max_free - cur_round)
    over_limit = cur_round > max_free

    co_record: ChangeOrderRecord | None = None
    if over_limit:
        # 自动参考订单报价测算单轮超次增补费（默认合同报价 15%，无订单时默认 ¥1,500）
        order = (
            db.execute(
                select(ClientOrder)
                .where(ClientOrder.project_id == project.id)
                .order_by(ClientOrder.updated_at.desc())
            )
            .scalars()
            .first()
        )
        base_quote = float(order.quote_cny) if order and order.quote_cny > 0 else 10000.0
        suggested_fee = round(max(1500.0, base_quote * 0.15), 2)

        unresolved_ids = [
            r.id
            for r in db.execute(
                select(ReviewComment).where(
                    ReviewComment.project_id == project.id,
                    ReviewComment.resolved == 0,
                )
            )
            .scalars()
            .all()
        ]
        extra_idx = cur_round - max_free
        co_record = ChangeOrderRecord(
            change_order_id=f"co_{uuid.uuid4().hex[:8]}",
            project_id=project.id,
            client_name=sess.client_name,
            round_no=cur_round,
            max_free_revisions=max_free,
            extra_round_index=extra_idx,
            suggested_fee_cny=suggested_fee,
            reason=reason.strip() or f"第 {cur_round} 轮超出合同约定修改需求",
            related_comment_ids=unresolved_ids[:20],
            status="pending_client_approval",
            created_at=utc_now_iso(),
        )
        state["change_orders"].insert(0, co_record.model_dump())
        _save_project_review_state(settings, project.id, state)
        msg = (
            f"超次变更预警：当前为第 {cur_round} 轮修改，已超出合同约定的 {max_free} 轮免费修改额度！"
            f"系统已自动生成变更增补单 {co_record.change_order_id}（建议增补费 ¥{suggested_fee:,.2f}）。"
        )
    else:
        msg = f"已登记第 {cur_round} 轮修改请求（合同剩余免费修改额度：{rem_free} 轮）。"

    return RevisionSubmitResponse(
        project_id=project.id,
        revision_count=cur_round,
        max_free_revisions=max_free,
        remaining_free_revisions=rem_free,
        over_limit_alert=over_limit,
        alert_message=msg,
        change_order=co_record,
    )


def approve_and_lock_milestone(
    db: Session,
    *,
    settings: Settings,
    token: str,
    approved_by: str | None = None,
    approval_note: str = "确认画面、配音与节奏无误，同意锁定本里程碑。",
) -> MilestoneLockCertificate:
    project, sess, state = _get_valid_session_by_token(db, settings=settings, token=token)
    approver = (approved_by or sess.client_name).strip()
    locked_at = utc_now_iso()
    comment_cnt = len(
        db.execute(select(ReviewComment).where(ReviewComment.project_id == project.id)).scalars().all()
    )
    digest_src = (
        f"{project.id}|{sess.token}|{sess.milestone}|{sess.media_id}|{approver}|{locked_at}|{comment_cnt}"
    )
    sha_hex = hashlib.sha256(digest_src.encode("utf-8")).hexdigest()

    cert = MilestoneLockCertificate(
        certificate_id=f"cert_{uuid.uuid4().hex[:10]}",
        project_id=project.id,
        token=sess.token,
        milestone=sess.milestone,
        media_id=sess.media_id,
        approved_by=approver,
        approval_note=approval_note.strip(),
        comment_count_at_lock=comment_cnt,
        sha256_digest=sha_hex,
        locked_at=locked_at,
    )
    state["certificates"].insert(0, cert.model_dump())
    _save_project_review_state(settings, project.id, state)

    # 若锁定的是 animatic 里程碑则联动同步 animatic_locked=1
    if sess.milestone == "animatic" and not project.animatic_locked:
        project.animatic_locked = 1
        project.updated_at = locked_at
        db.add(project)
        db.commit()

    return cert


def revoke_review_session(
    db: Session,
    *,
    settings: Settings,
    project_id: str,
    token: str,
) -> ReviewSessionRecord:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    state = _load_project_review_state(settings, project.id)
    target = next((s for s in state["sessions"] if s.get("token") == token), None)
    if not target:
        raise NotFoundError("审片外链", token)
    target["revoked"] = True
    _save_project_review_state(settings, project.id, state)
    return ReviewSessionRecord.model_validate(target)


def toggle_review_comment_resolved(
    db: Session,
    *,
    settings: Settings,
    project_id: str,
    comment_id: str,
    resolved: bool,
) -> ReviewCommentRead:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    row = db.get(ReviewComment, comment_id)
    if not row or row.project_id != project.id:
        raise NotFoundError("审片批注", comment_id)
    row.resolved = 1 if resolved else 0
    db.add(row)
    db.commit()
    db.refresh(row)
    all_c = _serialize_comments(db, settings=settings, project=project)
    return next(c for c in all_c if c.id == row.id)


def update_change_order_status(
    db: Session,
    *,
    settings: Settings,
    project_id: str,
    change_order_id: str,
    new_status: Literal["pending_client_approval", "approved", "waived", "paid"],
) -> ChangeOrderRecord:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    state = _load_project_review_state(settings, project.id)
    target = next((c for c in state["change_orders"] if c.get("change_order_id") == change_order_id), None)
    if not target:
        raise NotFoundError("变更增补单", change_order_id)
    target["status"] = new_status
    _save_project_review_state(settings, project.id, state)
    return ChangeOrderRecord.model_validate(target)


def dispatch_comment_shot_rework(
    db: Session,
    *,
    settings: Settings,
    job_engine: JobEngine,
    provider_registry: ProviderRegistry,
    reservations: BudgetReservationRegistry,
    project_id: str,
    comment_id: str,
    take_count: int = 2,
) -> CommentShotReworkResponse:
    """
    将外部客户帧级批注原话直接注入对应原子镜头的提示词，并派发单镜局部重抽返工任务：
    - 严守 Animatic-First（409）与预算熔断器（402）双门禁；
    - 仅重抽被批注命中的单个 Shot，其余合格镜头 100% 保留不重跑！
    """
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    if not project.animatic_locked:
        raise AnimaticNotLockedError(project.id, project.stage)

    row = db.get(ReviewComment, comment_id)
    if not row or row.project_id != project.id:
        raise NotFoundError("审片批注", comment_id)

    shot_id = row.shot_id
    if not shot_id:
        shot_id, _idx, _lbl = resolve_shot_for_timestamp(
            db, settings=settings, project=project, timestamp_ms=row.timestamp_ms
        )
    if not shot_id:
        raise ConflictError("该条批注未关联到具体原子镜头，请先在项目内完成分镜锁定。")

    shot = db.get(Shot, shot_id)
    if not shot:
        raise NotFoundError("原子镜头", shot_id)
    pv = db.get(PlanVersion, shot.plan_version_id)
    if not pv or pv.project_id != project.id:
        raise NotFoundError("原子镜头", shot_id)

    safe_takes = max(1, min(4, int(take_count)))
    vid_adapter = provider_registry.get_video()
    dur_s = max(1.5, min(10.0, shot.duration_ms / 1000.0))
    est_total = round(float(vid_adapter.estimate_cost_cny(duration_s=dur_s, tier="draft_720p")) * safe_takes, 4)
    if est_total > 0:
        assert_within_budget_cap(db, project, est_total, reservation_registry=reservations)

    tc_str = format_timecode_ms(row.timestamp_ms)
    pin_desc = (
        f"画面坐标({row.coord_x_norm * 100:.0f}%,{row.coord_y_norm * 100:.0f}%)"
        if (row.coord_x_norm is not None and row.coord_y_norm is not None)
        else "整镜画面"
    )
    base_desc = (shot.visual_desc or shot.beat_label or "").strip()
    patched_prompt = (
        f"{base_desc} "
        f"[客户审片定向修改 @ {tc_str} · {pin_desc} · {row.author_name}要求：{row.comment_text}]"
    ).strip()

    job = job_engine.enqueue(
        job_type="shot_takes_generate",
        project_id=project.id,
        requires_local_gpu=False,
        payload={
            "project_id": project.id,
            "shot_id": shot.id,
            "take_count": safe_takes,
            "tier": "draft_720p",
            "custom_prompt": patched_prompt,
            "use_endframe": True,
            "review_comment_id": row.id,
        },
        max_retries=0,
    )

    state = _load_project_review_state(settings, project.id)
    rw_map = state.get("comment_reworks") if isinstance(state.get("comment_reworks"), dict) else {}
    now_iso = utc_now_iso()
    rw_map[row.id] = {
        "job_id": job.id,
        "shot_id": shot.id,
        "shot_index": int(shot.order_index) + 1,
        "dispatched_at": now_iso,
    }
    state["comment_reworks"] = rw_map
    _save_project_review_state(settings, project.id, state)

    shot_no = int(shot.order_index) + 1
    return CommentShotReworkResponse(
        comment_id=row.id,
        project_id=project.id,
        shot_id=shot.id,
        shot_index=shot_no,
        job_id=job.id,
        status=job.status,
        take_count=safe_takes,
        estimated_cost_cny=est_total,
        patched_prompt=patched_prompt,
        message=(
            f"已将客户批注「{row.comment_text[:24]}」注入第 #{shot_no} 镜提示词，"
            f"并派发 {safe_takes} 路局部重抽任务（Job {job.id[:8]}），其余合格镜头 100% 保留不重跑！"
        ),
    )


def build_project_review_overview(
    db: Session,
    *,
    settings: Settings,
    project: Project,
) -> ProjectReviewOverviewResponse:
    state = _load_project_review_state(settings, project.id)
    sessions = [ReviewSessionRecord.model_validate(s) for s in state["sessions"]]
    certs = [MilestoneLockCertificate.model_validate(c) for c in state["certificates"]]
    cos = [ChangeOrderRecord.model_validate(c) for c in state["change_orders"]]
    comments = _serialize_comments(db, settings=settings, project=project)
    max_free = int(project.max_free_revisions)
    cur_rev = int(project.revision_count)
    return ProjectReviewOverviewResponse(
        project_id=project.id,
        project_title=project.title,
        max_free_revisions=max_free,
        revision_count=cur_rev,
        remaining_free_revisions=max(0, max_free - cur_rev),
        over_revision_limit=cur_rev > max_free,
        sessions=sessions,
        comments=comments,
        certificates=certs,
        change_orders=cos,
    )
