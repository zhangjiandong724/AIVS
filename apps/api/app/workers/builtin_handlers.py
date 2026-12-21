from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.animatic_renderer import run_animatic_render_pipeline
from app.core.compliance import _collect_project_media_ids, evaluate_compliance_gate
from app.core.job_engine import JobContext, JobEngine
from app.core.media_ingest import EXTENSION_TO_MIME, mount_local_file
from app.core.reference_analyzer import run_reference_video_analysis
from app.models.domain import MediaFile, Project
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


def register_builtin_handlers(
    engine: JobEngine,
    *,
    provider_gateway: BillableProviderGateway | None = None,
) -> None:
    engine.register_handler("media_mount_directory", handle_media_mount_directory)
    engine.register_handler("project_compliance_audit", handle_project_compliance_audit)
    engine.register_handler("synthetic_workload", handle_synthetic_workload)
    if provider_gateway is not None:
        engine.register_handler(
            "reference_video_analyze",
            _make_reference_video_analyze_handler(provider_gateway),
        )
        engine.register_handler(
            "animatic_render",
            _make_animatic_render_handler(provider_gateway),
        )
