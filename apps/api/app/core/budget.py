from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import BudgetExceededError, ConflictError
from app.models.domain import ClientOrder, CostLedger, PlanVersion, Project, Shot, ShotTake, utc_now_iso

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


# ============================================================================
# Phase 3 · Step 3.3：预算熔断器审计凭证与负责人签字提额闭环
# ============================================================================
@dataclass(frozen=True)
class BudgetOverrideRecord:
    override_id: str
    project_id: str
    previous_cap_cny: float
    new_cap_cny: float
    delta_cny: float
    spent_at_override_cny: float
    reason: str
    signed_by: str
    signed_at: str
    signature_sha256: str


_OVERRIDE_FILE_LOCK = threading.RLock()


def _overrides_file_path(settings: Settings | None = None) -> Path:
    cfg = settings or get_settings()
    cfg.ensure_storage_layout()
    return cfg.resolved_storage_dir / "budget_overrides.json"


def list_budget_overrides(project_id: str, *, settings: Settings | None = None) -> list[dict[str, Any]]:
    path = _overrides_file_path(settings)
    with _OVERRIDE_FILE_LOCK:
        if not path.is_file():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return []
        items = raw.get("overrides", []) if isinstance(raw, dict) else []
        matched = [x for x in items if isinstance(x, dict) and x.get("project_id") == project_id]
        matched.sort(key=lambda x: str(x.get("signed_at") or ""), reverse=True)
        return matched


def record_signed_budget_override(
    db: Session,
    *,
    project: Project,
    new_budget_cap_cny: float,
    reason: str,
    signed_by: str,
    reservation_registry: BudgetReservationRegistry | None = None,
    settings: Settings | None = None,
) -> tuple[BudgetOverrideRecord, BudgetSnapshot]:
    """
    Phase 3 Step 3.3 负责人签字提额闭环：
    1. 强制校验非空提额理由与负责人签名；
    2. 写入不可篡改 SHA-256 签名凭证至 storage/budget_overrides.json；
    3. 原子更新 projects.budget_cap_cny 并立刻返回最新预算快照（解除 100% 熔断状态）。
    """
    clean_reason = reason.strip()
    clean_signer = signed_by.strip()
    if len(clean_reason) < 4:
        raise ConflictError("提额理由不能少于 4 个字，请写明业务变更或增补镜头原因。")
    if len(clean_signer) < 2:
        raise ConflictError("必须填写项目负责人签名才可放行预算提额。")

    new_cap = round_cny(max(0.0, float(new_budget_cap_cny)))
    prev_cap = round_cny(project.budget_cap_cny)
    snap_before = get_budget_snapshot(db, project, reservation_registry=reservation_registry)

    now = utc_now_iso()
    override_id = f"bov_{uuid.uuid4().hex[:12]}"
    sig_payload = f"{override_id}|{project.id}|{prev_cap:.2f}->{new_cap:.2f}|{clean_signer}|{clean_reason}|{now}"
    sig_hash = hashlib.sha256(sig_payload.encode("utf-8")).hexdigest()

    rec = BudgetOverrideRecord(
        override_id=override_id,
        project_id=project.id,
        previous_cap_cny=prev_cap,
        new_cap_cny=new_cap,
        delta_cny=round_cny(new_cap - prev_cap),
        spent_at_override_cny=snap_before.spent_cny,
        reason=clean_reason,
        signed_by=clean_signer,
        signed_at=now,
        signature_sha256=sig_hash,
    )

    project.budget_cap_cny = new_cap
    project.updated_at = now
    db.add(project)
    db.commit()
    db.refresh(project)

    path = _overrides_file_path(settings)
    with _OVERRIDE_FILE_LOCK:
        existing: list[dict[str, Any]] = []
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("overrides"), list):
                    existing = list(raw["overrides"])
            except Exception:
                existing = []
        existing.append(asdict(rec))
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"version": 1, "overrides": existing}, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    snap_after = get_budget_snapshot(db, project, reservation_registry=reservation_registry)
    return rec, snap_after


def build_budget_circuit_breaker_report(
    db: Session,
    *,
    project: Project,
    reservation_registry: BudgetReservationRegistry | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """构建 Phase 3 Step 3.3 预算熔断器全景报告：状态等级、分模态实耗占比、订单毛利与签字提额历史。"""
    snap = get_budget_snapshot(db, project, reservation_registry=reservation_registry)

    rows = db.execute(
        select(CostLedger.adapter_type, CostLedger.amount_cny).where(CostLedger.project_id == project.id)
    ).all()
    by_type_dec: dict[str, Decimal] = {}
    for atype, amt in rows:
        key = str(atype or "manual")
        by_type_dec[key] = by_type_dec.get(key, Decimal("0.00")) + _to_dec(amt)

    total_spent_dec = _to_dec(snap.spent_cny)
    breakdown = []
    for atype, dec_amt in sorted(by_type_dec.items(), key=lambda kv: kv[1], reverse=True):
        pct = float((dec_amt / total_spent_dec * Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)) if total_spent_dec > 0 else 0.0
        breakdown.append(
            {
                "adapter_type": atype,
                "amount_cny": round_cny(dec_amt),
                "share_pct": pct,
            }
        )

    order = (
        db.execute(
            select(ClientOrder)
            .where(ClientOrder.project_id == project.id, ClientOrder.status != "cancelled")
            .order_by(ClientOrder.created_at.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    order_fin = compute_order_financials(db, order, project) if order else None
    default_25pct_cap = round_cny(order.quote_cny * get_settings().default_order_budget_ratio) if order else None

    if snap.circuit_broken_100pct:
        status_level = "circuit_broken"
        status_label = "100% 硬熔断拦截中（需负责人签字提额）"
    elif snap.warning_80pct:
        status_level = "warning_80"
        status_label = "80% 黄牌预警（请控废片率或预备提额）"
    else:
        status_level = "healthy"
        status_label = "算力水位健康（安全运行中）"

    overrides = list_budget_overrides(project.id, settings=settings)

    return {
        "snapshot": asdict(snap),
        "status_level": status_level,
        "status_label": status_label,
        "warning_threshold_pct": int(round(get_settings().budget_warning_ratio * 100)),
        "default_quote_ratio_pct": int(round(get_settings().default_order_budget_ratio * 100)),
        "default_25pct_cap_cny": default_25pct_cap,
        "breakdown_by_adapter": breakdown,
        "order_financials": order_fin,
        "overrides": overrides,
    }
