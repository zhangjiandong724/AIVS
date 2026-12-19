from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.database import DatabaseManager
from app.core.media_probe import find_media_binary
from app.main import create_app
from app.models.domain import Job, utc_now_iso


def _wait_for_terminal(client: TestClient, job_id: str, timeout_s: float = 8.0) -> dict:
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        data = client.get(f"/api/v1/jobs/{job_id}").json()
        if data["status"] in ("succeeded", "failed", "cancelled"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not reach terminal status within {timeout_s}s")


def _parse_sse_events(raw_text: str) -> list[dict]:
    events: list[dict] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip() or block.strip().startswith(":"):
            continue
        ev_type = None
        ev_data = None
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_type = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                ev_data = json.loads(line.split(":", 1)[1].strip())
        if ev_data is not None:
            events.append({"event": ev_type, "data": ev_data})
    return events


def test_5_concurrent_jobs_and_real_sse_progress_stream(client: TestClient) -> None:
    """Phase 1 红线实测：5 个并发异步任务并行执行，SSE 实时流推送增量进度并终态收尾。"""
    job_ids: list[str] = []
    for idx in range(5):
        r = client.post(
            "/api/v1/jobs",
            json={
                "job_type": "synthetic_workload",
                "requires_local_gpu": False,
                "payload": {"label": f"concurrent-{idx}", "steps": 5, "step_delay_ms": 35},
            },
        )
        assert r.status_code == 202, r.text
        job_ids.append(r.json()["id"])

    # 实时订阅第 5 个任务的 SSE 进度流，直至 succeeded 自动关闭
    with client.stream("GET", f"/api/v1/jobs/{job_ids[-1]}/events") as sse_resp:
        assert sse_resp.status_code == 200
        assert sse_resp.headers["content-type"].startswith("text/event-stream")
        raw_sse = "".join(sse_resp.iter_text())

    frames = _parse_sse_events(raw_sse)
    assert len(frames) >= 2, f"Expected snapshot + terminal SSE frames, got: {frames}"
    assert frames[0]["event"] == "snapshot"
    assert frames[-1]["data"]["status"] == "succeeded"
    assert frames[-1]["data"]["progress_pct"] == 100

    # 校验全部 5 个并发任务均成功完成
    for jid in job_ids:
        final = _wait_for_terminal(client, jid)
        assert final["status"] == "succeeded"
        assert final["progress_pct"] == 100
        assert final["result"]["steps_completed"] == 5


def test_local_gpu_exclusive_semaphore_enforces_strict_concurrency_1(client: TestClient) -> None:
    """RTX 4080 显存保护硬红线：4 个并发 GPU 任务严格串行，观测并发峰值必须恒等于 1。"""
    gpu_job_ids: list[str] = []
    for idx in range(4):
        r = client.post(
            "/api/v1/jobs",
            json={
                "job_type": "synthetic_workload",
                "requires_local_gpu": True,
                "payload": {"label": f"gpu-task-{idx}", "steps": 3, "step_delay_ms": 40},
            },
        )
        assert r.status_code == 202
        gpu_job_ids.append(r.json()["id"])

    for jid in gpu_job_ids:
        final = _wait_for_terminal(client, jid)
        assert final["status"] == "succeeded"

    q_status = client.get("/api/v1/jobs/queue-status").json()
    assert q_status["gpu_concurrency_limit"] == 1
    assert q_status["gpu_peak_concurrency_observed"] == 1
    assert q_status["active_gpu_job_id"] is None


def test_auto_retry_backoff_failure_and_manual_retry(client: TestClient) -> None:
    # 1. 瞬时失败 1 次，允许重试 2 次 -> 自动恢复成功
    r_ok = client.post(
        "/api/v1/jobs",
        json={
            "job_type": "synthetic_workload",
            "max_retries": 2,
            "payload": {"label": "transient-ok", "steps": 2, "step_delay_ms": 15, "fail_times": 1},
        },
    )
    assert r_ok.status_code == 202
    fin_ok = _wait_for_terminal(client, r_ok.json()["id"])
    assert fin_ok["status"] == "succeeded"
    assert fin_ok["retry_count"] == 1

    # 2. 持续失败超过自动重试上限 -> 落盘 failed -> 手动 retry 后仍可触发执行
    r_fail = client.post(
        "/api/v1/jobs",
        json={
            "job_type": "synthetic_workload",
            "max_retries": 1,
            "payload": {"label": "always-fail", "steps": 2, "step_delay_ms": 15, "fail_times": 2},
        },
    )
    jid = r_fail.json()["id"]
    fin_fail = _wait_for_terminal(client, jid)
    assert fin_fail["status"] == "failed"
    assert fin_fail["retry_count"] == 1

    # 第 2 次重试时 retry_count=2 >= fail_times=2，应手动重试成功！
    r_manual = client.post(f"/api/v1/jobs/{jid}/retry")
    assert r_manual.status_code == 202
    fin_recovered = _wait_for_terminal(client, jid)
    assert fin_recovered["status"] == "succeeded"
    assert fin_recovered["retry_count"] == 2

    # 已成功任务不允许重复 retry -> 409
    assert client.post(f"/api/v1/jobs/{jid}/retry").status_code == 409


def test_cooperative_cancel_and_red_team_rejections(client: TestClient) -> None:
    # 红队非法输入拦截
    assert client.post("/api/v1/jobs", json={"job_type": "hack_exec"}).status_code == 400
    assert (
        client.post(
            "/api/v1/jobs",
            json={"job_type": "synthetic_workload", "project_id": "nonexistent-proj"},
        ).status_code
        == 404
    )
    assert client.get("/api/v1/jobs/nonexistent-job/events").status_code == 404

    # 真实运行中任务协作取消
    r_slow = client.post(
        "/api/v1/jobs",
        json={
            "job_type": "synthetic_workload",
            "payload": {"label": "slow-cancel", "steps": 30, "step_delay_ms": 80},
        },
    )
    jid = r_slow.json()["id"]
    time.sleep(0.1)
    r_cancel = client.post(f"/api/v1/jobs/{jid}/cancel")
    assert r_cancel.status_code == 200

    final = _wait_for_terminal(client, jid)
    assert final["status"] == "cancelled"

    # 已取消终态再次取消 -> 409
    assert client.post(f"/api/v1/jobs/{jid}/cancel").status_code == 409


def test_service_restart_auto_recovers_interrupted_jobs(test_settings: Settings) -> None:
    """模拟服务崩溃/重启后：running 滞留任务与 queued 排队任务自动恢复跑完，超限任务不死循环。"""
    mgr = DatabaseManager(test_settings)
    now = utc_now_iso()
    try:
        with mgr.session_factory() as db:
            j_crashed = Job(
                job_type="synthetic_workload",
                requires_local_gpu=0,
                status="running",
                progress_pct=45,
                payload_json=json.dumps({"label": "crashed-recover", "steps": 3, "step_delay_ms": 20}),
                retry_count=0,
                created_at=now,
                updated_at=now,
            )
            j_queued = Job(
                job_type="synthetic_workload",
                requires_local_gpu=1,
                status="queued",
                progress_pct=0,
                payload_json=json.dumps({"label": "queued-recover", "steps": 2, "step_delay_ms": 20}),
                retry_count=0,
                created_at=now,
                updated_at=now,
            )
            j_exhausted = Job(
                job_type="synthetic_workload",
                requires_local_gpu=0,
                status="running",
                progress_pct=60,
                payload_json=json.dumps({"label": "exhausted", "steps": 2, "max_retries": 2}),
                retry_count=2,
                created_at=now,
                updated_at=now,
            )
            db.add_all([j_crashed, j_queued, j_exhausted])
            db.commit()
            id_crashed, id_queued, id_exhausted = j_crashed.id, j_queued.id, j_exhausted.id
    finally:
        mgr.dispose()

    # 拉起全新应用实例，模拟服务重启启动恢复
    app = create_app(test_settings, auto_recover_jobs=True)
    with TestClient(app) as tc:
        qs = tc.get("/api/v1/jobs/queue-status").json()
        assert qs["recovered_on_startup"] == 2

        res_crashed = _wait_for_terminal(tc, id_crashed)
        res_queued = _wait_for_terminal(tc, id_queued)
        res_exhausted = tc.get(f"/api/v1/jobs/{id_exhausted}").json()

        assert res_crashed["status"] == "succeeded"
        assert res_crashed["retry_count"] == 1
        assert res_queued["status"] == "succeeded"
        assert res_queued["retry_count"] == 0
        assert res_exhausted["status"] == "failed"
        assert "最大自动重试" in (res_exhausted["error_message"] or "")


def test_builtin_async_directory_mount_and_compliance_audit_handlers(
    client: TestClient, tmp_path: Path
) -> None:
    ffmpeg = find_media_binary("ffmpeg")
    assert ffmpeg is not None
    drop = tmp_path / "async_drop"
    drop.mkdir()
    img1 = drop / "product_angle_1.png"
    img2 = drop / "product_angle_2.png"
    for p, color in ((img1, "0x0f172a"), (img2, "0x3b82f6")):
        proc = subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={color}:s=640x640:d=1", "-frames:v", "1", str(p)],
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0
    (drop / "ignore_me.exe").write_bytes(b"MZ")

    # 1. 提交大目录异步挂载任务 + 订阅 SSE 进度流
    r_job = client.post(
        "/api/v1/jobs",
        json={
            "job_type": "media_mount_directory",
            "payload": {"directory": str(drop), "license_status": "unverified"},
        },
    )
    assert r_job.status_code == 202
    jid = r_job.json()["id"]

    with client.stream("GET", f"/api/v1/jobs/{jid}/events") as sse:
        frames = _parse_sse_events("".join(sse.iter_text()))
    assert frames[-1]["data"]["status"] == "succeeded"

    done_job = client.get(f"/api/v1/jobs/{jid}").json()
    assert done_job["result"]["mounted_count"] == 2
    assert done_job["result"]["skipped_count"] == 1
    media_ids = done_job["result"]["media_ids"]

    # 2. 创建商业项目绑定这两个素材，并人为删除 img2 模拟外部硬盘掉盘 -> 异步合规巡检必须双检命中！
    proj = client.post(
        "/api/v1/projects",
        json={
            "title": "异步巡检验证项目",
            "blueprint_type": "product_ad",
            "intake_source": "自有素材",
            "goal": "品牌宣传",
            "brief_text": "验证离线文件与版权双巡检",
        },
    ).json()
    client.post(
        f"/api/v1/projects/{proj['id']}/bible-assets",
        json={
            "asset_type": "product",
            "name": "双视角产品图",
            "canonical_prompt": "产品主体",
            "anchor_media_ids": media_ids,
            "locked": True,
        },
    )
    img2.unlink()  # 模拟外部挂载文件被移走

    r_audit = client.post(
        "/api/v1/jobs",
        json={"job_type": "project_compliance_audit", "project_id": proj["id"]},
    )
    assert r_audit.status_code == 202
    audit_done = _wait_for_terminal(client, r_audit.json()["id"])
    assert audit_done["status"] == "succeeded"
    assert audit_done["result"]["missing_on_disk_count"] == 1
    assert audit_done["result"]["watermark_enforced"] is True
    assert audit_done["result"]["master_export_allowed"] is False
