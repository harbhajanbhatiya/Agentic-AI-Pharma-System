const recoveryPanel = document.getElementById("recovery-panel");
const recoveryReport = document.getElementById("recovery-report");
const restockReport = document.getElementById("restock-diagnostics");
const restockNext = document.getElementById("restock-diagnostics-next");

async function recoveryRequest(path, method = "GET", body) {
    const response = await fetch(path, {
        method, cache: "no-store",
        ...(body && {headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Request failed.");
    return data;
}

function dashboardButton(label, action) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-outline btn-sm";
    button.textContent = label;
    button.addEventListener("click", async () => {
        button.disabled = true;
        const message = document.getElementById("recovery-message");
        try {
            await action();
            message.textContent = "";
        } catch (error) {
            message.textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });
    return button;
}

async function loadRecovery() {
    const {counts, jobs, worker} = await recoveryRequest("/admin/api/recovery");
    recoveryReport.replaceChildren();
    const summary = document.createElement("p");
    const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
    summary.textContent = [`Jobs: ${total}`, ...Object.entries(counts).map(([name, count]) => `${name}: ${count}`)].join(" · ");
    const heartbeat = document.createElement("p");
    const time = worker.last_heartbeat ? new Date(worker.last_heartbeat * 1000).toLocaleString() : "no heartbeat";
    heartbeat.textContent = `Recovery worker ${worker.running ? "running" : "stopped"} · ${time}`;
    recoveryReport.append(heartbeat, summary);
    for (const job of jobs) {
        const item = document.createElement("div");
        const heading = document.createElement("p");
        const attemptedAt = job.last_attempt ? new Date(job.last_attempt * 1000).toLocaleString() : "Never attempted";
        heading.textContent = [job.operation_key, job.status, job.result || job.category,
            `${job.attempts}/${job.max_attempts} attempts`, attemptedAt].join(" · ");
        const history = document.createElement("p");
        item.append(heading, dashboardButton("History", async () => {
            const data = await recoveryRequest(`/admin/api/recovery/${job.job_id}/history`);
            history.textContent = data.events.map(row => `${row.event} (${new Date(row.created_at * 1000).toLocaleString()})`).join(" · ");
        }));
        const actions = [];
        if (["PENDING", "RETRY_SCHEDULED", "MANUAL_REVIEW"].includes(job.status)) actions.push("cancel");
        if (job.status === "RETRY_SCHEDULED") actions.push("retry");
        if (job.status === "MANUAL_REVIEW" && !job.acknowledged_at) actions.push("acknowledge");
        for (const action of actions) {
            item.append(dashboardButton(action, async () => {
                await recoveryRequest(`/admin/api/recovery/${job.job_id}/${action}`, "POST");
                await loadRecovery();
            }));
        }
        item.append(history);
        recoveryReport.append(item);
    }
}

async function loadRestocking(after = 0) {
    const {automatic_enabled, items, next_after} = await recoveryRequest(`/admin/api/restocking-diagnostics?after=${after}`);
    restockReport.replaceChildren();
    const status = document.createElement("p");
    status.textContent = automatic_enabled ? "Simulated automation enabled" : "Simulated automation disabled";
    restockReport.append(status, dashboardButton(automatic_enabled ? "Pause automation" : "Enable automation", async () => {
        await recoveryRequest("/admin/api/restocking-control", "PUT", {enabled: !automatic_enabled});
        await loadRestocking();
    }));
    const list = document.createElement("ul");
    for (const row of items) {
        const item = document.createElement("li");
        item.textContent = `${row.product_name} · ${row.reason.replaceAll("_", " ")}`;
        list.append(item);
    }
    restockReport.append(list);
    restockNext.replaceChildren();
    if (next_after !== null) restockNext.append(dashboardButton("Next products", () => loadRestocking(next_after)));
}

recoveryPanel.querySelector("[data-recovery-load]").append(dashboardButton("Refresh recovery jobs", loadRecovery));
recoveryPanel.querySelector("[data-restock-load]").append(dashboardButton("Load restocking diagnostics", () => loadRestocking()));

async function loadBackups() {
    const {backups} = await recoveryRequest("/admin/api/backups");
    const history = document.getElementById("backup-history");
    history.replaceChildren();
    for (const row of backups) {
        const item = document.createElement("li");
        item.textContent = `${row.filename} · ${row.created_at} UTC · ${row.removed_at ? "Expired" : row.size_bytes + " bytes"}`;
        history.append(item);
    }
}

recoveryPanel.querySelector("[data-backup-actions]").append(
    dashboardButton("Show backup history", loadBackups),
    dashboardButton("Create verified backup", async () => {
        await recoveryRequest("/admin/api/backups", "POST");
        await loadBackups();
    }),
);

recoveryPanel.querySelector("[data-worker-actions]").append(dashboardButton("Refresh workers", async () => {
    const {workers} = await recoveryRequest("/admin/api/worker-health");
    const list = document.getElementById("worker-health");
    list.replaceChildren();
    for (const worker of workers) {
        const item = document.createElement("li");
        const heartbeat = worker.last_heartbeat ? new Date(worker.last_heartbeat * 1000).toLocaleString() : "no heartbeat";
        item.textContent = [worker.name, worker.running ? "Running" : "Stopped", heartbeat, worker.last_error].filter(Boolean).join(" · ");
        list.append(item);
    }
}));

async function showTraces(correlationId) {
    const query = correlationId ? "?correlation_id=" + encodeURIComponent(correlationId) : "";
    const {spans} = await recoveryRequest("/admin/api/agent-traces" + query);
    const list = document.getElementById("recent-traces");
    list.replaceChildren();
    for (const span of spans) {
        const item = document.createElement("li");
        item.textContent = `${span.agent_name} · ${span.action} · ${span.status} · ${span.duration_ms} ms · ${span.correlation_id}`;
        if (!correlationId) item.append(dashboardButton("Inspect trace", () => showTraces(span.correlation_id)));
        list.append(item);
    }
}

recoveryPanel.querySelector("[data-trace-actions]").append(dashboardButton("Show recent traces", () => showTraces()));

document.getElementById("operations-filters").addEventListener("submit", async (event) => {
    event.preventDefault();
    const report = document.getElementById("operations-analytics");
    const filters = new URLSearchParams();
    for (const [key, value] of new FormData(event.currentTarget)) {
        if (value) filters.set(key, value);
    }
    try {
        const data = await recoveryRequest("/admin/api/operations-analytics?" + filters);
        const groups = {
            "Current customers": data.current_customers,
            "Current approved pharmacists": data.current_approved_pharmacists,
            "Current expiring batches (30 days)": data.current_expiring_batches_30d,
            "Current catalogue and inventory by source": data.current_catalogue_inventory,
            "Orders by status": data.orders, "Prescriptions by status": data.prescriptions,
            "Razorpay Test Mode successful payments (INR)": (data.razorpay_test_success_paise / 100).toFixed(2),
            "Agent executions": data.agent_executions, "Recovery jobs": data.recovery,
            "Restocking proposals": data.restocking_proposals, "Current forecasts": data.current_forecasts,
            "Workers matching filter": data.workers.length,
        };
        report.replaceChildren();
        for (const [label, values] of Object.entries(groups)) {
            const name = document.createElement("dt");
            name.textContent = label;
            const value = document.createElement("dd");
            value.textContent = typeof values === "object"
                ? (Object.entries(values).map(([key, count]) => `${key}: ${count}`).join(" · ") || "No records")
                : values;
            report.append(name, value);
        }
    } catch (error) {
        report.textContent = error.message;
    }
});
