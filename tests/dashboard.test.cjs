const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "../app/static/dashboard.js"), "utf8");

function element(tag) {
    return {
        tag, children: [], events: {}, hidden: false, value: "", disabled: false,
        style: { setProperty(key, value) { this[key] = value; } },
        classList: { add() {}, remove() {} },
        attributes: {},
        setAttribute(name, value) { this.attributes[name] = value; },
        addEventListener(name, callback) { this.events[name] = callback; },
        append(...children) { this.children.push(...children); },
        replaceChildren(...children) { this.children = children; },
        focus() {},
        scrollIntoView() {},
    };
}

function browser(overrides = {}) {
    const ids = new Map();
    const get = id => {
        if (!ids.has(id)) ids.set(id, element(id));
        return ids.get(id);
    };
    const catalog = [
        { id: 1, name: "Курьер-пакет", barcode: "002" },
        { id: 2, name: "Этикетки", barcode: "003" },
        { id: 3, name: "Адаптер", barcode: "004" },
    ];
    const shelves = overrides.shelves ?? [{ id: 1, code: "A-01" }, { id: 2, code: "A-02" }, { id: 3, code: "A-03" }];
    const stock = overrides.stock ?? [
        { product_id: 1, shelf_id: 1, quantity: 3 },
        { product_id: 1, shelf_id: 2, quantity: 8 },
        { product_id: 2, shelf_id: 1, quantity: 9 },
        { product_id: 3, shelf_id: 3, quantity: 0 },
    ];
    const calls = [];
    const api = async path => {
        calls.push(path);
        if (path.startsWith("/dashboard/")) {
            return { product_count: 3, units_in_stock: 20, shelf_count: 3,
                occupied_shelf_count: 2, unavailable_count: 1,
                unavailable_products: [{ name: "Адаптер", barcode: "004" }], page_size: 8 };
        }
        const { pathname, searchParams } = new URL(path, "http://inventory.test");
        const items = { "/products/": catalog, "/shelves/": shelves, "/stock/": stock }[pathname];
        assert.ok(items, path);
        const offset = Number(searchParams.get("offset"));
        return items.slice(offset, offset + Number(searchParams.get("limit")));
    };
    vm.runInNewContext(script, {
        document: { getElementById: get, createElement: element },
        window: element("window"), InventoryApi: { ready: true, api },
    });
    return { get, calls };
}

test("the dashboard shows aggregated top stock when the installed server predates the chart", async () => {
    const { get } = browser();
    await new Promise(setImmediate);

    assert.equal(get("stock-bars").hidden, false);
    const [leader] = get("stock-bars").children;
    assert.equal(leader.children[0].children[0].textContent, "Курьер-пакет");
    assert.equal(leader.children[0].children[1].textContent, "11");
});

test("the shelf and product filters show the right balances without fetching new data", async () => {
    const { get, calls } = browser();
    await new Promise(setImmediate);
    const rows = () => get("dashboard-products").children;
    const productNames = () => rows().map(row => row.children[0].children[0].textContent);
    const balances = () => rows().map(row => row.children[1].children[0].textContent);
    const shelves = () => get("dashboard-shelves").children.map(item => item.children[0]);

    shelves()[0].events.click();
    assert.deepEqual(productNames(), ["Курьер-пакет", "Этикетки"]);
    assert.deepEqual(balances(), ["3", "9"]);
    assert.equal(get("dashboard-availability").disabled, true);
    assert.match(get("dashboard-clear-shelf").textContent, /A-01/);

    const filter = get("dashboard-shelf-status");
    filter.value = "free";
    filter.events.change();
    assert.equal(shelves().length, 1);
    shelves()[0].events.click();
    assert.match(get("dashboard-empty").textContent, /A-03/);
    assert.equal(get("dashboard-table").hidden, true);

    get("dashboard-show-unavailable").events.click();
    assert.deepEqual(productNames(), ["Адаптер"]);
    assert.deepEqual(balances(), ["0"]);
    assert.equal(get("dashboard-availability").disabled, false);

    get("stock-bars").children[0].children[0].children[0].events.click();
    assert.equal(get("dashboard-search").value, "002");
    assert.deepEqual(productNames(), ["Курьер-пакет"]);
    assert.deepEqual(balances(), ["11"]);
    assert.equal(calls.length, 3);
});

test("the ranking includes stock rows beyond the first API page", async () => {
    const shelves = Array.from({ length: 501 }, (_, i) => ({ id: i + 1, code: `A-${i + 1}` }));
    const stock = shelves.slice(0, 500).map(shelf => ({ product_id: 1, shelf_id: shelf.id, quantity: 1 }));
    stock.push({ product_id: 2, shelf_id: 501, quantity: 501 });
    const { get, calls } = browser({ shelves, stock });
    await new Promise(setImmediate);

    assert.ok(calls.includes("/stock/?offset=500&limit=500"));
    const [leader] = get("stock-bars").children;
    assert.equal(leader.children[0].children[0].textContent, "Этикетки");
    assert.equal(leader.children[0].children[1].textContent, "501");
});
