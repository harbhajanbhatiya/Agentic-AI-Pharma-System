(() => {
    const form = document.getElementById("batch-register-form");
    const fields = document.getElementById("batch-fields");
    const product = document.getElementById("batch-product");
    const range = document.getElementById("batch-window");
    const list = document.getElementById("batch-register-list");

    function addRow() {
        if (fields.children.length >= 100) return;
        const template = document.getElementById("batch-row-template");
        const row = template.content.firstElementChild.cloneNode(true);
        row.querySelector("[data-remove-batch]").addEventListener("click", () => row.remove());
        fields.append(row);
    }

    async function loadBatches() {
        if (!product.reportValidity()) return;
        const {batches} = await recoveryRequest(`/admin/api/inventory/${product.value}/batches?alert_days=${range.value}`);
        list.replaceChildren();
        for (const row of batches) {
            const item = document.createElement("li");
            const detail = document.createElement("p");
            detail.textContent = [row.batch_number, row.expiry_date, row.source, row.expiry_alert, `${row.quantity} units on hand`].join(" · ");
            const history = document.createElement("p");
            item.append(detail, dashboardButton("Movements", async () => {
                const data = await recoveryRequest(`/admin/api/batches/${row.batch_id}/movements`);
                history.textContent = data.movements.map(move => `${move.kind} ${move.quantity} · ${move.created_at} UTC`).join(" | ");
            }));
            if (row.status === "ACTIVE") {
                item.append(dashboardButton("Quarantine", async () => {
                    if (!window.confirm("Quarantine this batch and remove it from saleable stock?")) return;
                    await recoveryRequest(`/admin/api/batches/${row.batch_id}/quarantine`, "POST");
                    await loadBatches();
                }));
            }
            item.append(history);
            list.append(item);
        }
    }

    document.getElementById("batch-add").addEventListener("click", addRow);
    const loadButton = document.getElementById("batch-load");
    loadButton.replaceWith(dashboardButton(loadButton.textContent, loadBatches));
    form.addEventListener("submit", async event => {
        event.preventDefault();
        const submit = form.querySelector("button[type=submit]");
        const status = document.getElementById("recovery-message");
        submit.disabled = true;
        try {
            const batches = Array.from(fields.children, row => {
                const values = Object.fromEntries(Array.from(row.querySelectorAll("input"), input => [input.name, input.value]));
                return {...values, quantity: Number(values.quantity), manufactured_on: values.manufactured_on || null,
                    supplier_reference: values.supplier_reference || null};
            });
            if (!batches.length) throw new Error("Add at least one batch row.");
            await recoveryRequest(`/admin/api/inventory/${product.value}/batches`, "POST", {batches});
            fields.replaceChildren();
            addRow();
            await loadBatches();
            status.textContent = "Batch inventory recorded.";
        } catch (error) {
            status.textContent = error.message;
        } finally {
            submit.disabled = false;
        }
    });
    addRow();
})();
