from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, field_validator
from sqlalchemy import case, null, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import require_admin
from app.models.user import User
from app.models.warehouse import WarehouseOperation
from app.models.warehouse_audit import WarehouseAuditEvent

router = APIRouter(
    prefix="/warehouse/journal", tags=["Складской журнал"], dependencies=[Depends(require_admin)],
)
JournalKind = Literal[
    "putaway", "pick", "stock_created", "stock_adjusted", "stock_removed",
    "product_created", "product_deleted", "shelf_created",
]


class JournalEntry(BaseModel):
    kind: JournalKind
    login: str
    operator_name: str
    product_name: str | None
    product_code: str | None
    shelf_code: str | None
    quantity_change: int | None
    before_quantity: int | None
    after_quantity: int | None
    reason: str | None
    created_at: datetime
    occurred_at: datetime | None

    @field_validator("created_at", "occurred_at")
    @classmethod
    def use_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class JournalPage(BaseModel):
    entries: list[JournalEntry]
    has_more: bool


@router.get("", response_model=JournalPage)
async def read_journal(
    db: Annotated[AsyncSession, Depends(get_db)],
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    login: Annotated[str | None, Query(max_length=32)] = None,
    product: Annotated[str | None, Query(max_length=512)] = None,
    shelf: Annotated[str | None, Query(max_length=512)] = None,
    kind: JournalKind | None = None,
) -> JournalPage:
    if start is not None and end is not None and start >= end:
        raise HTTPException(422, "Конец периода должен быть позже начала")
    manual = WarehouseAuditEvent
    scan = WarehouseOperation
    entries = union_all(
        select(
            manual.id, manual.kind, manual.user_id, manual.product_name, manual.product_code,
            manual.shelf_code, null().label("quantity_change"), manual.before_quantity,
            manual.after_quantity, manual.reason, manual.created_at, null().label("occurred_at"),
        ),
        select(
            scan.operation_id, scan.kind, scan.user_id, scan.product_name, scan.product_code,
            scan.shelf_label, case((scan.kind == "pick", -scan.quantity), else_=scan.quantity),
            null(), null(), null(), scan.created_at, scan.occurred_at,
        ),
    ).subquery()
    query = select(entries, User.login, User.full_name.label("operator_name")).join(
        User, User.id == entries.c.user_id,
    )
    if start is not None:
        query = query.where(entries.c.created_at >= start.astimezone(UTC))
    if end is not None:
        query = query.where(entries.c.created_at < end.astimezone(UTC))
    if login:
        query = query.where(User.login.icontains(login, autoescape=True))
    if product:
        query = query.where(or_(
            entries.c.product_name.icontains(product, autoescape=True),
            entries.c.product_code.icontains(product, autoescape=True),
        ))
    if shelf:
        query = query.where(entries.c.shelf_code.icontains(shelf, autoescape=True))
    if kind:
        query = query.where(entries.c.kind == kind)
    query = query.order_by(entries.c.created_at.desc(), entries.c.id, entries.c.kind).offset(offset).limit(limit + 1)
    rows = (await db.execute(query)).mappings().all()
    return JournalPage(
        entries=[JournalEntry.model_validate(row) for row in rows[:limit]],
        has_more=len(rows) > limit,
    )
