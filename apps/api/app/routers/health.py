from __future__ import annotations

import shutil
import subprocess
import sys
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.core.database import DatabaseManager
from app.core.media_probe import find_media_binary
from app.deps import get_db_manager
from app.schemas.domain import HealthResponse

router = APIRouter(prefix="/api/v1", tags=["system"])


def _probe_gpu() -> dict[str, Any]:
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return {"available": False, "detail": "nvidia-smi not found"}
    try:
        proc = subprocess.run(
            [
                nvidia_smi,
                "--query-gpu=name,memory.total,memory.free,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {"available": False, "detail": proc.stderr.strip() or "query failed"}
        first_line = proc.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        return {
            "available": True,
            "name": parts[0] if len(parts) > 0 else "unknown",
            "vram_total_mib": int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None,
            "vram_free_mib": int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None,
            "driver_version": parts[3] if len(parts) > 3 else None,
        }
    except Exception as exc:  # pragma: no cover - defensive probe
        return {"available": False, "detail": str(exc)}


@router.get("/health", response_model=HealthResponse, summary="系统健康与硬件工具链基线体检")
def health_check(
    request: Request,
    db_manager: DatabaseManager = Depends(get_db_manager),
) -> HealthResponse:
    settings = request.app.state.settings
    db_info = db_manager.inspect_sqlite_pragmas()
    ffmpeg_path = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    ffprobe_path = find_media_binary("ffprobe", settings.ffprobe_bin)

    is_healthy = (
        db_info["journal_mode"] == "wal"
        and db_info["foreign_keys"] is True
        and db_info["domain_table_count"] == 11
    )

    return HealthResponse(
        status="ok" if is_healthy else "degraded",
        app_name=settings.app_name,
        app_version=settings.app_version,
        database=db_info,
        storage_dir=str(settings.resolved_storage_dir),
        toolchain={
            "python": sys.version.split()[0],
            "ffmpeg_available": bool(ffmpeg_path),
            "ffprobe_available": bool(ffprobe_path),
            "ffmpeg_path": ffmpeg_path,
            "ffprobe_path": ffprobe_path,
            "gpu": _probe_gpu(),
            "job_queue": request.app.state.job_engine.get_queue_status(),
        },
    )
