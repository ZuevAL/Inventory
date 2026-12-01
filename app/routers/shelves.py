from typing import Annotated

from fastapi import APIRouter, Depends, Form, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import get_current_auth
from app.models.shelf import Shelf
from app.schemas.shelves import SchemaShelves
from app.services.auth import AuthContext
from app.services.warehouse_audit import record_change

router = APIRouter(prefix="/shelves", tags=["Полки"], dependencies=[Depends(get_current_auth)])
WarehouseUser = Annotated[AuthContext, Depends(get_current_auth)]


@router.post("/")
async def create_shelf(shelf: SchemaShelves, context: WarehouseUser, db: AsyncSession = Depends(get_db)):
    item = Shelf(code=shelf.code)
    db.add(item)
    record_change(db, "shelf_created", context.user.id, shelf=item)
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/form")
async def create_shelves(
    code: Annotated[str, Form()],
    context: WarehouseUser,
    db: AsyncSession = Depends(get_db),
):
    return await create_shelf(SchemaShelves(code=code), context, db)


@router.get("/")
async def read_shelves(
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 5,
    db: AsyncSession = Depends(get_db),
):
    query = select(Shelf).order_by(Shelf.id).offset(offset).limit(limit)
    return (await db.scalars(query)).all()
