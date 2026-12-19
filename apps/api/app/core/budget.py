from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import BudgetExceededError
from app.models.domain import ClientOrder, CostLedger, PlanVersion, Project, Shot, ShotTake

CENT = Decimal("0.01")


def _to_dec(val: float | int | Decimal | None) -> Decimal:
    if val is None:
        return Decimal("0.00")
    return Decimal(str(val))


def round_cny(val: float | int | Decimal) -> float:
    return float(_to_dec(val).quantize(CENT, rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class BudgetReservation:
    reservation_id: str
    project_id: str
    amount_cny: Decimal
    label: str = ""


class BudgetReservationRegistry:
    """线程/协程安全的在途算力预算并发预占账本。

    根治高并发抽卡/批量生图时多路同时通过预检导致穿透 25% 预算红线的竞态漏洞：
    1. 发包前在锁内校验 spent + reserved + estimated <= budget_cap_cny 并登记预占；
    2. 发包结束（无论成功、重试或异常超时）在 finally 中精确释放预占并落真实账单。
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._reservations: dict[str, BudgetReservation] = {}

    def get_reserved_decimal(self, project_id: str) -> Decimal:
        with self._lock:
            return sum(
                (r.amount_cny for r in self._reservations.values() if r.project_id == project_id),
                Decimal("0.00"),
            )

    def get_reserved_cny(self, project_id: str) -> float:
        return round_cny(self.get_reserved_decimal(project_id))

    def get_total_reserved_cny(self) -> float:
        with self._lock:
            total = sum((r.amount_cny for r in self._reservations.values()), Decimal("0.00"))
            return round_cny(total)

    def active_count(self, project_id: str | None = None) -> int:
        with self._lock:
            if project_id is None:
                return len(self._reservations)
            return sum(1 for r in self._reservations.values() if r.project_id == project_id)

    def reserve_atomic(
        self,
        db: Session,
        project: Project,
        estimated_cost_cny: float,
        *,
        label: str = "",
    ) -> BudgetReservation:
        est = _to_dec(estimated_cost_cny)
        if est < Decimal("0.00"):
            est = Decimal("0.00")

        with self._lock:
            snap = get_budget_snapshot(db, project, reservation_registry=self)
            spent = _to_dec(snap.spent_cny)
            reserved = _to_dec(snap.reserved_cny)
            cap = _to_dec(snap.budget_cap_cny)
            if spent + reserved + est > cap:
                raise BudgetExceededError(
                    project_id=project.id,
                    spent_cny=snap.spent_cny,
                    reserved_cny=snap.reserved_cny,
                    estimated_cny=round_cny(est),
                    budget_cap_cny=snap.budget_cap_cny,
                )

            token = BudgetReservation(
                reservation_id=uuid.uuid4().hex,
                project_id=project.id,
                amount_cny=est,
                label=label,
            )
            self._reservations[token.reservation_id] = token
            return token

    def release(self, reservation_id: str) -> None:
        with self._lock:
            self._reservations.pop(reservation_id, None)

    def clear_all(self) -> None:
        with self._lock:
            self._reservations.clear()


_GLOBAL_RESERVATION_REGISTRY = BudgetReservationRegistry()


def get_reservation_registry() -> BudgetReservationRegistry:
    return _GLOBAL_RESERVATION_REGISTRY


@dataclass(frozen=True)
class BudgetSnapshot:
    project_id: str
    budget_cap_cny: float
    spent_cny: float
    reserved_cny: float
    retry_cost_cny: float
    wasted_take_cny: float
    remaining_cny: float
    usage_pct: float
    warning_80pct: bool
    circuit_broken_100pct: bool
    ledger_count: int


def get_budget_snapshot(
    db: Session,
    project: Project,
    *,
    reservation_registry: BudgetReservationRegistry | None = None,
) -> BudgetSnapshot:
    """精确汇总项目实时算力消耗、并发在途预占、重试损耗、废片损耗及熔断状态（Decimal 零误差）。"""
    rows = db.execute(
        select(CostLedger.amount_cny, CostLedger.is_retry).where(CostLedger.project_id == project.id)
    ).all()

    spent = Decimal("0.00")
    retry_cost = Decimal("0.00")
    for amount, is_retry in rows:
        amt = _to_dec(amount)
        spent += amt
        if is_retry:
            retry_cost += amt

    registry = reservation_registry or _GLOBAL_RESERVATION_REGISTRY
    reserved = registry.get_reserved_decimal(project.id)

    # 汇总与本项目关联的已标记废片 Take 成本
    wasted_rows = db.execute(
        select(ShotTake.cost_cny)
        .join(Shot, ShotTake.shot_id == Shot.id)
        .join(PlanVersion, Shot.plan_version_id == PlanVersion.id)
        .where(PlanVersion.project_id == project.id, ShotTake.is_wasted == 1)
    ).scalars().all()
    wasted_take = sum((_to_dec(c) for c in wasted_rows), Decimal("0.00"))

    cap = _to_dec(project.budget_cap_cny)
    committed = spent + reserved
    remaining = max(Decimal("0.00"), cap - committed)

    if cap <= Decimal("0.00"):
        usage_pct = 100.0 if committed > Decimal("0.00") else 0.0
    else:
        usage_pct = float((committed / cap * Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP))

    warning_ratio = _to_dec(get_settings().budget_warning_ratio)
    warning_80 = cap > Decimal("0.00") and committed >= (cap * warning_ratio)
    circuit_broken = committed > cap or (cap > Decimal("0.00") and committed >= cap)

    return BudgetSnapshot(
        project_id=project.id,
        budget_cap_cny=round_cny(cap),
        spent_cny=round_cny(spent),
        reserved_cny=round_cny(reserved),
        retry_cost_cny=round_cny(retry_cost),
        wasted_take_cny=round_cny(wasted_take),
        remaining_cny=round_cny(remaining),
        usage_pct=usage_pct,
        warning_80pct=warning_80,
        circuit_broken_100pct=circuit_broken,
        ledger_count=len(rows),
    )


def assert_within_budget_cap(
    db: Session,
    project: Project,
    estimated_cost_cny: float,
    *,
    reservation_registry: BudgetReservationRegistry | None = None,
) -> BudgetSnapshot:
    """发包前硬守卫：若 实耗 + 并发预占 + 本次预计 > 项目预算红线，直接抛出 402 熔断异常。"""
    snap = get_budget_snapshot(db, project, reservation_registry=reservation_registry)
    projected = _to_dec(snap.spent_cny) + _to_dec(snap.reserved_cny) + _to_dec(estimated_cost_cny)
    cap = _to_dec(snap.budget_cap_cny)
    if projected > cap:
        raise BudgetExceededError(
            project_id=project.id,
            spent_cny=snap.spent_cny,
            reserved_cny=snap.reserved_cny,
            estimated_cny=round_cny(estimated_cost_cny),
            budget_cap_cny=snap.budget_cap_cny,
        )
    return snap


def compute_order_financials(db: Session, order: ClientOrder, project: Project) -> dict[str, float]:
    """计算商业订单实时毛利与算力占比（单人超级制片公司核心经营指标）。"""
    snap = get_budget_snapshot(db, project)
    quote = _to_dec(order.quote_cny)
    spent = _to_dec(snap.spent_cny)
    gross_profit = quote - spent
    if quote > Decimal("0.00"):
        gross_margin_pct = float((gross_profit / quote * Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP))
        compute_cost_ratio_pct = float((spent / quote * Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP))
    else:
        gross_margin_pct = 0.0
        compute_cost_ratio_pct = 0.0

    return {
        "quote_cny": round_cny(quote),
        "deposit_cny": round_cny(order.deposit_cny),
        "spent_cny": snap.spent_cny,
        "wasted_take_cny": snap.wasted_take_cny,
        "gross_profit_cny": round_cny(gross_profit),
        "gross_margin_pct": gross_margin_pct,
        "compute_cost_ratio_pct": compute_cost_ratio_pct,
    }
