from app.models.product import Product
from app.models.shelf import Shelf
from app.models.shelf_stock import ShelfStock
from tests.conftest import TEST_PASSWORD
from tests.test_auth import web_post


def test_dashboard_requires_login_and_returns_empty_inventory(auth_env):
    client = auth_env.client
    path = "/api/v1/dashboard/"
    assert client.get(path).status_code == 401
    assert client.get("/static/dashboard.html").status_code == 200

    auth_env.create_user()
    assert web_post(client, "/auth/web/login", {
        "login": "worker_01", "password": TEST_PASSWORD,
    }).status_code == 200

    assert client.get(path).json() == {
        "product_count": 0,
        "units_in_stock": 0,
        "shelf_count": 0,
        "occupied_shelf_count": 0,
        "unavailable_count": 0,
        "unavailable_products": [],
        "top_stocked_products": [],
        "page_size": 8,
    }


def test_dashboard_counts_distinct_shelves_and_paginates_products_without_stock(auth_env):
    async def seed(db):
        products = [Product(name=f"Товар {i:02}", barcode=f"{i:04}") for i in range(16)]
        shelves = [Shelf(code=f"A-{i}") for i in range(4)]
        db.add_all(products + shelves)
        await db.flush()
        db.add_all([
            ShelfStock(product_id=products[0].id, shelf_id=shelves[0].id, quantity=3),
            ShelfStock(product_id=products[0].id, shelf_id=shelves[1].id, quantity=2),
            ShelfStock(product_id=products[1].id, shelf_id=shelves[1].id, quantity=4),
            ShelfStock(product_id=products[2].id, shelf_id=shelves[2].id, quantity=0),
            ShelfStock(product_id=products[3].id, shelf_id=shelves[2].id, quantity=-2),
            ShelfStock(product_id=products[12].id, shelf_id=shelves[1].id, quantity=1),
            ShelfStock(product_id=products[13].id, shelf_id=shelves[1].id, quantity=2),
            ShelfStock(product_id=products[14].id, shelf_id=shelves[1].id, quantity=4),
            ShelfStock(product_id=products[15].id, shelf_id=shelves[1].id, quantity=5),
        ])

    auth_env.database(seed)
    auth_env.create_user()
    client = auth_env.client
    assert web_post(client, "/auth/web/login", {
        "login": "worker_01", "password": TEST_PASSWORD,
    }).status_code == 200
    path = "/api/v1/dashboard/"

    first_page = client.get(path).json()
    assert first_page == {
        "product_count": 16,
        "units_in_stock": 21,
        "shelf_count": 4,
        "occupied_shelf_count": 2,
        "unavailable_count": 10,
        "unavailable_products": [
            {"name": f"Товар {i:02}", "barcode": f"{i:04}"} for i in range(2, 10)
        ],
        "top_stocked_products": [
            {"name": f"Товар {i:02}", "barcode": f"{i:04}", "quantity": quantity}
            for i, quantity in [(0, 5), (15, 5), (1, 4), (14, 4), (13, 2)]
        ],
        "page_size": 8,
    }
    second_page = client.get(path, params={"offset": 8}).json()
    assert second_page["unavailable_products"] == [
        {"name": "Товар 10", "barcode": "0010"},
        {"name": "Товар 11", "barcode": "0011"},
    ]
    assert client.get(path, params={"offset": 16}).json() == {
        **first_page, "unavailable_products": [],
    }
    assert client.get(path, params={"offset": -1}).status_code == 422
