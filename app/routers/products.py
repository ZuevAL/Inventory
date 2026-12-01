from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import get_current_auth, require_admin
from app.models.product import Product
from app.models.shelf import Shelf
from app.models.shelf_stock import ShelfStock
from app.models.warehouse import WarehouseOrderLine
from app.schemas.products import SchemaProduct
from app.services.auth import AuthContext
from app.services.warehouse import warehouse_write
from app.services.warehouse_audit import record_change

router = APIRouter(prefix="/products", tags=["Продукты"], dependencies=[Depends(get_current_auth)])
WarehouseUser = Annotated[AuthContext, Depends(get_current_auth)]
WarehouseAdmin = Annotated[AuthContext, Depends(require_admin)]


@router.post("/")
async def create_product(product: SchemaProduct, context: WarehouseUser, db: AsyncSession = Depends(get_db)):
    item = Product(name=product.name, barcode=product.barcode)
    db.add(item)
    record_change(db, "product_created", context.user.id, product=item)
    await db.commit()
    return product


@router.post("/form")
async def create_product_form(
    name: Annotated[str, Form()],
    barcode: Annotated[str, Form()],
    context: WarehouseUser,
    db: AsyncSession = Depends(get_db),
):
    return await create_product(SchemaProduct(name=name, barcode=barcode), context, db)


@router.get("/")
async def read_products(
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 5,
    db: AsyncSession = Depends(get_db),
):
    query = select(Product).order_by(Product.id).offset(offset).limit(limit)
    return (await db.scalars(query)).all()


@router.delete("/")
async def delete_product(
    barcode: str,
    context: WarehouseAdmin,
    reason: Annotated[str | None, Query(max_length=500)] = None,
    db: AsyncSession = Depends(get_db),
):
    async with warehouse_write(db):
        product = await db.scalar(select(Product).where(Product.barcode == barcode).with_for_update())
        if product is None:
            raise HTTPException(404, "Товар не найден")
        if await db.scalar(select(WarehouseOrderLine.id).where(
            WarehouseOrderLine.product_id == product.id,
        ).limit(1)) is not None:
            raise HTTPException(409, "Товар используется в заказах")
        stocks = (await db.execute(
            select(ShelfStock.quantity, Shelf)
            .join(Shelf, Shelf.id == ShelfStock.shelf_id)
            .where(ShelfStock.product_id == product.id)
        )).all()
        for quantity, shelf in stocks:
            record_change(db, "stock_removed", context.user.id, product=product, shelf=shelf,
                          before=quantity, after=0, reason=reason)
        record_change(db, "product_deleted", context.user.id, product=product, reason=reason)
        await db.execute(delete(ShelfStock).where(ShelfStock.product_id == product.id))
        await db.delete(product)


@router.post("/del_any")
async def delete_product_form(
    barcode: Annotated[str, Form()],
    context: WarehouseAdmin,
    reason: Annotated[str | None, Form(max_length=500)] = None,
    db: AsyncSession = Depends(get_db),
):
    return await delete_product(barcode, context, reason, db)
