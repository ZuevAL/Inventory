"use strict";

(() => {
    const number = new Intl.NumberFormat("ru-RU");
    const percent = new Intl.NumberFormat("ru-RU", { style: "percent", maximumFractionDigits: 1 });
    const compare = new Intl.Collator("ru", { numeric: true, sensitivity: "base" }).compare;
    const pageSize = 8;

    async function readAll(path) {
        const batchSize = 500;
        const items = [];
        for (let offset = 0; ; offset += batchSize) {
            const batch = await InventoryApi.api(`${path}?offset=${offset}&limit=${batchSize}`);
            items.push(...batch);
            if (batch.length < batchSize) return items;
        }
    }

    function buildInventory(catalog, addresses, balances) {
        const products = catalog.map(product => ({ ...product, quantity: 0, locations: [] }));
        const shelves = addresses.map(shelf => ({ ...shelf, quantity: 0, productCount: 0 }));
        const productsById = new Map(products.map(product => [product.id, product]));
        const shelvesById = new Map(shelves.map(shelf => [shelf.id, shelf]));

        for (const balance of balances) {
            const product = productsById.get(balance.product_id);
            const shelf = shelvesById.get(balance.shelf_id);
            if (!product || !shelf || balance.quantity <= 0) continue;
            product.quantity += balance.quantity;
            product.locations.push({ shelf, quantity: balance.quantity });
            shelf.quantity += balance.quantity;
            shelf.productCount += 1;
        }

        for (const product of products) {
            product.locations.sort((first, second) => compare(first.shelf.code, second.shelf.code));
        }
        shelves.sort((first, second) => compare(first.code, second.code));
        return { products, shelves, shelvesById };
    }

    function node(tag, value, className) {
        const element = document.createElement(tag);
        if (value !== undefined) element.textContent = value;
        if (className) element.className = className;
        return element;
    }

    function button(label, className, action) {
        const element = node("button", label, className);
        element.type = "button";
        element.addEventListener("click", action);
        return element;
    }

    function init() {
        const byId = id => document.getElementById(id);
        const data = byId("dashboard-data");
        const status = byId("dashboard-status");
        const refresh = byId("dashboard-refresh");
        const shelvesList = byId("dashboard-shelves");
        const shelfStatus = byId("dashboard-shelf-status");
        const inventoryHeading = byId("inventory-heading");
        const search = byId("dashboard-search");
        const availability = byId("dashboard-availability");
        const sort = byId("dashboard-sort");
        const clearShelf = byId("dashboard-clear-shelf");
        const empty = byId("dashboard-empty");
        const table = byId("dashboard-table");
        const productRows = byId("dashboard-products");
        const pagination = byId("dashboard-pagination");
        const range = byId("dashboard-range");
        const previous = byId("dashboard-prev");
        const next = byId("dashboard-next");
        let inventory;
        let selectedShelf = null;
        let page = 0;

        function focusInventory() {
            inventoryHeading.focus({ preventScroll: true });
            inventoryHeading.scrollIntoView({ block: "nearest" });
        }

        function openStock({ shelf = null, query = "", status = "all" } = {}) {
            selectedShelf = shelf;
            search.value = query;
            availability.value = status;
            page = 0;
            renderShelves();
            renderProducts();
            focusInventory();
        }

        function renderShelfChart(occupied, total) {
            byId("shelf-chart-empty").hidden = total > 0;
            byId("shelf-chart").hidden = total === 0;
            if (total === 0) return;

            const share = occupied / total;
            const label = percent.format(share);
            const chart = byId("shelf-donut");
            chart.style.setProperty("--occupied", `${share * 100}%`);
            chart.setAttribute("aria-label", `Полки с товаром: ${label}`);
            byId("shelf-percentage").textContent = label;
            byId("shelf-occupied-count").textContent = number.format(occupied);
            byId("shelf-free-count").textContent = number.format(total - occupied);
        }

        function renderStockChart(items) {
            const bars = byId("stock-bars");
            const max = items[0]?.quantity;
            byId("stock-chart-empty").hidden = items.length > 0;
            bars.hidden = items.length === 0;
            bars.replaceChildren(...items.map(product => {
                const item = node("li");
                const label = node("div", undefined, "stock-bar-label");
                label.append(
                    button(product.name, "dashboard-text-button stock-product-link",
                        () => openStock({ query: product.barcode || product.name })),
                    node("strong", number.format(product.quantity)),
                );

                const track = node("div", undefined, "stock-bar-track");
                track.setAttribute("aria-hidden", "true");
                const fill = node("div", undefined, "stock-bar-fill");
                fill.style.width = `${product.quantity / max * 100}%`;
                track.append(fill);
                item.append(label, track);
                return item;
            }));
        }

        function renderShelves() {
            const shelves = inventory.shelves.filter(shelf => {
                if (shelfStatus.value === "occupied") return shelf.quantity > 0;
                if (shelfStatus.value === "free") return shelf.quantity === 0;
                return true;
            });
            byId("dashboard-shelves-empty").hidden = shelves.length > 0;
            shelvesList.replaceChildren(...shelves.map(shelf => {
                const item = node("li");
                const tile = button(undefined, shelf.quantity ? "dashboard-shelf" : "dashboard-shelf dashboard-shelf-free",
                    () => openStock({ shelf: shelf.id }));
                tile.setAttribute("aria-pressed", String(selectedShelf === shelf.id));
                tile.append(
                    node("strong", shelf.code),
                    node("span", shelf.quantity ? `${number.format(shelf.productCount)} поз. · ${number.format(shelf.quantity)} шт.` : "Свободна"),
                );
                item.append(tile);
                return item;
            }));
        }

        function renderProductRow(product) {
            const row = node("tr");
            const name = node("th");
            name.scope = "row";
            name.append(node("span", product.name), node("small", product.barcode || "Штрихкод не задан"));
            const balance = node("td");
            const balanceLabel = node("span", number.format(product.quantity), "inventory-quantity");
            if (product.quantity === 0) balanceLabel.className += " inventory-quantity-empty";
            balance.append(balanceLabel);
            const locationCell = node("td");
            const locations = node("div", undefined, "inventory-locations");
            for (const { shelf, quantity } of product.locations) {
                locations.append(button(`${shelf.code} · ${number.format(quantity)} шт.`, "inventory-location",
                    () => openStock({ shelf: shelf.id })));
            }
            if (product.locations.length) locationCell.append(locations);
            else locationCell.textContent = "—";
            row.append(name, balance, locationCell);
            return row;
        }

        function renderProducts() {
            const shelf = inventory.shelvesById.get(selectedShelf);
            availability.disabled = Boolean(shelf);
            clearShelf.hidden = !shelf;
            if (shelf) clearShelf.textContent = `Полка ${shelf.code} · Сбросить`;

            const query = search.value.trim().toLocaleLowerCase("ru");
            const matches = [];
            for (const product of inventory.products) {
                if (query && !product.name.toLocaleLowerCase("ru").includes(query) &&
                    !product.barcode.toLocaleLowerCase("ru").includes(query)) continue;
                if (shelf) {
                    const location = product.locations.find(item => item.shelf.id === shelf.id);
                    if (location) matches.push({ ...product, quantity: location.quantity, locations: [location] });
                } else {
                    if (availability.value === "available" && product.quantity === 0) continue;
                    if (availability.value === "unavailable" && product.quantity > 0) continue;
                    matches.push(product);
                }
            }

            matches.sort((first, second) => {
                if (sort.value === "ascending" && first.quantity !== second.quantity) return first.quantity - second.quantity;
                if (sort.value === "descending" && first.quantity !== second.quantity) return second.quantity - first.quantity;
                return compare(first.name, second.name) || first.id - second.id;
            });
            const pages = Math.ceil(matches.length / pageSize);
            page = Math.min(page, Math.max(0, pages - 1));
            const offset = page * pageSize;
            const results = matches.slice(offset, offset + pageSize);
            productRows.replaceChildren(...results.map(renderProductRow));
            table.hidden = matches.length === 0;
            empty.hidden = matches.length > 0;
            empty.textContent = shelf && !query
                ? `На полке ${shelf.code} сейчас нет товаров.`
                : "Товары по выбранным фильтрам не найдены.";
            pagination.hidden = matches.length === 0;
            range.textContent = `${number.format(offset + 1)}–${number.format(offset + results.length)} из ${number.format(matches.length)}`;
            previous.disabled = page === 0;
            next.disabled = page + 1 >= pages;
        }

        function renderOverview() {
            const { products, shelves } = inventory;
            const stocked = products.filter(product => product.quantity > 0);
            const occupied = shelves.filter(shelf => shelf.quantity > 0).length;
            const units = stocked.reduce((total, product) => total + product.quantity, 0);
            byId("units-in-stock").textContent = number.format(units);
            byId("product-count").textContent = number.format(products.length);
            byId("occupied-shelves").textContent = number.format(occupied);
            byId("total-shelves").textContent = ` из ${number.format(shelves.length)}`;
            byId("unavailable-count").textContent = number.format(products.length - stocked.length);
            renderShelfChart(occupied, shelves.length);
            stocked.sort((first, second) => second.quantity - first.quantity || compare(first.name, second.name) || first.id - second.id);
            renderStockChart(stocked.slice(0, 5));
            renderShelves();
            renderProducts();
            data.hidden = false;
        }

        async function load() {
            if (refresh.disabled) return;
            refresh.disabled = true;
            data.setAttribute("aria-busy", "true");
            status.classList.remove("error");
            status.textContent = "Загружаем данные склада…";
            status.hidden = false;
            try {
                const [catalog, shelves, balances] = await Promise.all([
                    readAll("/products/"), readAll("/shelves/"), readAll("/stock/"),
                ]);
                inventory = buildInventory(catalog, shelves, balances);
                if (!inventory.shelvesById.has(selectedShelf)) selectedShelf = null;
                renderOverview();
                status.hidden = true;
            } catch (error) {
                if (error.status === 401 || error.code === "recovery_setup_required") InventoryApi.fail(error);
                status.classList.add("error");
                status.textContent = data.hidden
                    ? "Не удалось загрузить данные склада. Повторите попытку."
                    : "Не удалось обновить данные. Показаны ранее загруженные остатки.";
            } finally {
                data.setAttribute("aria-busy", "false");
                refresh.disabled = false;
            }
        }

        function applyFilters() {
            page = 0;
            renderProducts();
        }

        refresh.addEventListener("click", load);
        shelfStatus.addEventListener("change", renderShelves);
        search.addEventListener("input", applyFilters);
        availability.addEventListener("change", applyFilters);
        sort.addEventListener("change", applyFilters);
        clearShelf.addEventListener("click", () => openStock());
        byId("dashboard-show-unavailable").addEventListener("click", () => openStock({ status: "unavailable" }));
        previous.addEventListener("click", () => { page -= 1; renderProducts(); });
        next.addEventListener("click", () => { page += 1; renderProducts(); });
        window.addEventListener("pageshow", event => { if (event.persisted) load(); });
        refresh.hidden = false;
        load();
    }

    if (InventoryApi.ready) init();
    else document.addEventListener("inventory:ready", init, { once: true });
})();
