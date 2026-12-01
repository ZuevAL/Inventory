from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import BigInteger, cast, func, null, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import get_current_auth
from app.models.product import Product
from app.models.shelf import Shelf
from app.models.shelf_stock import ShelfStock

router = APIRouter(
    prefix="/dashboard",
    tags=["Обзор склада"],
    dependencies=[Depends(get_current_auth)],
)

PAGE_SIZE = 8


class DashboardProduct(BaseModel):
    name: str
    barcode: str


class StockedProduct(DashboardProduct):
    quantity: int


class DashboardOverview(BaseModel):
    product_count: int
    units_in_stock: int
    shelf_count: int
    occupied_shelf_count: int
    unavailable_count: int
    unavailable_products: list[DashboardProduct]
    top_stocked_products: list[StockedProduct]
    page_size: int


@router.get("/", response_model=DashboardOverview)
async def read_dashboard(
    offset: int = Query(0, ge=0, le=2**31 - 1),
    db: AsyncSession = Depends(get_db),
) -> DashboardOverview:
    available_stock = (
        select(ShelfStock.product_id, ShelfStock.shelf_id, ShelfStock.quantity)
        .where(ShelfStock.quantity > 0)
        .cte()
    )
    stock_totals = select(
        func.coalesce(func.sum(available_stock.c.quantity), 0).label("units_in_stock"),
        func.count(func.distinct(available_stock.c.shelf_id)).label("occupied_shelf_count"),
        func.count(func.distinct(available_stock.c.product_id)).label("available_product_count"),
    ).subquery()
    product_count = select(func.count()).select_from(Product).scalar_subquery()
    shelf_count = select(func.count()).select_from(Shelf).scalar_subquery()
    unavailable = (
        select(Product.id, Product.name, Product.barcode, cast(null(), BigInteger).label("quantity"))
        .where(Product.id.not_in(select(available_stock.c.product_id)))
        .order_by(Product.name, Product.id)
        .offset(offset)
        .limit(PAGE_SIZE)
        .subquery()
    )
    quantity = func.sum(available_stock.c.quantity).label("quantity")
    top_stocked = (
        select(Product.id, Product.name, Product.barcode, quantity)
        .join(available_stock, available_stock.c.product_id == Product.id)
        .group_by(Product.id, Product.name, Product.barcode)
        .order_by(quantity.desc(), Product.name, Product.id)
        .limit(5)
        .subquery()
    )
    products = select(*unavailable.c).union_all(select(*top_stocked.c)).subquery()
    # Read the metrics, table and charts from the same statement snapshot.
    query = (
        select(
            product_count.label("product_count"),
            shelf_count.label("shelf_count"),
            stock_totals.c.units_in_stock,
            stock_totals.c.occupied_shelf_count,
            (product_count - stock_totals.c.available_product_count).label("unavailable_count"),
            products.c.id,
            products.c.name,
            products.c.barcode,
            products.c.quantity,
        )
        .select_from(stock_totals)
        .outerjoin(products, true())
        .order_by(products.c.quantity.desc(), products.c.name, products.c.id)
    )
    rows = (await db.execute(query)).all()
    totals = rows[0]
    return DashboardOverview(
        product_count=totals.product_count,
        units_in_stock=totals.units_in_stock,
        shelf_count=totals.shelf_count,
        occupied_shelf_count=totals.occupied_shelf_count,
        unavailable_count=totals.unavailable_count,
        unavailable_products=[
            DashboardProduct(name=row.name, barcode=row.barcode)
            for row in rows if row.id is not None and row.quantity is None
        ],
        top_stocked_products=[
            StockedProduct(name=row.name, barcode=row.barcode, quantity=row.quantity)
            for row in rows if row.quantity is not None
        ],
        page_size=PAGE_SIZE,
    )
