"use strict";

(() => {
    const labels = {
        putaway: "Раскладка",
        pick: "Сборка",
        stock_created: "Размещение из веб-панели",
        stock_adjusted: "Корректировка остатка",
        stock_removed: "Снятие с полки",
        product_created: "Добавление товара",
        product_deleted: "Удаление товара",
        shelf_created: "Добавление полки",
    };
    const limit = 25;
    const time = new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "medium" });
    const quantity = new Intl.NumberFormat("ru-RU", { signDisplay: "exceptZero" });
    const formatTime = timestamp => timestamp ? time.format(new Date(timestamp)) : "—";

    function cell(row, text, secondary) {
        const node = document.createElement("td");
        node.textContent = text ?? "—";
        if (secondary) {
            const detail = document.createElement("small");
            detail.className = "journal-secondary";
            detail.textContent = secondary;
            node.append(detail);
        }
        row.append(node);
    }

    function stockChange(entry) {
        if (entry.before_quantity !== null && entry.after_quantity !== null) {
            return `${entry.before_quantity} → ${entry.after_quantity}`;
        }
        return entry.quantity_change === null ? "—" : quantity.format(entry.quantity_change);
    }

    function init() {
        const journal = document.getElementById("journal");
        const form = document.getElementById("journal-filters");
        const submit = form.querySelector('button[type="submit"]');
        const status = document.getElementById("journal-status");
        const table = document.getElementById("journal-table");
        const rows = document.getElementById("journal-entries");
        const pagination = document.getElementById("journal-pagination");
        const range = document.getElementById("journal-range");
        const previous = document.getElementById("journal-prev");
        const next = document.getElementById("journal-next");
        let offset = 0;
        let hasMore = false;
        let applied = new URLSearchParams();

        async function load(requestedOffset, filters) {
            if (submit.disabled) return;
            submit.disabled = true;
            status.hidden = false;
            status.className = "list-status";
            status.textContent = "Загружаем журнал…";
            try {
                const params = new URLSearchParams(filters);
                params.set("offset", String(requestedOffset));
                params.set("limit", String(limit));
                const { entries, has_more } = await InventoryApi.api(`/warehouse/journal?${params}`);
                offset = requestedOffset;
                hasMore = has_more;
                applied = filters;
                rows.replaceChildren(...entries.map(entry => {
                    const row = document.createElement("tr");
                    cell(row, formatTime(entry.created_at));
                    cell(row, formatTime(entry.occurred_at));
                    cell(row, entry.operator_name, entry.login);
                    cell(row, labels[entry.kind]);
                    cell(row, entry.product_name, entry.product_code);
                    cell(row, entry.shelf_code);
                    cell(row, stockChange(entry));
                    cell(row, entry.reason);
                    return row;
                }));
                table.hidden = entries.length === 0;
                status.textContent = "По этим фильтрам операций нет.";
                status.hidden = entries.length > 0;
                pagination.hidden = offset === 0 && !hasMore;
                range.textContent = entries.length ? `${offset + 1}–${offset + entries.length}` : "";
            } catch (error) {
                if (error.status === 401 || error.code === "recovery_setup_required") InventoryApi.fail(error);
                status.className = "error list-status";
                status.textContent = error.status === 422 ? error.message : "Не удалось загрузить журнал. Повторите попытку.";
            } finally {
                previous.disabled = offset === 0;
                next.disabled = !hasMore;
                submit.disabled = false;
            }
        }

        form.addEventListener("submit", event => {
            event.preventDefault();
            const filters = new URLSearchParams();
            for (const [name, raw] of new FormData(form)) {
                const value = raw.trim();
                if (value) filters.set(name, ["start", "end"].includes(name) ? new Date(value).toISOString() : value);
            }
            load(0, filters);
        });
        previous.addEventListener("click", () => load(offset - limit, applied));
        next.addEventListener("click", () => load(offset + limit, applied));
        journal.hidden = false;
        load(0, applied);
    }

    if (InventoryApi.ready) init();
    else document.addEventListener("inventory:ready", init, { once: true });
})();
