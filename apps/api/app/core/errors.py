from __future__ import annotations

from typing import Any


class DomainError(Exception):
    """AIVS 2.0 统一领域异常基类，保证全部错误以机器可读信封返回。"""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.detail = detail or {}


class NotFoundError(DomainError):
    def __init__(self, resource: str, resource_id: str) -> None:
        super().__init__(
            code="NOT_FOUND",
            message=f"{resource}不存在：{resource_id}",
            status_code=404,
            detail={"resource": resource, "id": resource_id},
        )


class ConflictError(DomainError):
    def __init__(self, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(
            code="CONFLICT",
            message=message,
            status_code=409,
            detail=detail,
        )


class StateTransitionError(DomainError):
    def __init__(
        self,
        current_stage: str,
        target_stage: str,
        reason: str,
        code: str = "ILLEGAL_STATE_TRANSITION",
        detail: dict[str, Any] | None = None,
    ) -> None:
        payload = {"current_stage": current_stage, "target_stage": target_stage}
        if detail:
            payload.update(detail)
        super().__init__(
            code=code,
            message=reason,
            status_code=409,
            detail=payload,
        )


class AnimaticNotLockedError(StateTransitionError):
    """定律 3（Animatic-First）硬门禁：动态预演未锁定，严禁调用任何付费视频生成。"""

    def __init__(self, project_id: str, current_stage: str) -> None:
        super().__init__(
            current_stage=current_stage,
            target_stage="SHOT_PRODUCTION",
            code="ANIMATIC_NOT_LOCKED",
            reason="动态故事板预演（Animatic）尚未由负责人/客户确认锁定，硬门禁已阻断进入付费视频生产阶段。",
            detail={"project_id": project_id, "required_flag": "animatic_locked=true"},
        )


class AssetBibleIncompleteError(StateTransitionError):
    """定律 1（Asset-First）硬门禁：商业产品广告/企业宣传片必须先锁定产品或品牌圣经资产。"""

    def __init__(self, project_id: str, blueprint_type: str, missing_types: list[str]) -> None:
        super().__init__(
            current_stage="INTAKE",
            target_stage="BIBLE_LOCKED",
            code="ASSET_BIBLE_INCOMPLETE",
            reason=(
                f"蓝图 [{blueprint_type}] 遵循 Asset-First 定律，锁定圣经阶段前必须至少存在 1 项已锁定的"
                f" {' 或 '.join(missing_types)} 圣经资产。"
            ),
            detail={
                "project_id": project_id,
                "blueprint_type": blueprint_type,
                "required_any_locked_asset_types": missing_types,
            },
        )


class BudgetExceededError(DomainError):
    """算力预算熔断器（25% 报价硬红线）触发。"""

    def __init__(
        self,
        project_id: str,
        spent_cny: float,
        estimated_cny: float,
        budget_cap_cny: float,
    ) -> None:
        super().__init__(
            code="BUDGET_CIRCUIT_BREAKER",
            message=(
                f"项目算力预算熔断：当前已耗 ¥{spent_cny:.2f} + 本次预计 ¥{estimated_cny:.2f}"
                f" 超过项目红线 ¥{budget_cap_cny:.2f}，已强制拦截发包，请由负责人手动提额放行。"
            ),
            status_code=402,
            detail={
                "project_id": project_id,
                "spent_cny": spent_cny,
                "estimated_cny": estimated_cny,
                "projected_total_cny": round(spent_cny + estimated_cny, 2),
                "budget_cap_cny": budget_cap_cny,
            },
        )


class ComplianceGateError(DomainError):
    """物理级版权与合规拦截（未核验/已过期授权素材禁止释放无水印商用母版）。"""

    def __init__(self, project_id: str, blocked_media_ids: list[str]) -> None:
        super().__init__(
            code="COMPLIANCE_WATERMARK_ENFORCED",
            message=(
                f"合规硬门禁拦截：项目关联的 {len(blocked_media_ids)} 项素材处于未核验或授权已过期状态，"
                "禁止导出无水印商用母版。"
            ),
            status_code=409,
            detail={
                "project_id": project_id,
                "watermark_enforced": True,
                "blocked_media_ids": blocked_media_ids,
            },
        )
