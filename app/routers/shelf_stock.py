from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import get_current_auth, require_admin
from app.models.product import Product
from app.models.shelf import Shelf
from app.models.shelf_stock import ShelfStock
from app.schemas.shelf_stock import SchemaShelfStock
from app.services.auth import AuthContext
from app.services.warehouse import MAX_STOCK, warehouse_insert, warehouse_write
from app.services.warehouse_audit import record_change

router = APIRouter(prefix="/stock", tags=["Наличие товаров"], dependencies=[Depends(get_current_auth)])
WarehouseUser = Annotated[AuthContext, Depends(get_current_auth)]
WarehouseAdmin = Annotated[AuthContext, Depends(require_admin)]
QueryReason = Annotated[str | None, Query(max_length=500)]
FormReason = Annotated[str | None, Form(max_length=500)]


async def stock_location(db: AsyncSession, barcode: str, shelf_code: str) -> tuple[Product, Shelf]:
    product = await db.scalar(select(Product).where(
        Product.barcode == barcode,
    ).with_for_update(read=True, key_share=True))
    if product is None:
        raise HTTPException(404, "Товар с таким штрихкодом не найден")
    shelf = await db.scalar(select(Shelf).where(Shelf.code == shelf_code))
    if shelf is None:
        raise HTTPException(404, "Полка не найдена")
    return product, shelf


async def locked_stock(db: AsyncSession, product: Product, shelf: Shelf) -> ShelfStock:
    stock = await db.scalar(select(ShelfStock).where(
        ShelfStock.product_id == product.id, ShelfStock.shelf_id == shelf.id,
    ).with_for_update())
    if stock is None:
        raise HTTPException(404, "Товар на этой полке не найден")
    return stock


@router.post("/")
async def create_stock(stock: SchemaShelfStock, context: WarehouseUser, db: AsyncSession = Depends(get_db)):
    if not 0 <= stock.quantity <= MAX_STOCK:
        raise HTTPException(422, "Недопустимое количество товара")
    async with warehouse_write(db):
        product, shelf = await stock_location(db, stock.product_barcode, stock.shelf_code)
        statement = warehouse_insert(db, ShelfStock).values(
            product_id=product.id, shelf_id=shelf.id, quantity=stock.quantity,
        ).on_conflict_do_nothing(
            index_elements=[ShelfStock.product_id, ShelfStock.shelf_id],
        ).returning(ShelfStock)
        row = await db.scalar(statement)
        if row is None:
            raise HTTPException(409, "Товар уже добавлен на эту полку")
        record_change(db, "stock_created", context.user.id, product=product, shelf=shelf,
                      before=0, after=stock.quantity)
        return row


@router.post("/form")
async def create_stock_form(
    product_barcode: Annotated[str, Form()],
    shelf_code: Annotated[str, Form()],
    quantity: Annotated[int, Form()],
    context: WarehouseUser,
    db: AsyncSession = Depends(get_db),
):
    stock = SchemaShelfStock(product_barcode=product_barcode, shelf_code=shelf_code, quantity=quantity)
    return await create_stock(stock, context, db)


@router.get("/")
async def read_stock(
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 5,
    db: AsyncSession = Depends(get_db),
):
    query = (
        select(
            ShelfStock.id,
            ShelfStock.product_id,
            ShelfStock.shelf_id,
            Product.name.label("product_name"),
            Product.barcode.label("product_barcode"),
            Shelf.code.label("shelf_code"),
            ShelfStock.quantity,
        )
        .join(Product, Product.id == ShelfStock.product_id)
        .join(Shelf, Shelf.id == ShelfStock.shelf_id)
        .order_by(ShelfStock.id)
        .offset(offset)
        .limit(limit)
    )
    result = await db.execute(query)
    return [dict(row) for row in result.mappings().all()]


@router.delete("/")
async def delete_product_by_barcode(
    barcode: str, shelf_code: str, context: WarehouseAdmin,
    reason: QueryReason = None, db: AsyncSession = Depends(get_db),
):
    async with warehouse_write(db):
        product, shelf = await stock_location(db, barcode, shelf_code)
        stock = await locked_stock(db, product, shelf)
        record_change(db, "stock_removed", context.user.id, product=product, shelf=shelf,
                      before=stock.quantity, after=0, reason=reason)
        await db.delete(stock)


@router.post("/delete-form")
async def delete_from_shelf_form(
    barcode: Annotated[str, Form()], shelf_code: Annotated[str, Form()], context: WarehouseAdmin,
    reason: FormReason = None, db: AsyncSession = Depends(get_db),
):
    return await delete_product_by_barcode(barcode, shelf_code, context, reason, db)


@router.patch("/")
async def update_quantity_in_shelves(
    barcode: str, shelf_code: str, adding: int, context: WarehouseAdmin,
    reason: QueryReason = None, db: AsyncSession = Depends(get_db),
):
    async with warehouse_write(db):
        product, shelf = await stock_location(db, barcode, shelf_code)
        stock = await locked_stock(db, product, shelf)
        updated_quantity = stock.quantity + adding
        if not 0 <= updated_quantity <= MAX_STOCK:
            raise HTTPException(409, "Изменение выводит остаток на полке за допустимые пределы")
        if updated_quantity != stock.quantity:
            record_change(db, "stock_adjusted", context.user.id, product=product, shelf=shelf,
                          before=stock.quantity, after=updated_quantity, reason=reason)
            stock.quantity = updated_quantity


@router.post("/patch-form")
async def update_quantity_form(
    barcode: Annotated[str, Form()], shelf_code: Annotated[str, Form()], adding: Annotated[int, Form()],
    context: WarehouseAdmin, reason: FormReason = None, db: AsyncSession = Depends(get_db),
):
    return await update_quantity_in_shelves(barcode, shelf_code, adding, context, reason, db)
