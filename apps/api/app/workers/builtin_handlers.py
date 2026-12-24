from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.animatic_renderer import run_animatic_render_pipeline
from app.core.autopilot_orchestrator import run_autopilot_pipeline
from app.core.comfyui_workflows import run_comfyui_studio_render
from app.core.compliance import _collect_project_media_ids, evaluate_compliance_gate
from app.core.creative_director_v3 import run_hybrid_production_pipeline
from app.core.drama_studio import (
    run_drama_episode_assembly,
    run_drama_full_auto_pipeline,
    run_drama_keyframes_generation,
    run_drama_shots_video_generation,
    run_drama_voices_generation,
)
from app.core.job_engine import JobContext, JobEngine
from app.core.master_packager import run_master_packaging_render_pipeline
from app.core.media_ingest import EXTENSION_TO_MIME, mount_local_file
from app.core.reference_analyzer import run_reference_video_analysis
from app.core.timeline_mixer import run_three_track_audio_mix_pipeline
from app.core.upscale_4080 import run_upscale_4080_batch_pipeline
from app.core.video_factory import run_multi_take_generation_pipeline
from app.core.vram_arbiter import VRAMLeaseManager
from app.models.domain import MediaFile, Project, Shot, utc_now_iso
from app.providers.billing import BillableProviderGateway


def handle_media_mount_directory(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    """
    大目录异步零拷贝扫描挂载处理器：
    逐个扫描文件、计算 SHA-256、FFprobe 探测、抽缩略图，并通过 SSE 实时回报百分比进度。
    """
    raw_dir = str(payload.get("directory") or "").strip()
    if not raw_dir:
        raise ValueError("payload 缺少必填字段 directory")

    root_dir = Path(raw_dir).expanduser().resolve()
    if not root_dir.is_dir():
        raise FileNotFoundError(f"素材目录不存在：{root_dir}")

    recursive = bool(payload.get("recursive", False))
    license_status = str(payload.get("license_status", "unverified"))
    license_holder = payload.get("license_holder")
    license_expires_at = payload.get("license_expires_at")
    deduplicate = bool(payload.get("deduplicate", True))

    all_files = sorted(p for p in (root_dir.rglob("*") if recursive else root_dir.iterdir()) if p.is_file())
    supported: list[Path] = []
    skipped: list[str] = []
    for p in all_files:
        if p.suffix.lower() in EXTENSION_TO_MIME:
            supported.append(p)
        else:
            skipped.append(p.name)

    total = len(supported)
    ctx.report_progress(5, f"扫描完成：发现 {total} 个合法媒体文件，跳过 {len(skipped)} 个无关文件")

    mounted_ids: list[str] = []
    dedup_count = 0
    failed: list[dict[str, str]] = []

    for idx, file_path in enumerate(supported, start=1):
        ctx.check_cancelled()
        try:
            with ctx.db_manager.session_factory() as db:
                res = mount_local_file(
                    db,
                    ctx.settings,
                    str(file_path),
                    license_status=license_status,
                    license_holder=license_holder,
                    license_expires_at=license_expires_at,
                    deduplicate=deduplicate,
                )
                mounted_ids.append(res.media.id)
                if res.deduplicated:
                    dedup_count += 1
        except Exception as exc:
            failed.append({"file": file_path.name, "error": str(exc)})

        pct = 5 + int((idx / max(total, 1)) * 90)
        ctx.report_progress(
            pct,
            f"已挂载 {idx}/{total}：{file_path.name}",
            detail={"current_file": file_path.name, "index": idx, "total": total},
        )

    return {
        "directory": str(root_dir),
        "mounted_count": len(mounted_ids),
        "deduplicated_count": dedup_count,
        "skipped_count": len(skipped),
        "failed_count": len(failed),
        "media_ids": mounted_ids,
        "skipped_files": skipped[:50],
        "failed_files": failed[:50],
    }


def handle_project_compliance_audit(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    """
    项目素材物理在位性与版权合规深度异步巡检：
    逐一核验本地挂载原盘文件是否存在、统计未核验/过期风险，输出结构化审计报告。
    """
    project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
    if not project_id:
        raise ValueError("缺少 project_id")

    with ctx.db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        if project is None:
            raise ValueError(f"制片项目不存在：{project_id}")

        media_ids = sorted(_collect_project_media_ids(db, project))
        files = db.execute(select(MediaFile).where(MediaFile.id.in_(media_ids))).scalars().all() if media_ids else []
        gate = evaluate_compliance_gate(db, project)

    total = len(files)
    ctx.report_progress(10, f"开始巡检项目关联的 {total} 项媒体资产")

    missing_on_disk: list[dict[str, str]] = []
    for idx, mf in enumerate(files, start=1):
        ctx.check_cancelled()
        if not Path(mf.abs_path).is_file():
            missing_on_disk.append(
                {"media_id": mf.id, "original_name": mf.original_name, "abs_path": mf.abs_path}
            )
        pct = 10 + int((idx / max(total, 1)) * 85)
        ctx.report_progress(pct, f"核验物理文件 {idx}/{total}：{mf.original_name}")

    return {
        "project_id": project_id,
        "total_referenced_media": total,
        "missing_on_disk_count": len(missing_on_disk),
        "missing_on_disk": missing_on_disk,
        "watermark_enforced": gate.watermark_enforced,
        "master_export_allowed": gate.master_export_allowed and len(missing_on_disk) == 0,
        "blocked_license_count": len(gate.blocked_items),
        "blocked_license_ids": [b.media_id for b in gate.blocked_items],
    }


def handle_synthetic_workload(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    """
    内置多步任务基准处理器（供并发压测、GPU 单卡互斥验证、重试与取消自验使用）。
    """
    steps = max(1, min(50, int(payload.get("steps", 5))))
    step_delay_ms = max(1, min(2000, int(payload.get("step_delay_ms", 40))))
    fail_times = max(0, int(payload.get("fail_times", 0)))
    label = str(payload.get("label", "benchmark"))

    started_at = time.perf_counter()
    for i in range(1, steps + 1):
        ctx.check_cancelled()
        time.sleep(step_delay_ms / 1000.0)
        ctx.check_cancelled()
        # 模拟指定次数瞬时故障，验证自动重试与退避释放锁逻辑
        if i == 1 and ctx.retry_count < fail_times:
            raise RuntimeError(f"模拟瞬时故障（retry_count={ctx.retry_count} < fail_times={fail_times}）")
        pct = min(99, int(i / steps * 99))
        ctx.report_progress(pct, f"[{label}] 步骤 {i}/{steps}", detail={"step": i, "steps": steps})

    elapsed_ms = int(round((time.perf_counter() - started_at) * 1000))
    return {
        "label": label,
        "steps_completed": steps,
        "retry_count": ctx.retry_count,
        "elapsed_ms": elapsed_ms,
    }


def _make_reference_video_analyze_handler(provider_gateway: BillableProviderGateway):
    def handle_reference_video_analyze(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
        media_id = str(payload.get("media_id") or "").strip()
        if not project_id or not media_id:
            raise ValueError("payload 缺少必填字段 project_id 或 media_id")

        threshold = float(payload.get("scene_threshold", 0.26))
        custom_focus = str(payload.get("custom_focus") or "")
        raw_tier = str(payload.get("model_tier") or "balanced")
        model_tier = raw_tier if raw_tier in ("fast", "balanced", "pro") else "balanced"

        result = run_reference_video_analysis(
            analysis_id=ctx.job_id,
            project_id=project_id,
            media_id=media_id,
            db_manager=ctx.db_manager,
            settings=ctx.settings,
            provider_gateway=provider_gateway,
            scene_threshold=threshold,
            custom_focus=custom_focus,
            model_tier=model_tier,  # type: ignore[arg-type]
            report_progress=ctx.report_progress,
            check_cancelled=ctx.check_cancelled,
        )
        return result.model_dump()

    return handle_reference_video_analyze


def _make_animatic_render_handler(provider_gateway: BillableProviderGateway):
    def handle_animatic_render(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
        plan_version_id = str(payload.get("plan_version_id") or "").strip()
        if not project_id or not plan_version_id:
            raise ValueError("payload 缺少必填字段 project_id 或 plan_version_id")

        regenerate_keyframes = bool(payload.get("regenerate_keyframes", False))
        fps = max(12, min(30, int(payload.get("fps", 24))))

        result = run_animatic_render_pipeline(
            render_id=ctx.job_id,
            project_id=project_id,
            plan_version_id=plan_version_id,
            db_manager=ctx.db_manager,
            settings=ctx.settings,
            provider_gateway=provider_gateway,
            regenerate_keyframes=regenerate_keyframes,
            fps=fps,
            report_progress=ctx.report_progress,
            check_cancelled=ctx.check_cancelled,
        )
        return result.model_dump()

    return handle_animatic_render


def _make_comfyui_studio_render_handler(vram_arbiter: VRAMLeaseManager):
    def handle_comfyui_studio_render(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        import json

        template_id = str(payload.get("template_id") or "iclight_product_relight")
        prompt = str(payload.get("prompt") or "商业影棚主图重打光")
        lighting_preset = str(payload.get("lighting_preset") or "obsidian_gold")
        width = int(payload.get("width", 720))
        height = int(payload.get("height", 1280))
        seed = int(payload.get("seed", 42026))
        steps = payload.get("steps")
        cfg = payload.get("cfg")
        identity_weight = float(payload.get("identity_weight", 0.85))
        strict_vram = bool(payload.get("strict_vram_check", False))
        anchor_media_id = payload.get("anchor_media_id")
        shot_id = payload.get("shot_id")

        anchor_path: Path | None = None
        if anchor_media_id:
            with ctx.db_manager.session_factory() as db:
                mf = db.get(MediaFile, str(anchor_media_id))
                if mf and Path(mf.abs_path).is_file():
                    anchor_path = Path(mf.abs_path)

        ctx.report_progress(15, f"申请 RTX 4080 独占显存租约并编译 [{template_id}] 节点图...")
        res = run_comfyui_studio_render(
            settings=ctx.settings,
            vram_arbiter=vram_arbiter,
            template_id=template_id,  # type: ignore[arg-type]
            prompt=prompt,
            anchor_path=anchor_path,
            width=width,
            height=height,
            lighting_preset=lighting_preset,  # type: ignore[arg-type]
            seed=seed,
            steps=steps,
            cfg=cfg,
            identity_weight=identity_weight,
            job_id=ctx.job_id,
            strict_vram_check=strict_vram,
        )
        ctx.report_progress(85, "推理完成并已释放显存租约，正在落盘登记媒体库...")

        with ctx.db_manager.session_factory() as db:
            new_mf = MediaFile(
                sha256=res.sha256,
                original_name=Path(res.output_path).name,
                storage_mode="generated",
                abs_path=res.output_path,
                mime_type="image/png",
                size_bytes=res.size_bytes,
                width=res.width,
                height=res.height,
                license_status="owned",
                license_holder="AIVS 2.0 本地 RTX 4080 ComfyUI 工坊",
                metadata_json=json.dumps(
                    {
                        "visual_source": "studio_photography",
                        "template_id": res.template_id,
                        "execution_backend": res.execution_backend,
                        "lighting_preset": res.lighting_preset,
                        "anchor_media_id": anchor_media_id,
                        "job_id": ctx.job_id,
                    },
                    ensure_ascii=False,
                ),
                created_at=utc_now_iso(),
            )
            db.add(new_mf)
            db.flush()
            if shot_id:
                shot_row = db.get(Shot, str(shot_id))
                if shot_row is not None:
                    shot_row.keyframe_media_id = new_mf.id
                    db.add(shot_row)
            db.commit()
            db.refresh(new_mf)
            media_id = new_mf.id

        ctx.report_progress(99, f"已完成本地 4080 重打光出图（¥0.00 云费 · 耗时 {res.elapsed_ms}ms）")
        return {
            **res.to_dict(),
            "media_id": media_id,
            "stream_url": f"/api/v1/media/{media_id}/stream",
            "anchor_media_id": anchor_media_id,
            "anchor_stream_url": f"/api/v1/media/{anchor_media_id}/stream" if anchor_media_id else None,
            "bound_shot_id": shot_id,
        }

    return handle_comfyui_studio_render


def _make_vram_stress_workload_handler(vram_arbiter: VRAMLeaseManager):
    def handle_vram_stress_workload(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        model_family = str(payload.get("model_family") or "comfyui_flux_fp8")
        label = str(payload.get("label") or model_family)
        seq_idx = int(payload.get("sequence_index", 1))
        total = int(payload.get("total_in_batch", 10))
        hold_ms = max(20, min(1000, int(payload.get("hold_ms", 80))))

        ctx.report_progress(10, f"[{seq_idx}/{total}] 等待 RTX 4080 独占租约：{label}")
        lease = vram_arbiter.acquire_sync(model_family=model_family, job_id=ctx.job_id)
        try:
            ctx.report_progress(
                50,
                f"[{seq_idx}/{total}] 已持有 4080 独占租约执行 {label}（切换清理={lease.teardown_executed}）",
            )
            time.sleep(hold_ms / 1000.0)
            ctx.check_cancelled()
            snap_after = vram_arbiter.release_sync(lease, post_cleanup=True)
        except Exception:
            vram_arbiter.release_sync(lease, post_cleanup=True)
            raise

        ctx.report_progress(99, f"[{seq_idx}/{total}] 完成并释放 4080 显存（空闲 {snap_after.free_gb:.2f}GB）")
        return {
            "sequence_index": seq_idx,
            "total_in_batch": total,
            "model_family": model_family,
            "label": label,
            "lease_id": lease.lease_id,
            "teardown_executed": lease.teardown_executed,
            "switched_from_family": lease.switched_from_family,
            "vram_free_before_mib": lease.vram_free_before_mib,
            "vram_free_after_mib": snap_after.vram_free_mib,
            "peak_concurrency_observed": vram_arbiter.get_status()["peak_concurrency_observed"],
            "oom_occurred": False,
        }

    return handle_vram_stress_workload


def _make_shot_takes_generate_handler(provider_gateway: BillableProviderGateway):
    def handle_shot_takes_generate(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
        shot_id = str(payload.get("shot_id") or "").strip()
        if not project_id or not shot_id:
            raise ValueError("payload 缺少必填字段 project_id 或 shot_id")
        take_count = max(1, min(4, int(payload.get("take_count", 3))))
        tier = str(payload.get("tier") or "draft_720p")
        if tier not in ("draft_720p", "standard_1080p", "hero_4k"):
            tier = "draft_720p"
        custom_prompt = payload.get("custom_prompt")
        use_endframe = bool(payload.get("use_endframe", True))
        return run_multi_take_generation_pipeline(
            job_id=ctx.job_id,
            project_id=project_id,
            shot_id=shot_id,
            take_count=take_count,
            tier=tier,  # type: ignore[arg-type]
            custom_prompt=str(custom_prompt) if custom_prompt else None,
            use_endframe=use_endframe,
            db_manager=ctx.db_manager,
            settings=ctx.settings,
            provider_gateway=provider_gateway,
            report_progress=ctx.report_progress,
            check_cancelled=ctx.check_cancelled,
        )

    return handle_shot_takes_generate


def _make_upscale_4080_factory_handler(vram_arbiter: VRAMLeaseManager):
    def handle_upscale_4080_factory(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
        if not project_id:
            raise ValueError("payload 缺少必填字段 project_id")
        raw_take_ids = payload.get("take_ids")
        take_ids = [str(x) for x in raw_take_ids] if isinstance(raw_take_ids, list) and raw_take_ids else None
        lut_preset = str(payload.get("lut_preset") or "obsidian_gold_cinema")
        target_fps = int(payload.get("target_fps", 60))
        interp_mode = str(payload.get("interp_mode") or "mci_optical_flow")
        if interp_mode not in ("mci_optical_flow", "blend_smooth"):
            interp_mode = "mci_optical_flow"
        grain_strength = int(payload.get("grain_strength", 4))
        cas_strength = float(payload.get("cas_strength", 0.28))
        codec = str(payload.get("codec") or "h264_nvenc")
        if codec not in ("h264_nvenc", "hevc_nvenc"):
            codec = "h264_nvenc"
        force_rerun = bool(payload.get("force_rerun", False))

        return run_upscale_4080_batch_pipeline(
            job_id=ctx.job_id,
            project_id=project_id,
            take_ids=take_ids,
            lut_preset=lut_preset,  # type: ignore[arg-type]
            target_fps=target_fps,
            interp_mode=interp_mode,  # type: ignore[arg-type]
            grain_strength=grain_strength,
            cas_strength=cas_strength,
            codec=codec,  # type: ignore[arg-type]
            force_rerun=force_rerun,
            db_manager=ctx.db_manager,
            settings=ctx.settings,
            vram_arbiter=vram_arbiter,
            report_progress=ctx.report_progress,
            check_cancelled=ctx.check_cancelled,
        )

    return handle_upscale_4080_factory


def handle_timeline_audio_mix(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
    if not project_id:
        raise ValueError("payload 缺少必填字段 project_id")
    return run_three_track_audio_mix_pipeline(
        job_id=ctx.job_id,
        project_id=project_id,
        db_manager=ctx.db_manager,
        settings=ctx.settings,
        report_progress=ctx.report_progress,
        check_cancelled=ctx.check_cancelled,
    )


def _make_master_package_render_handler(vram_arbiter: VRAMLeaseManager):
    def handle_master_package_render(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
        if not project_id:
            raise ValueError("payload 缺少必填字段 project_id")
        raw_aspects = payload.get("aspects")
        aspects = [str(a) for a in raw_aspects] if isinstance(raw_aspects, list) and raw_aspects else ["9:16"]
        return run_master_packaging_render_pipeline(
            job_id=ctx.job_id,
            project_id=project_id,
            aspects=aspects,  # type: ignore[arg-type]
            template_id=str(payload.get("template_id") or "obsidian_gold_luxury"),  # type: ignore[arg-type]
            reframe_strategy=str(payload.get("reframe_strategy") or "blur_pillarbox"),  # type: ignore[arg-type]
            codec=str(payload.get("codec") or "h264_nvenc"),  # type: ignore[arg-type]
            brand_tagline=str(payload.get("brand_tagline") or "AIVS 2.0 商业影棚级出品"),
            require_clean_master=bool(payload.get("require_clean_master", True)),
            fps=int(payload.get("fps", 30)),
            db_manager=ctx.db_manager,
            settings=ctx.settings,
            vram_arbiter=vram_arbiter,
            report_progress=ctx.report_progress,
            check_cancelled=ctx.check_cancelled,
        )

    return handle_master_package_render


def _make_hybrid_v3_produce_handler(provider_gateway: BillableProviderGateway):
    def handle_hybrid_v3_produce(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
        if not project_id:
            raise ValueError("payload 缺少必填字段 project_id")
        raw_sids = payload.get("shot_ids")
        shot_ids = [str(x) for x in raw_sids] if isinstance(raw_sids, list) and raw_sids else None
        return run_hybrid_production_pipeline(
            job_id=ctx.job_id,
            project_id=project_id,
            shot_ids=shot_ids,
            prefer_t2i_plus_motion=bool(payload.get("prefer_t2i_plus_motion", True)),
            auto_lock_animatic=bool(payload.get("auto_lock_animatic", True)),
            db_manager=ctx.db_manager,
            settings=ctx.settings,
            provider_gateway=provider_gateway,
            reservations=provider_gateway.reservations,
            report_progress=ctx.report_progress,
            check_cancelled=ctx.check_cancelled,
        )

    return handle_hybrid_v3_produce


def _make_autopilot_run_handler(provider_gateway: BillableProviderGateway):
    def handle_autopilot_run(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
        if not project_id:
            raise ValueError("payload 缺少必填字段 project_id")
        mode = str(payload.get("mode") or "full_to_animatic")
        if mode not in ("full_to_animatic", "single_stage"):
            mode = "full_to_animatic"
        return run_autopilot_pipeline(
            job_id=ctx.job_id,
            project_id=project_id,
            seed_prompt=str(payload.get("seed_prompt") or ""),
            mode=mode,  # type: ignore[arg-type]
            target_stage=payload.get("target_stage"),
            enable_web_search=bool(payload.get("enable_web_search", True)),
            auto_lock_bible=bool(payload.get("auto_lock_bible", True)),
            generate_bible_images=bool(payload.get("generate_bible_images", True)),
            db_manager=ctx.db_manager,
            settings=ctx.settings,
            provider_gateway=provider_gateway,
            report_progress=ctx.report_progress,
            check_cancelled=ctx.check_cancelled,
        )

    return handle_autopilot_run


def _make_drama_generate_videos_handler(
    provider_gateway: BillableProviderGateway,
    vram_arbiter: VRAMLeaseManager | None,
):
    def handle_drama_generate_videos(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
        if not project_id:
            raise ValueError("payload 缺少必填字段 project_id")
        raw_sids = payload.get("shot_ids")
        shot_ids = [str(x) for x in raw_sids] if isinstance(raw_sids, list) and raw_sids else None
        return run_drama_shots_video_generation(
            job_id=ctx.job_id,
            project_id=project_id,
            shot_ids=shot_ids,
            allow_local_fallback=bool(payload.get("allow_local_fallback", True)),
            db_manager=ctx.db_manager,
            settings=ctx.settings,
            provider_gateway=provider_gateway,
            vram_arbiter=vram_arbiter,
            report_progress=ctx.report_progress,
            check_cancelled=ctx.check_cancelled,
        )

    return handle_drama_generate_videos


def _make_drama_generate_keyframes_handler(vram_arbiter: VRAMLeaseManager | None):
    def handle_drama_generate_keyframes(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
        if not project_id:
            raise ValueError("payload 缺少必填字段 project_id")
        return run_drama_keyframes_generation(
            job_id=ctx.job_id,
            project_id=project_id,
            overwrite_existing=bool(payload.get("overwrite_existing", False)),
            db_manager=ctx.db_manager,
            settings=ctx.settings,
            vram_arbiter=vram_arbiter,
            report_progress=ctx.report_progress,
            check_cancelled=ctx.check_cancelled,
        )

    return handle_drama_generate_keyframes


def handle_drama_generate_voices(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
    if not project_id:
        raise ValueError("payload 缺少必填字段 project_id")
    raw_shot_ids = payload.get("shot_ids")
    shot_ids = [str(x) for x in raw_shot_ids] if isinstance(raw_shot_ids, list) and raw_shot_ids else None
    return run_drama_voices_generation(
        job_id=ctx.job_id,
        project_id=project_id,
        shot_ids=shot_ids,
        overwrite_existing=bool(payload.get("overwrite_existing", True)),
        db_manager=ctx.db_manager,
        settings=ctx.settings,
        report_progress=ctx.report_progress,
        check_cancelled=ctx.check_cancelled,
    )


def _make_drama_full_auto_handler(
    provider_gateway: BillableProviderGateway,
    vram_arbiter: VRAMLeaseManager | None,
):
    def handle_drama_full_auto_pipeline(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
        if not project_id:
            raise ValueError("payload 缺少必填字段 project_id")
        return run_drama_full_auto_pipeline(
            job_id=ctx.job_id,
            project_id=project_id,
            overwrite_voices=bool(payload.get("overwrite_voices", True)),
            allow_local_fallback=bool(payload.get("allow_local_fallback", True)),
            db_manager=ctx.db_manager,
            settings=ctx.settings,
            provider_gateway=provider_gateway,
            vram_arbiter=vram_arbiter,
            report_progress=ctx.report_progress,
            check_cancelled=ctx.check_cancelled,
        )

    return handle_drama_full_auto_pipeline


def handle_drama_assemble_episode(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    project_id = str(payload.get("project_id") or ctx.project_id or "").strip()
    if not project_id:
        raise ValueError("payload 缺少必填字段 project_id")
    return run_drama_episode_assembly(
        job_id=ctx.job_id,
        project_id=project_id,
        db_manager=ctx.db_manager,
        settings=ctx.settings,
        report_progress=ctx.report_progress,
        check_cancelled=ctx.check_cancelled,
    )


def register_builtin_handlers(
    engine: JobEngine,
    *,
    provider_gateway: BillableProviderGateway | None = None,
    vram_arbiter: VRAMLeaseManager | None = None,
) -> None:
    engine.register_handler("media_mount_directory", handle_media_mount_directory)
    engine.register_handler("project_compliance_audit", handle_project_compliance_audit)
    engine.register_handler("synthetic_workload", handle_synthetic_workload)
    engine.register_handler("timeline_audio_mix", handle_timeline_audio_mix)
    engine.register_handler("drama_assemble_episode", handle_drama_assemble_episode)
    engine.register_handler("drama_generate_voices", handle_drama_generate_voices)
    engine.register_handler(
        "drama_generate_keyframes",
        _make_drama_generate_keyframes_handler(vram_arbiter),
    )
    if provider_gateway is not None:
        engine.register_handler(
            "drama_full_auto_pipeline",
            _make_drama_full_auto_handler(provider_gateway, vram_arbiter),
        )
        engine.register_handler(
            "drama_generate_videos",
            _make_drama_generate_videos_handler(provider_gateway, vram_arbiter),
        )
        engine.register_handler(
            "reference_video_analyze",
            _make_reference_video_analyze_handler(provider_gateway),
        )
        engine.register_handler(
            "animatic_render",
            _make_animatic_render_handler(provider_gateway),
        )
        engine.register_handler(
            "shot_takes_generate",
            _make_shot_takes_generate_handler(provider_gateway),
        )
        engine.register_handler(
            "hybrid_v3_produce",
            _make_hybrid_v3_produce_handler(provider_gateway),
        )
        engine.register_handler(
            "autopilot_run",
            _make_autopilot_run_handler(provider_gateway),
        )
    if vram_arbiter is not None:
        engine.register_handler(
            "comfyui_studio_render",
            _make_comfyui_studio_render_handler(vram_arbiter),
        )
        engine.register_handler(
            "vram_stress_workload",
            _make_vram_stress_workload_handler(vram_arbiter),
        )
        engine.register_handler(
            "upscale_4080_factory",
            _make_upscale_4080_factory_handler(vram_arbiter),
        )
        engine.register_handler(
            "master_package_render",
            _make_master_package_render_handler(vram_arbiter),
        )
