from uuid import uuid4

from tests.conftest import TEST_PASSWORD
from tests.test_auth import headers, login, web_post

PREFIX = "/api/v1"
JOURNAL = PREFIX + "/warehouse/journal"


def test_mobile_operation_and_admin_changes_share_journal(auth_env):
    auth_env.create_user()
    auth_env.create_user(login="warehouse_admin", role="admin")
    client = auth_env.client
    worker = headers(login(client))
    assert client.get(JOURNAL, headers=worker).status_code == 403
    assert client.post(PREFIX + "/products/", headers=worker, json={
        "name": "Кабель", "barcode": "001",
    }).status_code == 200
    assert client.post(PREFIX + "/shelves/", headers=worker, json={"code": "A1"}).status_code == 200

    operation = {
        "operation_id": str(uuid4()), "kind": "putaway", "product_code": "001",
        "shelf_code": "shelf:1", "quantity": 3, "occurred_at": "2026-11-25T10:00:00+03:00",
    }
    for _ in range(2):
        response = client.post(PREFIX + "/warehouse/operations", headers=worker, json=operation)
        assert response.status_code == 200, response.text

    assert web_post(client, "/auth/web/login", {
        "login": "warehouse_admin", "password": TEST_PASSWORD,
    }).status_code == 200
    csrf = {"X-CSRF-Token": client.cookies.get("inventory_csrf")}
    change = {"barcode": "001", "shelf_code": "A1", "adding": 2, "reason": "Пересчёт"}
    assert client.post(PREFIX + "/stock/patch-form", data=change, headers=csrf).status_code == 200
    assert client.post(PREFIX + "/stock/patch-form", data={**change, "adding": -10}, headers=csrf).status_code == 409
    assert client.post(PREFIX + "/products/del_any", data={"barcode": "001"}, headers=csrf).status_code == 200
    assert client.get(PREFIX + "/stock/").json() == []

    result = client.get(JOURNAL, params={"product": "001", "shelf": "A1"})
    assert result.status_code == 200, result.text
    entries = result.json()["entries"]
    assert [entry["kind"] for entry in entries] == ["stock_removed", "stock_adjusted", "putaway"]
    removed, adjusted, mobile = entries
    assert (removed["login"], removed["before_quantity"], removed["after_quantity"]) == ("warehouse_admin", 5, 0)
    assert (adjusted["before_quantity"], adjusted["after_quantity"], adjusted["reason"]) == (3, 5, "Пересчёт")
    assert (mobile["login"], mobile["product_name"], mobile["quantity_change"]) == ("worker_01", "Кабель", 3)
    assert mobile["occurred_at"] == "2026-11-25T07:00:00Z"

    page = client.get(JOURNAL, params={"limit": 1, "login": "worker"}).json()
    assert page["has_more"]
    assert page["entries"][0]["kind"] == "putaway"
    assert client.get(JOURNAL, params={"start": "2026-01-02T00:00:00Z", "end": "2026-01-01T00:00:00Z"}).status_code == 422
