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
        reserved_cny: float = 0.0,
    ) -> None:
        projected = round(spent_cny + reserved_cny + estimated_cny, 2)
        reserve_note = f" + 并发预占 ¥{reserved_cny:.2f}" if reserved_cny > 0 else ""
        super().__init__(
            code="BUDGET_CIRCUIT_BREAKER",
            message=(
                f"项目算力预算熔断：当前已耗 ¥{spent_cny:.2f}{reserve_note} + 本次预计 ¥{estimated_cny:.2f}"
                f" 超过项目红线 ¥{budget_cap_cny:.2f}，已强制拦截发包，请由负责人手动提额放行。"
            ),
            status_code=402,
            detail={
                "project_id": project_id,
                "spent_cny": spent_cny,
                "reserved_cny": round(reserved_cny, 2),
                "estimated_cny": estimated_cny,
                "projected_total_cny": projected,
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


class ProviderConfigError(DomainError):
    """模型供应商配置缺失或参数不合法。"""

    def __init__(self, slot: str, provider: str, reason: str) -> None:
        super().__init__(
            code="PROVIDER_CONFIG_ERROR",
            message=f"模型槽位 [{slot}]（驱动 {provider}）配置不完整或非法：{reason}",
            status_code=400,
            detail={"slot": slot, "provider": provider, "reason": reason},
        )


class ProviderInvocationError(DomainError):
    """上游模型或本地推理引擎调用失败。"""

    def __init__(
        self,
        slot: str,
        provider: str,
        model_name: str,
        reason: str,
        *,
        http_status: int | None = None,
    ) -> None:
        super().__init__(
            code="PROVIDER_INVOCATION_ERROR",
            message=f"模型调用失败 [{slot}/{provider}/{model_name}]：{reason}",
            status_code=502,
            detail={
                "slot": slot,
                "provider": provider,
                "model_name": model_name,
                "http_status": http_status,
                "reason": reason,
            },
        )


class StructuredOutputValidationError(DomainError):
    """LLM 结构化输出在达到最大修复重试后仍未通过 Pydantic Schema 校验。"""

    def __init__(self, schema_name: str, attempts: int, last_error: str) -> None:
        super().__init__(
            code="STRUCTURED_OUTPUT_INVALID",
            message=f"模型输出经 {attempts} 次强 Schema 校验与自愈重试后仍不符合 [{schema_name}] 契约：{last_error}",
            status_code=502,
            detail={"schema_name": schema_name, "attempts": attempts, "last_error": last_error},
        )
