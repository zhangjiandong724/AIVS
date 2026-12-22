from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.commercial_os import (
    AigcCompliancePolicy,
    CommercialDashboardResponse,
    ProjectReconciliationDetailResponse,
    build_commercial_dashboard,
    get_project_reconciliation_detail,
    load_aigc_policy,
    save_aigc_policy,
)
from app.core.errors import NotFoundError
from app.core.vram_arbiter import VRAMLeaseManager
from app.deps import get_db, get_vram_arbiter
from app.models.domain import Project

router = APIRouter(prefix="/api/v1/commercial", tags=["commercial-os-and-aigc"])


class UpdateAigcPolicyRequest(BaseModel):
    explicit_badge_enabled: bool = True
    badge_text: str = Field(default="AI 辅助生成 · AIGC", min_length=2, max_length=40)
    end_card_disclosure_enabled: bool = True
    implicit_metadata_enabled: bool = True
    provider_label: str = Field(default="AIVS 2.0 Studio", min_length=2, max_length=60)


@router.get(
    "/dashboard",
    response_model=CommercialDashboardResponse,
    summary="获取单人商业接单 OS 全景经营大盘（报价/实耗/废片率/毛利率/与 cost_ledger 误差 ¥0.00 对账）",
)
def get_commercial_dashboard_endpoint(
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> CommercialDashboardResponse:
    return build_commercial_dashboard(db, settings=vram_arbiter.settings)


@router.get(
    "/projects/{project_id}/reconcile",
    response_model=ProjectReconciliationDetailResponse,
    summary="获取单项目穿透式财务审计对账单（含逐笔 cost_ledger 明细与 ¥0.00 误差核验）",
)
def get_project_reconcile_endpoint(
    project_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> ProjectReconciliationDetailResponse:
    return get_project_reconciliation_detail(db, settings=vram_arbiter.settings, project_id=project_id)


@router.get(
    "/projects/{project_id}/aigc-compliance",
    response_model=AigcCompliancePolicy,
    summary="获取项目 AIGC 显式角标与隐式元数据合规配置",
)
def get_aigc_policy_endpoint(
    project_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> AigcCompliancePolicy:
    if not db.get(Project, project_id):
        raise NotFoundError("制片项目", project_id)
    return load_aigc_policy(vram_arbiter.settings, project_id)


@router.put(
    "/projects/{project_id}/aigc-compliance",
    response_model=AigcCompliancePolicy,
    summary="更新项目 AIGC 显式角标、片尾声明与 MP4 隐式元数据标识开关",
)
def put_aigc_policy_endpoint(
    project_id: str,
    payload: UpdateAigcPolicyRequest,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> AigcCompliancePolicy:
    if not db.get(Project, project_id):
        raise NotFoundError("制片项目", project_id)
    policy = AigcCompliancePolicy(
        project_id=project_id,
        explicit_badge_enabled=payload.explicit_badge_enabled,
        badge_text=payload.badge_text.strip(),
        end_card_disclosure_enabled=payload.end_card_disclosure_enabled,
        implicit_metadata_enabled=payload.implicit_metadata_enabled,
        provider_label=payload.provider_label.strip(),
    )
    return save_aigc_policy(vram_arbiter.settings, policy)
