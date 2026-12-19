from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.budget import compute_order_financials, round_cny
from app.core.errors import ConflictError, NotFoundError
from app.deps import get_db
from app.models.domain import ClientOrder, Project, utc_now_iso
from app.schemas.domain import (
    ClientOrderCreate,
    ClientOrderRead,
    ClientOrderUpdate,
    OrderFinancialsRead,
    OrderStatus,
)

router = APIRouter(prefix="/api/v1/orders", tags=["commercial-orders"])


def _to_order_read(db: Session, order: ClientOrder, project: Project) -> ClientOrderRead:
    fin = compute_order_financials(db, order, project)
    return ClientOrderRead(
        id=order.id,
        project_id=order.project_id,
        client_name=order.client_name,
        quote_cny=order.quote_cny,
        deposit_cny=order.deposit_cny,
        status=order.status,  # type: ignore[arg-type]
        review_token=order.review_token,
        financials=OrderFinancialsRead(**fin),
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


@router.post("", response_model=ClientOrderRead, status_code=status.HTTP_201_CREATED, summary="创建商业订单（自动按报价 25% 同步算力预算红线）")
def create_order(
    payload: ClientOrderCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> ClientOrderRead:
    project = db.get(Project, payload.project_id)
    if not project:
        raise NotFoundError("制片项目", payload.project_id)

    quote = round_cny(payload.quote_cny)
    deposit = round_cny(payload.deposit_cny)
    now = utc_now_iso()

    order = ClientOrder(
        project_id=project.id,
        client_name=payload.client_name,
        quote_cny=quote,
        deposit_cny=deposit,
        status="deposit_paid" if deposit > 0 else "pending",
        review_token=secrets.token_urlsafe(18),
        created_at=now,
        updated_at=now,
    )
    db.add(order)

    if payload.sync_project_budget_cap and quote > 0:
        ratio = request.app.state.settings.default_order_budget_ratio
        project.budget_cap_cny = round_cny(quote * ratio)
        project.updated_at = now
        db.add(project)

    db.commit()
    db.refresh(order)
    db.refresh(project)
    return _to_order_read(db, order, project)


@router.get("", response_model=list[ClientOrderRead], summary="列出商业订单及实时毛利分析")
def list_orders(
    order_status: OrderStatus | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ClientOrderRead]:
    stmt = select(ClientOrder).order_by(ClientOrder.updated_at.desc())
    if order_status:
        stmt = stmt.where(ClientOrder.status == order_status)
    orders = db.execute(stmt.limit(limit).offset(offset)).scalars().all()
    results: list[ClientOrderRead] = []
    for order in orders:
        project = db.get(Project, order.project_id)
        if project:
            results.append(_to_order_read(db, order, project))
    return results


@router.get("/{order_id}", response_model=ClientOrderRead, summary="获取单个商业订单详情与实时毛利")
def get_order(order_id: str, db: Session = Depends(get_db)) -> ClientOrderRead:
    order = db.get(ClientOrder, order_id)
    if not order:
        raise NotFoundError("商业订单", order_id)
    project = db.get(Project, order.project_id)
    if not project:
        raise NotFoundError("关联制片项目", order.project_id)
    return _to_order_read(db, order, project)


@router.patch("/{order_id}", response_model=ClientOrderRead, summary="更新商业订单报价、定金或状态")
def update_order(
    order_id: str,
    payload: ClientOrderUpdate,
    db: Session = Depends(get_db),
) -> ClientOrderRead:
    order = db.get(ClientOrder, order_id)
    if not order:
        raise NotFoundError("商业订单", order_id)
    project = db.get(Project, order.project_id)
    if not project:
        raise NotFoundError("关联制片项目", order.project_id)

    next_quote = round_cny(payload.quote_cny) if payload.quote_cny is not None else order.quote_cny
    next_deposit = round_cny(payload.deposit_cny) if payload.deposit_cny is not None else order.deposit_cny
    if next_deposit > next_quote:
        raise ConflictError("定金金额不能大于合同总报价", detail={"quote_cny": next_quote, "deposit_cny": next_deposit})

    if payload.client_name is not None:
        order.client_name = payload.client_name
    if payload.quote_cny is not None:
        order.quote_cny = next_quote
    if payload.deposit_cny is not None:
        order.deposit_cny = next_deposit
    if payload.status is not None:
        order.status = payload.status

    order.updated_at = utc_now_iso()
    db.add(order)
    db.commit()
    db.refresh(order)
    return _to_order_read(db, order, project)
