from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_endpoint_reports_wal_11_tables_and_toolchain(client: TestClient) -> None:
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["database"]["journal_mode"] == "wal"
    assert data["database"]["foreign_keys"] is True
    assert data["database"]["domain_table_count"] == 11
    assert data["database"]["alembic_revision"] == "20261219_0001"
    assert "python" in data["toolchain"]
    assert "gpu" in data["toolchain"]


def test_full_crud_filtering_archive_and_error_envelope(client: TestClient) -> None:
    # 1. Series CRUD
    s = client.post("/api/v1/series", json={"title": "高端护肤广告季", "blueprint_type": "product_ad"}).json()
    assert client.get(f"/api/v1/series/{s['id']}").status_code == 200
    s_upd = client.patch(f"/api/v1/series/{s['id']}", json={"title": "高端护肤 2026 春季"}).json()
    assert s_upd["title"] == "高端护肤 2026 春季"

    # 2. Project CRUD + search + archive filtering
    p1 = client.post(
        "/api/v1/projects",
        json={
            "title": "金萃面霜 30s 抖音广告",
            "blueprint_type": "product_ad",
            "intake_source": "有构思，无文案",
            "goal": "产品销售",
            "brief_text": "展现质地与奢华玻璃瓶身。",
            "series_id": s["id"],
        },
    ).json()
    p2 = client.post(
        "/api/v1/projects",
        json={
            "title": "创始人品牌访谈口播",
            "blueprint_type": "talking_head",
            "intake_source": "有文案，需要深化创意",
            "goal": "商业获客",
            "brief_text": "创始人讲述十年研发故事。",
        },
    ).json()

    # 按蓝图和关键词筛选
    filtered = client.get("/api/v1/projects", params={"blueprint_type": "product_ad", "q": "金萃"}).json()
    assert len(filtered) == 1 and filtered[0]["id"] == p1["id"]

    # 归档 p2 -> 默认列表隐藏，include_archived=true 可见
    assert client.post(f"/api/v1/projects/{p2['id']}/transition", json={"target_stage": "ARCHIVED"}).status_code == 200
    assert len(client.get("/api/v1/projects").json()) == 1
    assert len(client.get("/api/v1/projects", params={"include_archived": True}).json()) == 2

    # 3. 404 统一错误信封校验
    r_404 = client.get("/api/v1/projects/non-existent-id")
    assert r_404.status_code == 404
    err = r_404.json()["error"]
    assert err["code"] == "NOT_FOUND"
    assert "不存在" in err["message"]

    # 4. 422 空白标题校验
    r_422 = client.post(
        "/api/v1/projects",
        json={
            "title": "   ",
            "blueprint_type": "product_ad",
            "intake_source": "自有素材",
            "goal": "产品销售",
            "brief_text": "valid",
        },
    )
    assert r_422.status_code == 422
    assert r_422.json()["error"]["code"] == "VALIDATION_ERROR"

    # 5. 删除项目与系列
    assert client.delete(f"/api/v1/projects/{p1['id']}").status_code == 204
    assert client.delete(f"/api/v1/projects/{p2['id']}").status_code == 204
    assert client.delete(f"/api/v1/series/{s['id']}").status_code == 204
