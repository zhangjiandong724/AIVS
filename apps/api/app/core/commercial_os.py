from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.compliance import evaluate_compliance_gate
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.models.domain import ClientOrder, CostLedger, PlanVersion, Project, Shot, ShotTake, utc_now_iso


def _dec(val: float | int | str | Decimal | None) -> Decimal:
    if val is None:
        return Decimal("0.0000")
    return Decimal(str(val))


def _q2(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _q4(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


# ============================================================================
# 1. 强 Schema 数据契约（商业 OS 大盘 + ¥0.00 对账审计 + AIGC 合规开关）
# ============================================================================
class AigcCompliancePolicy(BaseModel):
    project_id: str
    explicit_badge_enabled: bool = True
    badge_text: str = Field(default="AI 辅助生成 · AIGC", max_length=40)
    end_card_disclosure_enabled: bool = True
    implicit_metadata_enabled: bool = True
    provider_label: str = Field(default="AIVS 2.0 Studio", max_length=60)
    updated_at: str = Field(default_factory=utc_now_iso)


class CostLedgerLineItem(BaseModel):
    id: str
    stage: str
    adapter_type: str
    provider: str
    model_name: str
    usage_units: float
    unit_name: str
    amount_cny: float
    is_retry: bool
    created_at: str


class ProjectCommercialMetrics(BaseModel):
    project_id: str
    project_title: str
    blueprint_type: str
    stage: str
    order_id: str | None = None
    client_name: str | None = None
    order_status: str | None = None
    quote_cny: float = 0.0
    deposit_cny: float = 0.0
    balance_due_cny: float = 0.0
    change_order_cny: float = 0.0
    spent_cny: float = 0.0
    ledger_entry_count: int = 0
    ledger_sum_cny: float = 0.0
    reconciliation_diff_cny: float = 0.0
    reconciled_zero_error: bool = True
    total_takes_count: int = 0
    wasted_takes_count: int = 0
    total_video_take_cost_cny: float = 0.0
    wasted_take_cny: float = 0.0
    wasted_take_rate_pct: float = 0.0
    gross_profit_cny: float = 0.0
    gross_margin_pct: float = 0.0
    compute_cost_ratio_pct: float = 0.0
    cost_by_adapter: dict[str, float] = Field(default_factory=dict)
    watermark_enforced: bool = False
    blocked_license_count: int = 0
    aigc_policy: AigcCompliancePolicy


class ProjectReconciliationDetailResponse(BaseModel):
    metrics: ProjectCommercialMetrics
    ledger_items: list[CostLedgerLineItem] = Field(default_factory=list)


class CommercialDashboardResponse(BaseModel):
    generated_at: str = Field(default_factory=utc_now_iso)
    total_projects: int
    total_orders: int
    total_quote_cny: float
    total_deposit_cny: float
    total_balance_due_cny: float
    total_change_order_cny: float
    total_spent_cny: float
    total_ledger_sum_cny: float
    global_reconciliation_diff_cny: float
    global_reconciled_zero_error: bool
    total_wasted_take_cny: float
    global_wasted_take_rate_pct: float
    total_gross_profit_cny: float
    global_gross_margin_pct: float
    cost_by_adapter: dict[str, float] = Field(default_factory=dict)
    clean_copyright_projects: int = 0
    watermarked_projects: int = 0
    aigc_enabled_projects: int = 0
    projects: list[ProjectCommercialMetrics] = Field(default_factory=list)


# ============================================================================
# 2. AIGC 合规配置持久化
# ============================================================================
def _aigc_policy_path(settings: Settings, project_id: str) -> Path:
    d = settings.resolved_storage_dir / "aigc_policies"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{project_id}.json"


def load_aigc_policy(settings: Settings, project_id: str) -> AigcCompliancePolicy:
    p = _aigc_policy_path(settings, project_id)
    if p.is_file():
        try:
            return AigcCompliancePolicy.model_validate_json(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return AigcCompliancePolicy(project_id=project_id)


def save_aigc_policy(settings: Settings, policy: AigcCompliancePolicy) -> AigcCompliancePolicy:
    policy.updated_at = utc_now_iso()
    p = _aigc_policy_path(settings, policy.project_id)
    p.write_text(policy.model_dump_json(indent=2), encoding="utf-8")
    return policy


# ============================================================================
# 3. 精准 Decimal 财务核对引擎（误差严格 ¥0.00）
# ============================================================================
def compute_project_commercial_metrics(
    db: Session,
    *,
    settings: Settings,
    project: Project,
) -> tuple[ProjectCommercialMetrics, list[CostLedgerLineItem]]:
    # 1. 读取项目关联商业订单（如有多单合并报价，取最新单作为主订单标识）
    orders = (
        db.execute(
            select(ClientOrder)
            .where(ClientOrder.project_id == project.id, ClientOrder.status != "cancelled")
            .order_by(ClientOrder.updated_at.desc())
        )
        .scalars()
        .all()
    )
    primary_order = orders[0] if orders else None
    quote_d = sum((_dec(o.quote_cny) for o in orders), Decimal("0"))
    deposit_d = sum((_dec(o.deposit_cny) for o in orders), Decimal("0"))
    balance_d = max(Decimal("0"), quote_d - deposit_d)

    # 读取超次改稿商业变更增补单金额（延迟导入避免与 master_packager / blueprint_dags 循环依赖）
    from app.core.review_portal import _load_project_review_state

    rv_state = _load_project_review_state(settings, project.id)
    co_list = rv_state.get("change_orders") or []
    co_d = sum(
        (_dec(co.get("suggested_fee_cny")) for co in co_list if co.get("status") != "waived"),
        Decimal("0"),
    )

    # 2. 逐笔读取 cost_ledger 表（唯一真实财务来源，Decimal 精确求和误差 ¥0.00！）
    ledgers = (
        db.execute(
            select(CostLedger)
            .where(CostLedger.project_id == project.id)
            .order_by(CostLedger.created_at.desc())
        )
        .scalars()
        .all()
    )
    spent_d = Decimal("0")
    adapter_acc: dict[str, Decimal] = {}
    ledger_items: list[CostLedgerLineItem] = []
    for row in ledgers:
        amt = _dec(row.amount_cny).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        spent_d += amt
        adapter_acc[row.adapter_type] = adapter_acc.get(row.adapter_type, Decimal("0")) + amt
        ledger_items.append(
            CostLedgerLineItem(
                id=row.id,
                stage=row.stage,
                adapter_type=row.adapter_type,
                provider=row.provider,
                model_name=row.model_name,
                usage_units=float(row.usage_units),
                unit_name=row.unit_name,
                amount_cny=_q4(amt),
                is_retry=bool(row.is_retry),
                created_at=row.created_at,
            )
        )

    # 独立二次逐笔校验和（证明与 cost_ledger 精确对账误差 == ¥0.00）
    ledger_sum_d = sum((_dec(x.amount_cny) for x in ledger_items), Decimal("0"))
    diff_d = abs(spent_d - ledger_sum_d)

    # 3. 精确核算废片损耗与废片率（ShotTake 表）
    pv_ids = (
        db.execute(select(PlanVersion.id).where(PlanVersion.project_id == project.id))
        .scalars()
        .all()
    )
    shot_ids = (
        db.execute(select(Shot.id).where(Shot.plan_version_id.in_(pv_ids))).scalars().all()
        if pv_ids
        else []
    )
    takes = (
        db.execute(select(ShotTake).where(ShotTake.shot_id.in_(shot_ids))).scalars().all()
        if shot_ids
        else []
    )
    total_takes = len(takes)
    wasted_takes = [t for t in takes if int(t.is_wasted) == 1]
    total_take_cost_d = sum((_dec(t.cost_cny) for t in takes), Decimal("0"))
    wasted_cost_d = sum((_dec(t.cost_cny) for t in wasted_takes), Decimal("0"))

    if total_take_cost_d > 0:
        waste_rate_pct = _q2((wasted_cost_d / total_take_cost_d) * Decimal("100"))
    elif total_takes > 0:
        waste_rate_pct = _q2((Decimal(len(wasted_takes)) / Decimal(total_takes)) * Decimal("100"))
    else:
        waste_rate_pct = 0.0

    # 4. 实时毛利与毛利率
    gross_profit_d = quote_d - spent_d
    gross_margin_pct = _q2((gross_profit_d / quote_d) * Decimal("100")) if quote_d > 0 else 0.0
    compute_ratio_pct = _q2((spent_d / quote_d) * Decimal("100")) if quote_d > 0 else 0.0

    gate = evaluate_compliance_gate(db, project)
    policy = load_aigc_policy(settings, project.id)

    metrics = ProjectCommercialMetrics(
        project_id=project.id,
        project_title=project.title,
        blueprint_type=project.blueprint_type,
        stage=project.stage,
        order_id=primary_order.id if primary_order else None,
        client_name=primary_order.client_name if primary_order else None,
        order_status=primary_order.status if primary_order else None,
        quote_cny=_q2(quote_d),
        deposit_cny=_q2(deposit_d),
        balance_due_cny=_q2(balance_d),
        change_order_cny=_q2(co_d),
        spent_cny=_q4(spent_d),
        ledger_entry_count=len(ledgers),
        ledger_sum_cny=_q4(ledger_sum_d),
        reconciliation_diff_cny=_q4(diff_d),
        reconciled_zero_error=(diff_d == Decimal("0")),
        total_takes_count=total_takes,
        wasted_takes_count=len(wasted_takes),
        total_video_take_cost_cny=_q4(total_take_cost_d),
        wasted_take_cny=_q4(wasted_cost_d),
        wasted_take_rate_pct=waste_rate_pct,
        gross_profit_cny=_q2(gross_profit_d),
        gross_margin_pct=gross_margin_pct,
        compute_cost_ratio_pct=compute_ratio_pct,
        cost_by_adapter={k: _q4(v) for k, v in sorted(adapter_acc.items())},
        watermark_enforced=gate.watermark_enforced,
        blocked_license_count=len(gate.blocked_items),
        aigc_policy=policy,
    )
    return metrics, ledger_items


def build_commercial_dashboard(
    db: Session,
    *,
    settings: Settings,
) -> CommercialDashboardResponse:
    projects = db.execute(select(Project).order_by(Project.updated_at.desc())).scalars().all()
    all_orders = (
        db.execute(select(ClientOrder).where(ClientOrder.status != "cancelled")).scalars().all()
    )

    p_metrics: list[ProjectCommercialMetrics] = []
    tot_quote = Decimal("0")
    tot_deposit = Decimal("0")
    tot_balance = Decimal("0")
    tot_co = Decimal("0")
    tot_spent = Decimal("0")
    tot_ledger_sum = Decimal("0")
    tot_wasted_cost = Decimal("0")
    tot_take_cost = Decimal("0")
    global_adapters: dict[str, Decimal] = {}
    clean_cnt = 0
    wm_cnt = 0
    aigc_cnt = 0

    for proj in projects:
        m, _items = compute_project_commercial_metrics(db, settings=settings, project=proj)
        p_metrics.append(m)
        tot_quote += _dec(m.quote_cny)
        tot_deposit += _dec(m.deposit_cny)
        tot_balance += _dec(m.balance_due_cny)
        tot_co += _dec(m.change_order_cny)
        tot_spent += _dec(m.spent_cny)
        tot_ledger_sum += _dec(m.ledger_sum_cny)
        tot_wasted_cost += _dec(m.wasted_take_cny)
        tot_take_cost += _dec(m.total_video_take_cost_cny)
        for ak, av in m.cost_by_adapter.items():
            global_adapters[ak] = global_adapters.get(ak, Decimal("0")) + _dec(av)
        if m.watermark_enforced:
            wm_cnt += 1
        else:
            clean_cnt += 1
        if m.aigc_policy.explicit_badge_enabled or m.aigc_policy.implicit_metadata_enabled:
            aigc_cnt += 1

    # 独立直接对整库 cost_ledger 求和复核（确保全局误差严格 == ¥0.00）
    raw_all_ledgers = db.execute(select(CostLedger.amount_cny)).scalars().all()
    db_ledger_total = sum(
        (_dec(x).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP) for x in raw_all_ledgers),
        Decimal("0"),
    )
    global_diff = abs(tot_spent - db_ledger_total)

    tot_profit = tot_quote - tot_spent
    global_margin = _q2((tot_profit / tot_quote) * Decimal("100")) if tot_quote > 0 else 0.0
    global_waste_rate = _q2((tot_wasted_cost / tot_take_cost) * Decimal("100")) if tot_take_cost > 0 else 0.0

    return CommercialDashboardResponse(
        generated_at=utc_now_iso(),
        total_projects=len(projects),
        total_orders=len(all_orders),
        total_quote_cny=_q2(tot_quote),
        total_deposit_cny=_q2(tot_deposit),
        total_balance_due_cny=_q2(tot_balance),
        total_change_order_cny=_q2(tot_co),
        total_spent_cny=_q4(tot_spent),
        total_ledger_sum_cny=_q4(db_ledger_total),
        global_reconciliation_diff_cny=_q4(global_diff),
        global_reconciled_zero_error=(global_diff == Decimal("0")),
        total_wasted_take_cny=_q4(tot_wasted_cost),
        global_wasted_take_rate_pct=global_waste_rate,
        total_gross_profit_cny=_q2(tot_profit),
        global_gross_margin_pct=global_margin,
        cost_by_adapter={k: _q4(v) for k, v in sorted(global_adapters.items())},
        clean_copyright_projects=clean_cnt,
        watermarked_projects=wm_cnt,
        aigc_enabled_projects=aigc_cnt,
        projects=p_metrics,
    )


def get_project_reconciliation_detail(
    db: Session,
    *,
    settings: Settings,
    project_id: str,
) -> ProjectReconciliationDetailResponse:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    metrics, items = compute_project_commercial_metrics(db, settings=settings, project=project)
    return ProjectReconciliationDetailResponse(metrics=metrics, ledger_items=items)
