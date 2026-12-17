const $ = id => document.getElementById(id);

const moneyFormatter = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR"
});

function money(value) {
    return value === null || value === undefined
        ? "Unavailable"
        : moneyFormatter.format(value);
}

function setText(id, value) {
    $(id).textContent = value ?? "—";
}

function notify(message, error = false) {
    const element = $("notification");

    element.textContent = message;
    element.classList.toggle("error", error);
    element.hidden = false;
}

async function apiRequest(url, options = {}) {

    const response = await fetch(url, {
        credentials: "same-origin",
        cache: "no-store",
        ...options
    });

    if (response.status === 401) {
        window.location.replace("/admin/login");
        throw new Error("Session expired.");
    }

    if (response.status === 403) {
        throw new Error("Administrator authorization required.");
    }

    const data = await response.json();

    if (!response.ok) {
        throw new Error(
            typeof data.detail === "string"
                ? data.detail
                : "Request failed."
        );
    }

    return data;
}

function addCell(row, value) {

    const cell = document.createElement("td");

    cell.textContent = value ?? "—";

    row.appendChild(cell);

    return cell;
}

function addStatus(row, status) {

    const cell = document.createElement("td");
    const badge = document.createElement("span");

    badge.className = "status-pill";
    badge.classList.add(status);
    badge.textContent = status.replaceAll("_", " ");

    cell.appendChild(badge);
    row.appendChild(cell);
}

function emptyTable(tbody, columns, message) {

    const row = document.createElement("tr");
    const cell = document.createElement("td");

    cell.colSpan = columns;
    cell.textContent = message;

    row.appendChild(cell);
    tbody.appendChild(row);
}

function renderOrders(orders) {

    const tbody = $("orders-table");

    tbody.replaceChildren();

    if (!orders.length) {
        emptyTable(tbody, 5, "No orders found.");
        return;
    }

    orders.forEach(order => {

        const row = document.createElement("tr");

        addCell(row, `#${order.order_id}`);
        addCell(row, order.customer_name);
        addCell(row, money(order.total_amount));
        addStatus(row, order.order_status);
        addCell(row, order.created_at);

        tbody.appendChild(row);
    });
}

function renderStock(items) {

    const tbody = $("stock-table");

    tbody.replaceChildren();

    if (!items.length) {
        emptyTable(tbody, 5, "No stock alerts.");
        return;
    }

    items.forEach(item => {

        const row = document.createElement("tr");

        addCell(row, item.product_id);
        addCell(row, item.product_name);
        addCell(row, item.stock_quantity);
        addCell(row, item.inventory_source);

        addStatus(
            row,
            item.stock_quantity === 0
                ? "OUT_OF_STOCK"
                : "LOW_STOCK"
        );

        tbody.appendChild(row);
    });
}

function renderDistribution(id, items, labelKey) {

    const container = $(id);

    container.replaceChildren();

    const total = items.reduce(
        (sum, item) => sum + item.total,
        0
    );

    if (!total) {
        container.textContent = "No data available.";
        return;
    }

    items.forEach(item => {

        const wrapper = document.createElement("div");
        wrapper.className = "distribution-item";

        const label = document.createElement("div");
        label.className = "distribution-label";

        const name = document.createElement("span");
        name.textContent = item[labelKey].replaceAll("_", " ");

        const count = document.createElement("strong");
        count.textContent = item.total;

        label.append(name, count);

        const track = document.createElement("div");
        track.className = "progress-track";

        const fill = document.createElement("div");
        fill.className = "progress-fill";
        fill.style.width = `${item.total / total * 100}%`;

        track.appendChild(fill);
        wrapper.append(label, track);

        container.appendChild(wrapper);
    });
}

async function loadDashboard() {

    const button = $("refresh-button");

    button.disabled = true;

    try {

        const data = await apiRequest("/admin/api/dashboard");

        const stats = data.statistics;
        const finance = data.financials;

        setText("total-customers", stats.total_customers);
        setText("total-medicines", stats.total_medicines);
        setText("total-orders", stats.total_orders);
        setText("pending-orders", stats.pending_orders);

        setText(
            "pending-prescriptions",
            stats.pending_prescriptions
        );

        setText(
            "prescription-count",
            stats.pending_prescriptions
        );

        setText("low-stock", stats.low_stock);
        setText("out-of-stock", stats.out_of_stock);

        setText("overview-gross", money(finance.gross_payments));
        setText("overview-refunds", money(finance.processed_refunds));
        setText("overview-net", money(finance.net_collections));

        setText("gross-payments", money(finance.gross_payments));
        setText("processed-refunds", money(finance.processed_refunds));
        setText("pending-refunds", money(finance.pending_refunds));
        setText("net-collections", money(finance.net_collections));

        setText("cost-of-goods", money(finance.cost_of_goods_sold));
        setText("operating-expenses", money(finance.operating_expenses));
        setText("net-profit", money(finance.profit));

        renderStock(data.stock_alerts);

        renderDistribution(
            "order-distribution",
            data.order_statuses,
            "status"
        );

        renderDistribution(
            "inventory-distribution",
            data.inventory_sources,
            "source"
        );

        $("notification").hidden = true;

    } catch (error) {

        notify(
            error.message + " Displayed data may be outdated.",
            true
        );

    } finally {

        button.disabled = false;
    }
}

document.querySelectorAll(".nav-item").forEach(button => {

    button.addEventListener("click", () => {

        document.querySelectorAll(".nav-item").forEach(item => {
            item.classList.remove("active");
        });

        document.querySelectorAll(".dashboard-section").forEach(section => {
            section.hidden = true;
        });

        button.classList.add("active");

        $(button.dataset.section).hidden = false;

        $("page-title").textContent =
            button.dataset.section === "overview"
                ? "Admin Dashboard"
                : button.textContent.trim();
    });
});

$("refresh-button").addEventListener("click", loadDashboard);

$("logout-button").addEventListener("click", async () => {

    if (!window.confirm("Log out of the admin portal?")) return;

    $("logout-button").disabled = true;

    try {

        await apiRequest("/auth/logout", {
            method: "POST"
        });

        window.location.replace("/admin/login");

    } catch (error) {

        notify(error.message, true);
        $("logout-button").disabled = false;
    }
});

window.addEventListener("pageshow", event => {

    if (event.persisted) {
        window.location.reload();
    }
});

loadDashboard();