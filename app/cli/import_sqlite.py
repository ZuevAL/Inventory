"""Copy an Inventory SQLite database into an empty PostgreSQL database."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, func, select, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.models.auth_session import AuthSession
from app.models.product import Product
from app.models.recovery import RecoveryEvent, RecoveryLimit
from app.models.shelf import Shelf
from app.models.shelf_stock import ShelfStock
from app.models.user import User
from app.models.warehouse import WarehouseOperation, WarehouseOrder, WarehouseOrderLine
from app.models.warehouse_audit import WarehouseAuditEvent

TABLES = tuple(model.__table__ for model in (
    User, Product, Shelf, ShelfStock, WarehouseOrder, WarehouseOrderLine,
    WarehouseOperation, WarehouseAuditEvent, RecoveryEvent, RecoveryLimit,
))
PENDING_RECOVERY = ("pending_recovery_hash", "pending_recovery_session_id", "pending_recovery_expires_at")


def snapshot_sqlite(source: Path, destination: Path) -> None:
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original:
        with closing(sqlite3.connect(destination)) as copy:
            original.backup(copy)
            if copy.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("Исходная SQLite не прошла проверку целостности")
            if copy.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError("В исходной SQLite нарушены внешние ключи")


def prepare_snapshot(source: Path, destination: Path) -> None:
    snapshot_sqlite(source, destination)
    config = Config("alembic.ini", cmd_opts=argparse.Namespace(x=[
        f"db_url={URL.create('sqlite+aiosqlite', database=str(destination))}",
    ]))
    command.upgrade(config, "head")


def restart_sequence(target: Connection, table_name: str, next_id: int) -> None:
    schema, name = target.execute(text("""
        SELECT ns.nspname, rel.relname
        FROM pg_class AS rel JOIN pg_namespace AS ns ON ns.oid = rel.relnamespace
        WHERE rel.oid = CAST(pg_get_serial_sequence(:table_name, 'id') AS regclass)
    """), {"table_name": table_name}).one()
    quote = target.dialect.identifier_preparer.quote_identifier
    target.exec_driver_sql(f"ALTER SEQUENCE {quote(schema)}.{quote(name)} RESTART WITH {next_id}")


def copy_inventory(source: Connection, target: Connection) -> dict[str, int]:
    tables = (*TABLES, AuthSession.__table__)
    quoted_tables = ", ".join(target.dialect.identifier_preparer.format_table(table) for table in tables)
    target.exec_driver_sql("LOCK TABLE " + quoted_tables + " IN SHARE ROW EXCLUSIVE MODE")
    for table in tables:
        if target.scalar(select(func.count()).select_from(table)):
            raise ValueError(f"Целевая база уже содержит данные в таблице {table.name}")
    target.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")

    counts = {}
    for table in TABLES:
        count = 0
        for batch in source.execute(select(table)).mappings().partitions(1000):
            rows = [dict(row) for row in batch]
            if table is User.__table__:
                for row in rows:
                    row.update(dict.fromkeys(PENDING_RECOVERY))
            target.execute(table.insert(), rows)
            count += len(rows)
        counts[table.name] = count
        if count and table.autoincrement_column is not None:
            max_id = target.scalar(select(func.max(table.autoincrement_column)))
            restart_sequence(target, table.name, max_id + 1)
    return counts


def import_inventory(source: Path) -> dict[str, int]:
    target_url = make_url(settings.database_url)
    if target_url.drivername != "postgresql+psycopg":
        raise ValueError("В DATABASE_URL требуется целевая база postgresql+psycopg")
    with TemporaryDirectory(prefix="inventory-import-") as directory:
        snapshot = Path(directory) / "inventory.sqlite3"
        prepare_snapshot(source, snapshot)
        origin = create_engine(URL.create("sqlite", database=str(snapshot)), hide_parameters=True)
        target = create_engine(target_url, hide_parameters=True)
        try:
            with origin.connect() as source_db, target.begin() as target_db:
                return copy_inventory(source_db, target_db)
        finally:
            origin.dispose()
            target.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Снимок исходной SQLite")
    args = parser.parse_args()
    try:
        counts = import_inventory(args.source)
    except (ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Перенос прерван. {error}\n")
    except SQLAlchemyError as error:
        parser.exit(1, f"Перенос прерван. Проверьте подключение и миграции PostgreSQL ({type(error).__name__}).\n")
    for table, count in counts.items():
        print(f"{table}: {count}")


if __name__ == "__main__":
    main()
