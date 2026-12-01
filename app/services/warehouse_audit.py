from sqlalchemy.ext.asyncio import AsyncSession

from app.models.product import Product
from app.models.shelf import Shelf
from app.models.warehouse_audit import WarehouseAuditEvent


def record_change(
    db: AsyncSession,
    kind: str,
    user_id: int,
    *,
    product: Product | None = None,
    shelf: Shelf | None = None,
    before: int | None = None,
    after: int | None = None,
    reason: str | None = None,
) -> None:
    db.add(WarehouseAuditEvent(
        kind=kind,
        user_id=user_id,
        product_name=product.name if product is not None else None,
        product_code=product.barcode if product is not None else None,
        shelf_code=shelf.code if shelf is not None else None,
        before_quantity=before,
        after_quantity=after,
        reason=reason,
    ))
