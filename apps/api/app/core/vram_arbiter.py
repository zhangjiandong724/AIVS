from __future__ import annotations

import asyncio
import gc
import os
import shutil
import subprocess
import threading
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

from app.core.config import Settings
from app.core.errors import ConflictError, DomainError
from app.models.domain import utc_now_iso


# ============================================================================
# 1. RTX 4080 (16GB VRAM) 本地模型显存基线预算表（1:1 对齐技术架构规范第四章）
# ============================================================================
@dataclass(frozen=True)
class LocalModelVRAMBudget:
    family: str
    label: str
    typical_pipeline: str
    required_vram_gb: float
    peak_vram_gb: float
    exclusive: bool = True
    uses_comfyui: bool = False


MODEL_VRAM_BUDGETS: dict[str, LocalModelVRAMBudget] = {
    "comfyui_flux_fp8": LocalModelVRAMBudget(
        family="comfyui_flux_fp8",
        label="Flux FP8 商业静帧",
        typical_pipeline="ComfyUI + Flux.1-dev FP8 + DualCLIP",
        required_vram_gb=11.5,
        peak_vram_gb=13.4,
        exclusive=True,
        uses_comfyui=True,
    ),
    "comfyui_pulid_face": LocalModelVRAMBudget(
        family="comfyui_pulid_face",
        label="PulID 跨镜锁脸",
        typical_pipeline="ComfyUI + Flux FP8 + PulID-Flux v0.9.1",
        required_vram_gb=12.2,
        peak_vram_gb=13.8,
        exclusive=True,
        uses_comfyui=True,
    ),
    "comfyui_iclight_relight": LocalModelVRAMBudget(
        family="comfyui_iclight_relight",
        label="IC-Light / Kontext 商业产品重打光",
        typical_pipeline="ComfyUI + IC-Light / Flux Kontext + Alpha 商标保护",
        required_vram_gb=11.8,
        peak_vram_gb=13.8,
        exclusive=True,
        uses_comfyui=True,
    ),
    "whisperx_large_v3": LocalModelVRAMBudget(
        family="whisperx_large_v3",
        label="WhisperX 强制对齐",
        typical_pipeline="WhisperX large-v3 (int8/fp16)",
        required_vram_gb=3.2,
        peak_vram_gb=4.0,
        exclusive=True,
        uses_comfyui=False,
    ),
    "demucs_htdemucs": LocalModelVRAMBudget(
        family="demucs_htdemucs",
        label="Demucs 人声分离",
        typical_pipeline="Demucs htdemucs_ft",
        required_vram_gb=2.0,
        peak_vram_gb=2.5,
        exclusive=True,
        uses_comfyui=False,
    ),
    "cosyvoice2_tts": LocalModelVRAMBudget(
        family="cosyvoice2_tts",
        label="CosyVoice2 声纹克隆",
        typical_pipeline="CosyVoice2 / F5-TTS 本地推理",
        required_vram_gb=2.5,
        peak_vram_gb=3.5,
        exclusive=True,
        uses_comfyui=False,
    ),
    "esrgan_4k_upscale": LocalModelVRAMBudget(
        family="esrgan_4k_upscale",
        label="4K 超分工厂",
        typical_pipeline="Real-ESRGAN / SeedVR2 (Tile 防爆模式)",
        required_vram_gb=6.0,
        peak_vram_gb=10.5,
        exclusive=True,
        uses_comfyui=False,
    ),
    "rife_60fps_interp": LocalModelVRAMBudget(
        family="rife_60fps_interp",
        label="RIFE 60fps 补帧",
        typical_pipeline="RIFE v4.25 光流补帧",
        required_vram_gb=1.8,
        peak_vram_gb=2.5,
        exclusive=True,
        uses_comfyui=False,
    ),
    "nvenc_encode": LocalModelVRAMBudget(
        family="nvenc_encode",
        label="NVENC 硬件编码",
        typical_pipeline="FFmpeg h264_nvenc / hevc_nvenc",
        required_vram_gb=0.6,
        peak_vram_gb=1.2,
        exclusive=False,
        uses_comfyui=False,
    ),
}

DWM_RESERVE_GB = 1.5  # 为 Windows DWM 桌面合成预留 1.5 GB 安全冗余


@dataclass
class GPUHardwareSnapshot:
    available: bool
    name: str
    vram_total_mib: int
    vram_used_mib: int
    vram_free_mib: int
    safe_usable_mib: int
    utilization_gpu_pct: int | None = None
    temperature_c: int | None = None
    driver_version: str | None = None
    source: str = "nvidia-smi"
    probed_at: str = field(default_factory=utc_now_iso)

    @property
    def free_gb(self) -> float:
        return round(self.vram_free_mib / 1024.0, 2)

    @property
    def total_gb(self) -> float:
        return round(self.vram_total_mib / 1024.0, 2)

    @property
    def used_gb(self) -> float:
        return round(self.vram_used_mib / 1024.0, 2)

    @property
    def safe_usable_gb(self) -> float:
        return round(self.safe_usable_mib / 1024.0, 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "free_gb": self.free_gb,
            "total_gb": self.total_gb,
            "used_gb": self.used_gb,
            "safe_usable_gb": self.safe_usable_gb,
        }


@dataclass
class ActiveVRAMLease:
    lease_id: str
    job_id: str | None
    model_family: str
    required_vram_gb: float
    acquired_at: str
    acquired_mono: float
    switched_from_family: str | None = None
    teardown_executed: bool = False
    vram_free_before_mib: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "lease_id": self.lease_id,
            "job_id": self.job_id,
            "model_family": self.model_family,
            "required_vram_gb": self.required_vram_gb,
            "acquired_at": self.acquired_at,
            "elapsed_ms": int(round((time.perf_counter() - self.acquired_mono) * 1000)),
            "switched_from_family": self.switched_from_family,
            "teardown_executed": self.teardown_executed,
            "vram_free_before_mib": self.vram_free_before_mib,
        }


@dataclass
class VRAMLeaseAuditEvent:
    event_id: str
    event_type: str  # acquired | teardown_switch | released | manual_free | idle_unload | oom_guard_blocked
    model_family: str
    job_id: str | None
    required_vram_gb: float
    vram_free_before_mib: int
    vram_free_after_mib: int
    wait_ms: int = 0
    hold_ms: int = 0
    detail: str = ""
    timestamp: str = field(default_factory=utc_now_iso)


def probe_gpu_vram_snapshot() -> GPUHardwareSnapshot:
    """通过 nvidia-smi 实时采集本机 RTX 4080 物理显存、占用率与核心温度。"""
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return GPUHardwareSnapshot(
            available=False,
            name="未检测到 NVIDIA GPU",
            vram_total_mib=0,
            vram_used_mib=0,
            vram_free_mib=0,
            safe_usable_mib=0,
            source="unavailable",
        )
    try:
        proc = subprocess.run(
            [
                nvidia_smi,
                "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return GPUHardwareSnapshot(
                available=False,
                name="nvidia-smi 查询失败",
                vram_total_mib=0,
                vram_used_mib=0,
                vram_free_mib=0,
                safe_usable_mib=0,
                source="error",
            )
        line = proc.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in line.split(",")]
        total_mib = int(float(parts[1])) if len(parts) > 1 else 16384
        used_mib = int(float(parts[2])) if len(parts) > 2 else 0
        free_mib = int(float(parts[3])) if len(parts) > 3 else max(0, total_mib - used_mib)
        util = int(float(parts[4])) if len(parts) > 4 and parts[4].replace(".", "", 1).isdigit() else None
        temp = int(float(parts[5])) if len(parts) > 5 and parts[5].replace(".", "", 1).isdigit() else None
        drv = parts[6] if len(parts) > 6 else None
        safe_usable = max(0, total_mib - int(round(DWM_RESERVE_GB * 1024)))
        return GPUHardwareSnapshot(
            available=True,
            name=parts[0] if parts else "NVIDIA GPU",
            vram_total_mib=total_mib,
            vram_used_mib=used_mib,
            vram_free_mib=free_mib,
            safe_usable_mib=safe_usable,
            utilization_gpu_pct=util,
            temperature_c=temp,
            driver_version=drv,
            source="nvidia-smi",
        )
    except Exception:
        return GPUHardwareSnapshot(
            available=False,
            name="GPU 探测异常",
            vram_total_mib=0,
            vram_used_mib=0,
            vram_free_mib=0,
            safe_usable_mib=0,
            source="exception",
        )


class _CrossProcessFileLock:
    """跨进程 OS 文件锁（Windows msvcrt / POSIX fcntl），严防多 Worker 进程同时抢占单张 RTX 4080。"""

    def __init__(self, lock_path: Path) -> None:
        self.lock_path = lock_path
        self._fh: Any = None

    def acquire(self, timeout_sec: float = 30.0) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.perf_counter() + max(0.5, timeout_sec)
        fh = self.lock_path.open("a+b")
        fh.seek(0)
        if self.lock_path.stat().st_size == 0:
            fh.write(b"0")
            fh.flush()
        while True:
            try:
                fh.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fh = fh
                return
            except OSError:
                if time.perf_counter() >= deadline:
                    fh.close()
                    raise ConflictError("等待跨进程 RTX 4080 显存文件锁超时，请稍后重试。")
                time.sleep(0.05)

    def release(self) -> None:
        fh = self._fh
        self._fh = None
        if fh is None:
            return
        try:
            fh.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            try:
                fh.close()
            except Exception:
                pass


class VRAMInsufficientError(DomainError):
    """显存水位不足以安全启动下一重型任务，主动熔断避免 CUDA OOM 崩溃。"""

    def __init__(self, model_family: str, required_gb: float, available_gb: float, safe_cap_gb: float) -> None:
        super().__init__(
            code="VRAM_OOM_GUARD_BLOCKED",
            message=(
                f"RTX 4080 显存保护触发：模型家族 [{model_family}] 需 {required_gb:.1f} GB，"
                f"当前物理可用 {available_gb:.2f} GB（单卡安全上限 {safe_cap_gb:.1f} GB），"
                "已主动拦截防 CUDA OOM，请先释放显存或降级至云端路由。"
            ),
            status_code=409,
            detail={
                "model_family": model_family,
                "required_vram_gb": required_gb,
                "available_vram_gb": available_gb,
                "safe_cap_gb": safe_cap_gb,
            },
        )


class VRAMLeaseManager:
    """
    AIVS 2.0 RTX 4080 (16GB VRAM) 单卡显存互斥仲裁器（VRAM Arbiter）：
    1. 进程内互斥锁 + 跨进程 OS 文件锁双重保护，物理保证 GPU 重型任务 concurrency == 1；
    2. 跨模型家族切换自动执行 Pre-Switch Teardown（调用 ComfyUI /free 卸载权重 + gc + torch.cuda.empty_cache）；
    3. 实时轮询 nvidia-smi 空闲显存，超限主动拦截（409 VRAM_OOM_GUARD_BLOCKED）防止 CUDA OOM 崩溃；
    4. 支持空闲自动卸载与完整租约审计流水（证明 10 任务混跑 0 OOM 且显存回落基线）。
    """

    def __init__(
        self,
        settings: Settings,
        *,
        probe_fn: Any = None,
        idle_unload_sec: float = 120.0,
    ) -> None:
        self.settings = settings
        self._probe_fn = probe_fn or probe_gpu_vram_snapshot
        self.idle_unload_sec = max(10.0, float(idle_unload_sec))
        self._thread_lock = threading.RLock()
        self._exclusive_sem = threading.Semaphore(1)
        self._file_lock = _CrossProcessFileLock(settings.resolved_storage_dir / ".vram_4080.lock")

        self._active_lease: ActiveVRAMLease | None = None
        self._last_model_family: str | None = None
        self._last_released_mono: float | None = None
        self._current_concurrency: int = 0
        self._peak_concurrency: int = 0
        self._total_leases_granted: int = 0
        self._total_teardowns: int = 0
        self._total_oom_blocks: int = 0
        self._audit_log: deque[VRAMLeaseAuditEvent] = deque(maxlen=80)

    def probe_vram(self) -> GPUHardwareSnapshot:
        return self._probe_fn()

    def get_budget(self, model_family: str) -> LocalModelVRAMBudget:
        return MODEL_VRAM_BUDGETS.get(
            model_family,
            LocalModelVRAMBudget(
                family=model_family,
                label=model_family,
                typical_pipeline="自定义本地 GPU 任务",
                required_vram_gb=4.0,
                peak_vram_gb=6.0,
                exclusive=True,
                uses_comfyui=False,
            ),
        )

    def _call_comfyui_free_sync(self, *, unload_models: bool = True, free_memory: bool = True) -> tuple[bool, str]:
        url = f"{self.settings.comfyui_base_url.rstrip('/')}/free"
        try:
            with httpx.Client(timeout=3.0) as client:
                resp = client.post(url, json={"unload_models": unload_models, "free_memory": free_memory})
            if resp.status_code < 400:
                return True, f"ComfyUI /free 卸载成功 (HTTP {resp.status_code})"
            return False, f"ComfyUI /free 返回 HTTP {resp.status_code}"
        except Exception:
            return False, "ComfyUI 服务未启动（跳过远端 /free，执行本地内存与 CUDA 清理）"

    def _clear_local_cuda_cache(self) -> bool:
        gc.collect()
        try:
            import torch  # type: ignore[import-not-found]

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
                torch.cuda.ipc_collect()
                return True
        except Exception:
            pass
        return False

    def force_free_vram(self, *, reason: str = "manual_free", job_id: str | None = None) -> dict[str, Any]:
        """显式触发显存回收（ComfyUI /free + gc + CUDA cache），并记录审计快照。"""
        before = self.probe_vram()
        comfy_ok, comfy_msg = self._call_comfyui_free_sync(unload_models=True, free_memory=True)
        cuda_cleared = self._clear_local_cuda_cache()
        after = self.probe_vram()
        with self._thread_lock:
            prev_fam = self._last_model_family or "none"
            self._last_model_family = None
            self._total_teardowns += 1
            ev = VRAMLeaseAuditEvent(
                event_id=uuid.uuid4().hex[:10],
                event_type=reason,
                model_family=prev_fam,
                job_id=job_id,
                required_vram_gb=0.0,
                vram_free_before_mib=before.vram_free_mib,
                vram_free_after_mib=after.vram_free_mib,
                detail=f"{comfy_msg} | cuda_empty_cache={cuda_cleared}",
            )
            self._audit_log.appendleft(ev)
        return {
            "ok": True,
            "reason": reason,
            "comfyui_unloaded": comfy_ok,
            "comfyui_message": comfy_msg,
            "cuda_cache_cleared": cuda_cleared,
            "vram_free_before_mib": before.vram_free_mib,
            "vram_free_after_mib": after.vram_free_mib,
            "reclaimed_mib": max(0, after.vram_free_mib - before.vram_free_mib),
            "snapshot": after.to_dict(),
        }

    def check_idle_unload(self) -> bool:
        """若 GPU 长时间空闲且残留上次模型家族权重，自动执行空闲释放。"""
        with self._thread_lock:
            if self._active_lease is not None or self._last_model_family is None or self._last_released_mono is None:
                return False
            idle_sec = time.perf_counter() - self._last_released_mono
            if idle_sec < self.idle_unload_sec:
                return False
        self.force_free_vram(reason="idle_unload")
        return True

    def acquire_sync(
        self,
        *,
        model_family: str,
        job_id: str | None = None,
        required_vram_gb: float | None = None,
        strict_vram_check: bool = False,
        wait_timeout_sec: float = 30.0,
    ) -> ActiveVRAMLease:
        """
        同步获取单卡 RTX 4080 独占显存租约（供后台线程 Worker 安全调用）。
        严格保证：同一时刻全机最多 1 个任务持有租约；跨模型家族自动 Teardown 清理显存。
        """
        budget = self.get_budget(model_family)
        req_gb = float(required_vram_gb if required_vram_gb is not None else budget.required_vram_gb)

        # 红线守卫：单任务需求超过 RTX 4080 物理安全上限（默认 14.5 GB）时直接拒绝防止必现 OOM
        pre_snap = self.probe_vram()
        safe_cap_gb = pre_snap.safe_usable_gb if pre_snap.available and pre_snap.safe_usable_gb > 0 else 14.5
        if req_gb > safe_cap_gb:
            with self._thread_lock:
                self._total_oom_blocks += 1
                self._audit_log.appendleft(
                    VRAMLeaseAuditEvent(
                        event_id=uuid.uuid4().hex[:10],
                        event_type="oom_guard_blocked",
                        model_family=model_family,
                        job_id=job_id,
                        required_vram_gb=req_gb,
                        vram_free_before_mib=pre_snap.vram_free_mib,
                        vram_free_after_mib=pre_snap.vram_free_mib,
                        detail=f"申请显存 {req_gb:.1f}GB 超过单卡安全上限 {safe_cap_gb:.1f}GB，已主动防爆熔断",
                    )
                )
            raise VRAMInsufficientError(model_family, req_gb, pre_snap.free_gb, safe_cap_gb)

        t_wait0 = time.perf_counter()
        got_sem = self._exclusive_sem.acquire(timeout=max(1.0, wait_timeout_sec))
        if not got_sem:
            raise ConflictError(f"等待 RTX 4080 独占显存锁超时（>{wait_timeout_sec:.0f}s）")

        try:
            self._file_lock.acquire(timeout_sec=max(1.0, wait_timeout_sec))
        except Exception:
            self._exclusive_sem.release()
            raise

        wait_ms = int(round((time.perf_counter() - t_wait0) * 1000))
        teardown_ran = False
        switched_from: str | None = None

        try:
            with self._thread_lock:
                prev_family = self._last_model_family
                need_switch = prev_family is not None and prev_family != model_family

            snap_before = self.probe_vram()

            # 切换模型家族或当前空闲显存低于需求时，先执行 Pre-Switch Teardown
            if need_switch or (snap_before.available and snap_before.free_gb < req_gb):
                switched_from = prev_family
                teardown_ran = True
                self._call_comfyui_free_sync(unload_models=True, free_memory=True)
                self._clear_local_cuda_cache()
                snap_after_td = self.probe_vram()
                with self._thread_lock:
                    self._total_teardowns += 1
                    self._audit_log.appendleft(
                        VRAMLeaseAuditEvent(
                            event_id=uuid.uuid4().hex[:10],
                            event_type="teardown_switch",
                            model_family=model_family,
                            job_id=job_id,
                            required_vram_gb=req_gb,
                            vram_free_before_mib=snap_before.vram_free_mib,
                            vram_free_after_mib=snap_after_td.vram_free_mib,
                            detail=f"模型切换卸载：{switched_from or 'idle'} -> {model_family}",
                        )
                    )
                snap_before = snap_after_td

            # 若开启严格物理显存校验且清理后仍不足，主动抛出 409 防 CUDA OOM
            if strict_vram_check and snap_before.available and snap_before.free_gb < req_gb:
                with self._thread_lock:
                    self._total_oom_blocks += 1
                    self._audit_log.appendleft(
                        VRAMLeaseAuditEvent(
                            event_id=uuid.uuid4().hex[:10],
                            event_type="oom_guard_blocked",
                            model_family=model_family,
                            job_id=job_id,
                            required_vram_gb=req_gb,
                            vram_free_before_mib=snap_before.vram_free_mib,
                            vram_free_after_mib=snap_before.vram_free_mib,
                            detail=f"释放后空闲显存 {snap_before.free_gb:.2f}GB 仍低于需求 {req_gb:.1f}GB",
                        )
                    )
                raise VRAMInsufficientError(model_family, req_gb, snap_before.free_gb, safe_cap_gb)

            lease = ActiveVRAMLease(
                lease_id=uuid.uuid4().hex[:12],
                job_id=job_id,
                model_family=model_family,
                required_vram_gb=req_gb,
                acquired_at=utc_now_iso(),
                acquired_mono=time.perf_counter(),
                switched_from_family=switched_from,
                teardown_executed=teardown_ran,
                vram_free_before_mib=snap_before.vram_free_mib,
            )
            with self._thread_lock:
                self._current_concurrency += 1
                self._peak_concurrency = max(self._peak_concurrency, self._current_concurrency)
                self._total_leases_granted += 1
                self._active_lease = lease
                self._audit_log.appendleft(
                    VRAMLeaseAuditEvent(
                        event_id=uuid.uuid4().hex[:10],
                        event_type="acquired",
                        model_family=model_family,
                        job_id=job_id,
                        required_vram_gb=req_gb,
                        vram_free_before_mib=snap_before.vram_free_mib,
                        vram_free_after_mib=snap_before.vram_free_mib,
                        wait_ms=wait_ms,
                        detail=f"已授予单卡独占租约（并发={self._current_concurrency}/1）",
                    )
                )
            return lease
        except Exception:
            self._file_lock.release()
            self._exclusive_sem.release()
            raise

    def release_sync(self, lease: ActiveVRAMLease, *, post_cleanup: bool = False) -> GPUHardwareSnapshot:
        """释放单卡独占显存租约，可选执行后置显存回收并记录回落基线。"""
        hold_ms = int(round((time.perf_counter() - lease.acquired_mono) * 1000))
        try:
            if post_cleanup:
                self._clear_local_cuda_cache()
            snap_after = self.probe_vram()
            with self._thread_lock:
                self._current_concurrency = max(0, self._current_concurrency - 1)
                if self._active_lease and self._active_lease.lease_id == lease.lease_id:
                    self._active_lease = None
                self._last_model_family = lease.model_family
                self._last_released_mono = time.perf_counter()
                self._audit_log.appendleft(
                    VRAMLeaseAuditEvent(
                        event_id=uuid.uuid4().hex[:10],
                        event_type="released",
                        model_family=lease.model_family,
                        job_id=lease.job_id,
                        required_vram_gb=lease.required_vram_gb,
                        vram_free_before_mib=lease.vram_free_before_mib,
                        vram_free_after_mib=snap_after.vram_free_mib,
                        hold_ms=hold_ms,
                        detail=f"租约释放完毕（耗时 {hold_ms}ms，空闲显存 {snap_after.free_gb:.2f}GB）",
                    )
                )
            return snap_after
        finally:
            self._file_lock.release()
            self._exclusive_sem.release()

    @asynccontextmanager
    async def lease_async(
        self,
        *,
        model_family: str,
        job_id: str | None = None,
        required_vram_gb: float | None = None,
        strict_vram_check: bool = False,
        post_cleanup: bool = False,
    ) -> AsyncIterator[ActiveVRAMLease]:
        lease = await asyncio.to_thread(
            self.acquire_sync,
            model_family=model_family,
            job_id=job_id,
            required_vram_gb=required_vram_gb,
            strict_vram_check=strict_vram_check,
        )
        try:
            yield lease
        finally:
            await asyncio.to_thread(self.release_sync, lease, post_cleanup=post_cleanup)

    def get_status(self) -> dict[str, Any]:
        self.check_idle_unload()
        snap = self.probe_vram()
        with self._thread_lock:
            active = self._active_lease.to_dict() if self._active_lease else None
            last_fam = self._last_model_family
            cur_conc = self._current_concurrency
            peak_conc = self._peak_concurrency
            total_granted = self._total_leases_granted
            total_td = self._total_teardowns
            total_oom = self._total_oom_blocks
            recent = [asdict(e) for e in list(self._audit_log)[:25]]
        return {
            "hardware": snap.to_dict(),
            "dwm_reserve_gb": DWM_RESERVE_GB,
            "gpu_concurrency_limit": 1,
            "current_concurrency": cur_conc,
            "peak_concurrency_observed": peak_conc,
            "active_lease": active,
            "last_model_family": last_fam,
            "total_leases_granted": total_granted,
            "total_teardowns": total_td,
            "total_oom_guard_blocks": total_oom,
            "idle_unload_sec": self.idle_unload_sec,
            "model_budgets": [asdict(b) for b in MODEL_VRAM_BUDGETS.values()],
            "recent_events": recent,
        }
