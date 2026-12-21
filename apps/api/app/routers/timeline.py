from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.compliance import evaluate_compliance_gate
from app.core.errors import ConflictError, NotFoundError
from app.core.job_engine import JobEngine
from app.core.local_audio_deck import (
    DeckAction,
    compute_wav_waveform_peaks,
    get_local_audio_deck,
)
from app.core.timeline_mixer import (
    AIVSTimelineIR,
    AudioMixConfig,
    SFX_PRESET_CATALOG,
    SfxPresetId,
    SfxPresetInfo,
    TimelineClipIR,
    _ensure_sfx_media_file,
    compile_project_timeline_ir,
    load_saved_timeline_ir,
    save_timeline_ir,
    validate_timeline_ready_for_mix,
)
from app.core.vram_arbiter import VRAMLeaseManager
from app.deps import get_db, get_job_engine, get_vram_arbiter
from app.models.domain import MediaFile, Project

router = APIRouter(prefix="/api/v1/projects/{project_id}/timeline", tags=["timeline-ir-mixer"])


class TimelineOverviewResponse(BaseModel):
    timeline: AIVSTimelineIR
    sfx_presets: list[SfxPresetInfo]


class CompileTimelineRequest(BaseModel):
    auto_populate_sfx: bool = True
    fps: int = Field(default=30, ge=24, le=60)


class AddSfxClipRequest(BaseModel):
    preset_id: SfxPresetId
    timeline_start_ms: int = Field(default=0, ge=0)
    label: str | None = Field(default=None, max_length=120)


class LocalAudioPlayRequest(BaseModel):
    mode: Literal["speaker", "system_app"] = "speaker"
    dry_run: bool = False


class LocalAudioDeckControlRequest(BaseModel):
    action: DeckAction
    media_id: str | None = None
    position_ms: int | None = Field(default=None, ge=0)
    auto_play: bool | None = None
    dry_run: bool = False


def _get_project_or_404(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise NotFoundError("制片项目", project_id)
    return p


@router.get(
    "",
    response_model=TimelineOverviewResponse,
    summary="获取项目 6 轨 AIVS Timeline IR、三轨混音配置、最新响度质检报告与 SFX 拟音库",
)
def get_project_timeline(
    project_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> TimelineOverviewResponse:
    project = _get_project_or_404(db, project_id)
    settings = vram_arbiter.settings
    ir = load_saved_timeline_ir(settings, project.id)
    if ir is None:
        ir = compile_project_timeline_ir(db, project=project, settings=settings, auto_populate_sfx=True)
    else:
        # 实时同步物理版权水印门禁状态，严防素材授权变更后时间轴门禁陈旧
        gate = evaluate_compliance_gate(db, project)
        if ir.watermark_enforced != gate.watermark_enforced or ir.blocked_license_count != len(gate.blocked_items):
            ir.watermark_enforced = gate.watermark_enforced
            ir.blocked_license_count = len(gate.blocked_items)
            save_timeline_ir(settings, ir)
    return TimelineOverviewResponse(
        timeline=ir,
        sfx_presets=list(SFX_PRESET_CATALOG.values()),
    )


@router.post(
    "/compile",
    response_model=TimelineOverviewResponse,
    summary="从最新 4K 升格镜头、分镜字幕、主配音与 BGM 重新编译 6 轨 AIVS Timeline IR",
)
def recompile_project_timeline(
    project_id: str,
    payload: CompileTimelineRequest,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> TimelineOverviewResponse:
    project = _get_project_or_404(db, project_id)
    ir = compile_project_timeline_ir(
        db,
        project=project,
        settings=vram_arbiter.settings,
        auto_populate_sfx=payload.auto_populate_sfx,
        preserve_mix_config=True,
        fps=payload.fps,
    )
    return TimelineOverviewResponse(
        timeline=ir,
        sfx_presets=list(SFX_PRESET_CATALOG.values()),
    )


@router.put(
    "/mix-config",
    response_model=TimelineOverviewResponse,
    summary="更新三轨混音增益、侧链闪避参数与 EBU R128 目标响度 (-14 LUFS)",
)
def update_timeline_mix_config(
    project_id: str,
    payload: AudioMixConfig,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> TimelineOverviewResponse:
    project = _get_project_or_404(db, project_id)
    settings = vram_arbiter.settings
    ir = load_saved_timeline_ir(settings, project.id)
    if ir is None:
        ir = compile_project_timeline_ir(db, project=project, settings=settings, auto_populate_sfx=True)

    ir.mix_config = payload
    for tr in ir.tracks:
        if tr.id == "A1":
            tr.gain_db = payload.a1_dialogue_gain_db
            for c in tr.clips:
                c.gain_db = payload.a1_dialogue_gain_db
        elif tr.id == "A2":
            tr.gain_db = payload.a2_sfx_gain_db
            for c in tr.clips:
                c.gain_db = payload.a2_sfx_gain_db
        elif tr.id == "A3":
            tr.gain_db = payload.a3_bgm_gain_db
            tr.duck_under_track = "A1" if payload.sidechain_enabled else None
            tr.duck_target_db = payload.duck_target_db if payload.sidechain_enabled else None
            for c in tr.clips:
                c.gain_db = payload.a3_bgm_gain_db

    save_timeline_ir(settings, ir)
    return TimelineOverviewResponse(
        timeline=ir,
        sfx_presets=list(SFX_PRESET_CATALOG.values()),
    )


@router.post(
    "/sfx",
    response_model=TimelineOverviewResponse,
    status_code=status.HTTP_201_CREATED,
    summary="在 A2 拟音轨指定毫秒时间点插入一段商业拟音 SFX 片段",
)
def add_timeline_sfx_clip(
    project_id: str,
    payload: AddSfxClipRequest,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> TimelineOverviewResponse:
    project = _get_project_or_404(db, project_id)
    settings = vram_arbiter.settings
    ir = load_saved_timeline_ir(settings, project.id)
    if ir is None:
        ir = compile_project_timeline_ir(db, project=project, settings=settings, auto_populate_sfx=False)

    sfx_mf = _ensure_sfx_media_file(db, settings, payload.preset_id)
    db.commit()
    spec = SFX_PRESET_CATALOG[payload.preset_id]
    a2 = next(t for t in ir.tracks if t.id == "A2")
    a2.clips.append(
        TimelineClipIR(
            clip_id=f"a2_sfx_{uuid.uuid4().hex[:8]}",
            track_id="A2",
            label=(payload.label or spec.label).strip(),
            timeline_start_ms=payload.timeline_start_ms,
            duration_ms=sfx_mf.duration_ms or spec.duration_ms,
            source_in_ms=0,
            source_out_ms=sfx_mf.duration_ms or spec.duration_ms,
            media_id=sfx_mf.id,
            media_path=sfx_mf.abs_path,
            stream_url=f"/api/v1/media/{sfx_mf.id}/stream",
            source_kind="sfx",
            sfx_preset=payload.preset_id,
            gain_db=ir.mix_config.a2_sfx_gain_db,
        )
    )
    a2.clips.sort(key=lambda c: c.timeline_start_ms)
    save_timeline_ir(settings, ir)
    return TimelineOverviewResponse(
        timeline=ir,
        sfx_presets=list(SFX_PRESET_CATALOG.values()),
    )


@router.delete(
    "/sfx/{clip_id}",
    response_model=TimelineOverviewResponse,
    summary="从 A2 拟音轨移除指定拟音片段",
)
def remove_timeline_sfx_clip(
    project_id: str,
    clip_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> TimelineOverviewResponse:
    project = _get_project_or_404(db, project_id)
    settings = vram_arbiter.settings
    ir = load_saved_timeline_ir(settings, project.id)
    if ir is None:
        raise NotFoundError("时间轴工程", project.id)
    a2 = next(t for t in ir.tracks if t.id == "A2")
    before_len = len(a2.clips)
    a2.clips = [c for c in a2.clips if c.clip_id != clip_id]
    if len(a2.clips) == before_len:
        raise NotFoundError("A2 拟音片段", clip_id)
    save_timeline_ir(settings, ir)
    return TimelineOverviewResponse(
        timeline=ir,
        sfx_presets=list(SFX_PRESET_CATALOG.values()),
    )


@router.post(
    "/mix-master",
    status_code=status.HTTP_202_ACCEPTED,
    summary="提交三轨侧链闪避 + 两遍 loudnorm (-14 LUFS) 广播母带混音异步任务",
)
def submit_timeline_audio_mix(
    project_id: str,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> dict[str, Any]:
    project, ir = validate_timeline_ready_for_mix(db, vram_arbiter.settings, project_id)
    job = job_engine.enqueue(
        job_type="timeline_audio_mix",
        project_id=project.id,
        requires_local_gpu=False,
        payload={"project_id": project.id},
        max_retries=0,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "project_id": project.id,
        "target_lufs": ir.mix_config.target_lufs,
        "target_true_peak_dbtp": ir.mix_config.target_true_peak_dbtp,
        "sidechain_enabled": ir.mix_config.sidechain_enabled,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }


@router.get(
    "/mix-master/{media_id}/download",
    summary="下载 48kHz 广播级 -14 LUFS 三轨混音母带 WAV",
)
def download_mixed_audio_master(
    project_id: str,
    media_id: str,
    db: Session = Depends(get_db),
) -> FileResponse:
    _get_project_or_404(db, project_id)
    mf = db.get(MediaFile, media_id)
    if not mf or not Path(mf.abs_path).is_file():
        raise NotFoundError("混音母带文件", media_id)
    return FileResponse(
        path=mf.abs_path,
        media_type="audio/wav",
        filename=mf.original_name or f"aivs_master_14lufs_{media_id[:8]}.wav",
    )


@router.post(
    "/audio/{media_id}/play-local",
    summary="通过本机 Windows 物理声卡直出试听音频母带（穿透 IDE 内置预览窗静音沙箱）",
)
def play_audio_on_local_speaker(
    project_id: str,
    media_id: str,
    payload: LocalAudioPlayRequest | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _get_project_or_404(db, project_id)
    mf = db.get(MediaFile, media_id)
    if not mf or not Path(mf.abs_path).is_file():
        raise NotFoundError("音频文件", media_id)
    if not mf.mime_type.startswith("audio/"):
        raise ConflictError("仅允许对已入库的 audio/* 媒体文件执行本机声卡直出试听。")

    req = payload or LocalAudioPlayRequest()
    abs_path = Path(mf.abs_path).resolve()

    if req.dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "media_id": mf.id,
            "original_name": mf.original_name,
            "mode": req.mode,
            "message": "本机声卡试听校验通过（dry_run）",
        }

    if sys.platform == "win32":
        if req.mode == "system_app":
            os.startfile(str(abs_path))  # type: ignore[attr-defined]
            return {
                "ok": True,
                "media_id": mf.id,
                "original_name": mf.original_name,
                "mode": "system_app",
                "message": f"已调用 Windows 默认音频播放器打开「{mf.original_name}」",
            }
        deck = get_local_audio_deck()
        st = deck.dispatch("play", media_id=mf.id, file_path=str(abs_path), position_ms=0)
        return {
            "ok": True,
            "media_id": mf.id,
            "original_name": mf.original_name,
            "mode": "speaker",
            "deck": st.to_dict(),
            "message": f"正在通过本机物理扬声器播放「{mf.original_name}」（支持精准暂停、续播与拖动定位）",
        }

    return {
        "ok": False,
        "media_id": mf.id,
        "original_name": mf.original_name,
        "mode": req.mode,
        "message": "当前非 Windows 桌面环境，请下载 WAV 或在系统浏览器中播放。",
    }


@router.post(
    "/audio/stop-local",
    summary="立即停止本机物理声卡音频直出播放",
)
def stop_audio_on_local_speaker(
    project_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _get_project_or_404(db, project_id)
    st = get_local_audio_deck().dispatch("stop")
    return {"ok": True, "deck": st.to_dict(), "message": "已停止本机物理扬声器音频播放"}


@router.post(
    "/audio/deck",
    summary="精准本机物理声卡播控（支持播放/暂停/断点续播/毫秒级拖动 Seek 与 A/B 无缝切轨）",
)
def control_local_audio_deck(
    project_id: str,
    payload: LocalAudioDeckControlRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _get_project_or_404(db, project_id)
    file_path: str | None = None
    if payload.media_id:
        mf = db.get(MediaFile, payload.media_id)
        if not mf or not Path(mf.abs_path).is_file():
            raise NotFoundError("音频文件", payload.media_id)
        if not mf.mime_type.startswith("audio/"):
            raise ConflictError("仅允许对已入库的 audio/* 媒体文件执行本机声卡播控。")
        file_path = str(Path(mf.abs_path).resolve())

    if payload.dry_run:
        return {
            "supported": True,
            "state": "paused" if payload.action == "pause" else ("stopped" if payload.action == "stop" else "playing"),
            "media_id": payload.media_id,
            "position_ms": payload.position_ms or 0,
            "duration_ms": 0,
            "message": f"deck dry_run: {payload.action}",
        }

    st = get_local_audio_deck().dispatch(
        payload.action,
        media_id=payload.media_id,
        file_path=file_path,
        position_ms=payload.position_ms,
        auto_play=payload.auto_play,
    )
    return st.to_dict()


@router.get(
    "/audio/deck/status",
    summary="查询本机物理声卡播控器实时播放状态与精确毫秒位置",
)
def get_local_audio_deck_status(
    project_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _get_project_or_404(db, project_id)
    return get_local_audio_deck().dispatch("status").to_dict()


@router.get(
    "/audio/{media_id}/waveform",
    summary="提取音频真实 PCM 视觉波形轮廓（72 段振幅），供前端可视化进度条点击精准定位",
)
def get_audio_waveform_peaks(
    project_id: str,
    media_id: str,
    buckets: int = 72,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _get_project_or_404(db, project_id)
    mf = db.get(MediaFile, media_id)
    if not mf or not Path(mf.abs_path).is_file():
        raise NotFoundError("音频文件", media_id)
    if not mf.mime_type.startswith("audio/"):
        raise ConflictError("仅支持对 audio/* 文件提取波形。")
    peaks = compute_wav_waveform_peaks(Path(mf.abs_path), buckets=buckets)
    return {
        "media_id": mf.id,
        "duration_ms": mf.duration_ms or 0,
        "peaks": peaks,
    }
