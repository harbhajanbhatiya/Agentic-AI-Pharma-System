(() => {
    const list = document.getElementById("notifications-list");
    const status = document.getElementById("notifications-status");
    const more = document.getElementById("notifications-more");
    let nextBefore = null;
    let busy = false;

    async function request(path, method = "GET") {
        const response = await fetch("/user/api/notifications" + path, {method, cache: "no-store"});
        if (!response.ok) throw new Error("Notifications unavailable. Try again after signing in.");
        return response.json();
    }

    async function load(before = null) {
        const data = await request(before === null ? "" : `?before=${before}`);
        if (before === null) list.replaceChildren();
        status.textContent = data.items.length || list.children.length ? `${data.unread} unread` : "No notifications yet.";
        for (const row of data.items) {
            const item = document.createElement("li");
            const title = document.createElement("span");
            const label = row.event_type.toLowerCase().replaceAll("_", " ");
            title.textContent = label[0].toUpperCase() + label.slice(1) + " · " + row.created_at + " UTC";
            item.append(title);
            if (!row.read_at) {
                const button = document.createElement("button");
                button.type = "button";
                button.className = "btn btn-ghost btn-sm";
                button.textContent = "Mark read";
                button.addEventListener("click", () => operate(async () => {
                    await request(`/read?notification_id=${row.notification_id}`, "POST");
                    await load();
                }));
                item.append(button);
            }
            list.append(item);
        }
        nextBefore = data.next_before;
        more.hidden = nextBefore === null;
    }

    async function operate(action) {
        if (busy) return;
        busy = true;
        try {
            await action();
        } catch (error) {
            status.textContent = error.message;
        } finally {
            busy = false;
        }
    }

    more.addEventListener("click", () => operate(() => load(nextBefore)));
    document.getElementById("notifications-read").addEventListener("click", () => operate(async () => {
        await request("/read", "POST");
        await load();
    }));
    operate(() => load());
})();

(async function showStockAlerts() {
    const list = document.getElementById("stock-alerts-list");
    try {
        const response = await fetch("/user/api/stock-alerts", {cache: "no-store"});
        if (!response.ok) throw new Error("Could not load stock alerts.");
        const {alerts} = await response.json();
        list.replaceChildren();
        for (const alert of alerts) {
            const item = document.createElement("li");
            item.textContent = alert.product_name + (alert.available_at ? " is back in stock." : " · Waiting for stock");
            if (!alert.read_at) {
                const action = alert.available_at ? "read" : "cancel";
                const button = document.createElement("button");
                button.type = "button";
                button.className = "btn btn-ghost btn-sm";
                button.textContent = action === "read" ? "Mark read" : "Cancel alert";
                button.addEventListener("click", async () => {
                    button.disabled = true;
                    try {
                        const result = await fetch(`/user/api/stock-alerts/${alert.alert_id}/${action}`, {method: "PATCH"});
                        if (!result.ok) throw new Error("Could not update alert.");
                        await showStockAlerts();
                    } catch (error) {
                        button.disabled = false;
                        document.getElementById("notifications-status").textContent = error.message;
                    }
                });
                item.append(button);
            }
            list.append(item);
        }
        if (!alerts.length) list.textContent = "No stock alerts.";
    } catch (error) {
        list.textContent = error.message;
    }
})();
