let prescriptions = [];
let currentStatus = "PENDING";
let selectedPrescription = null;
let requestVersion = 0;

const $ = id => document.getElementById(id);

const dialog = $("review-dialog");

async function apiRequest(url, options = {}) {

    const response = await fetch(url, {
        credentials: "same-origin",
        cache: "no-store",
        ...options
    });

    if (response.status === 401) {
        window.location.href = "/pharmacist/login";
        throw new Error("Session expired.");
    }

    if (response.status === 403) {
        throw new Error("Pharmacist authorization required.");
    }

    const data = await response.json();

    if (!response.ok) {
        throw new Error(
            typeof data.detail === "string"
                ? data.detail
                : "Request failed. Please check the supplied details."
        );
    }

    return data;
}


function notify(message, error = false) {

    const element = $("notification");

    element.textContent = message;
    element.classList.toggle("error", error);
    element.hidden = false;
}


async function loadDashboard() {

    const version = ++requestVersion;

    $("refresh-button").disabled = true;

    prescriptions = [];
    $("prescription-table").replaceChildren();
    $("empty-state").hidden = true;

    try {

        const [stats, result] = await Promise.all([
            apiRequest("/pharmacist/api/statistics"),
            apiRequest(
                `/pharmacist/api/prescriptions?status=${currentStatus}`
            )
        ]);

        if (version !== requestVersion) return;

        $("stat-total").textContent = stats.total;
        $("stat-pending").textContent = stats.pending;
        $("stat-approved").textContent = stats.approved;
        $("stat-rejected").textContent = stats.rejected;

        prescriptions = result.prescriptions;

        renderTable();

    } catch (error) {

        if (version !== requestVersion) return;

        prescriptions = [];
        renderTable();

        $("empty-state").hidden = true;

        [
            "stat-total",
            "stat-pending",
            "stat-approved",
            "stat-rejected"
        ].forEach(id => {
            $(id).textContent = "?";
        });

        notify(error.message, true);

    } finally {

        if (version === requestVersion) {
            $("refresh-button").disabled = false;
        }
    }
}


function addCell(row, value) {

    const cell = document.createElement("td");

    cell.textContent = value ?? "—";

    row.appendChild(cell);

    return cell;
}


function renderTable() {

    const search = $("search-input").value.toLowerCase();

    const filtered = prescriptions.filter(item => {

        const text = [
            item.submission_id,
            item.customer_name,
            item.customer_id,
            item.product_name
        ].join(" ").toLowerCase();

        return text.includes(search);
    });

    const tbody = $("prescription-table");

    tbody.replaceChildren();

    $("empty-state").hidden = filtered.length !== 0;

    filtered.forEach(item => {

        const row = document.createElement("tr");

        addCell(row, `#${item.submission_id}`);
        addCell(row, item.customer_name || item.customer_id);
        addCell(row, item.product_name);
        addCell(row, item.submitted_at);

        const statusCell = document.createElement("td");
        const badge = document.createElement("span");

        badge.className = `badge ${item.verification_status}`;
        badge.textContent = item.verification_status;

        statusCell.appendChild(badge);
        row.appendChild(statusCell);

        const actions = document.createElement("td");

        const button = document.createElement("button");

        const pending = [
            "SUBMITTED",
            "UNDER_REVIEW"
        ].includes(item.verification_status);

        button.className = "btn btn-primary";
        button.textContent = pending ? "Review" : "View Details";

        button.addEventListener("click", () => {
            openReview(item);
        });

        actions.appendChild(button);
        row.appendChild(actions);

        tbody.appendChild(row);
    });
}


function openReview(item) {

    selectedPrescription = item;

    $("review-form").reset();
    $("prescription-ocr-status").textContent = "";
    $("prescription-ocr-text").value = "";
    $("prescription-ocr-draft").hidden = true;
    $("review-error").textContent = "";

    $("review-details").textContent = [
        `Prescription: #${item.submission_id}`,
        `Patient: ${item.customer_name || item.customer_id}`,
        `Medicine: ${item.product_name}`,
        `Status: ${item.verification_status}`,
        `Authorized quantity: ${item.authorized_quantity ?? "—"}`,
        `Used quantity: ${item.used_quantity ?? 0}`,
        `Valid until: ${item.valid_until ?? "—"}`,
        `Reviewed by: ${item.reviewed_by ?? "—"}`
    ].join("\n");

    $("document-link").href =
        `/pharmacist/prescriptions/${item.submission_id}/document`;

    const pending = [
        "SUBMITTED",
        "UNDER_REVIEW"
    ].includes(item.verification_status);

    $("decision").disabled = !pending;
    $("review-notes").disabled = !pending;
    $("submit-review").hidden = !pending;

    if (!pending) {

        $("decision").value = item.verification_status;
        $("review-notes").value = item.review_notes || "";

        $("valid-until").value = item.valid_until || "";
        $("authorized-quantity").value =
            item.authorized_quantity ?? "";
    }

    updateApprovalFields();

    dialog.showModal();
}


function updateApprovalFields() {

    const approved = $("decision").value === "APPROVED";

    const editable = !$("decision").disabled;

    $("approval-fields").hidden = !approved;

    $("valid-until").required = approved && editable;
    $("authorized-quantity").required = approved && editable;

    $("valid-until").disabled = !approved || !editable;
    $("authorized-quantity").disabled = !approved || !editable;
}


$("decision").addEventListener("change", updateApprovalFields);


$("run-prescription-ocr").addEventListener("click", async event => {
    const submission = selectedPrescription?.submission_id;
    if (!submission) return;
    const button = event.currentTarget;
    const status = $("prescription-ocr-status");
    button.disabled = true;
    status.textContent = "Reading the image locally…";
    try {
        const response = await apiRequest(`/pharmacist/prescriptions/${submission}/ocr`, {method: "POST"});
        if (!dialog.open || selectedPrescription?.submission_id !== submission) return;
        $("prescription-ocr-text").value = response.lines.map(line =>
            `${line.uncertain ? "[uncertain] " : ""}${line.text}`
        ).join("\n");
        $("prescription-ocr-draft").hidden = !response.lines.length;
        const suggestions = response.lines.flatMap(line => {
            const match = line.medicine_suggestion;
            if (!match?.best_candidate) return [];
            return [match.best_candidate, ...match.alternatives].map(candidate =>
                candidate.product_name + (candidate.match_score == null ? "" : " (" + candidate.match_score + ")")
            );
        });
        status.textContent = response.lines.length
            ? "OCR draft ready. " + response.lines.filter(line => line.uncertain).length + " uncertain lines."
              + (suggestions.length ? " Catalogue suggestions to verify: " + [...new Set(suggestions)].join(", ") : "")
            : "OCR found no readable lines. Use the original.";
    } catch (error) {
        if (dialog.open && selectedPrescription?.submission_id === submission) status.textContent = error.message;
    } finally {
        button.disabled = false;
    }
});

$("review-form").addEventListener("submit", async event => {

    event.preventDefault();

    if (
        !selectedPrescription ||
        $("decision").disabled ||
        $("submit-review").disabled
    ) return;

    const decision = $("decision").value;
    const approved = decision === "APPROVED";

    const payload = {
        decision,
        review_notes: $("review-notes").value.trim(),
        valid_until: approved ? $("valid-until").value : null,
        authorized_quantity: approved
            ? Number($("authorized-quantity").value)
            : null
    };

    if (payload.review_notes.length < 5) {
        $("review-error").textContent =
            "Enter at least five characters in review notes.";
        return;
    }

    if (approved && (
        !Number.isSafeInteger(payload.authorized_quantity)
        || payload.authorized_quantity <= 0
        || !payload.valid_until
    )) {
        $("review-error").textContent =
            "Enter a valid expiry date and authorized quantity.";
        return;
    }

    const confirmed = window.confirm(
        approved
            ? "Approve this prescription? Paid orders may enter fulfillment."
            : "Reject this prescription? Eligible paid orders may be refunded."
    );

    if (!confirmed) return;

    const button = $("submit-review");

    button.disabled = true;
    button.textContent = "Submitting...";

    $("review-error").textContent = "";

    try {

        await apiRequest(
            `/pharmacist/prescriptions/${selectedPrescription.submission_id}/review`,
            {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify(payload)
            }
        );

        dialog.close();

        notify(
            `Prescription ${decision.toLowerCase()} successfully.`
        );

        await loadDashboard();

    } catch (error) {

        $("review-error").textContent =
            error.message + " Refresh and check the status before retrying.";

    } finally {

        button.disabled = false;
        button.textContent = "Submit Review";
    }
});


$("close-dialog").addEventListener("click", () => {

    if (!$("submit-review").disabled) {
        dialog.close();
    }
});


dialog.addEventListener("cancel", event => {

    if ($("submit-review").disabled) {
        event.preventDefault();
    }
});


document.querySelectorAll(".nav-item").forEach(button => {

    button.addEventListener("click", () => {

        document.querySelectorAll(".nav-item").forEach(item => {
            item.classList.remove("active");
        });

        button.classList.add("active");

        currentStatus = button.dataset.status;

        $("section-title").textContent = button.textContent.trim();

        $("search-input").value = "";

        loadDashboard();
    });
});


$("search-input").addEventListener("input", renderTable);

$("refresh-button").addEventListener("click", loadDashboard);

loadDashboard();


$("logout-button").addEventListener("click", async () => {

    if (!window.confirm("Are you sure you want to log out?")) {
        return;
    }

    const button = $("logout-button");

    button.disabled = true;

    try {

        await apiRequest("/auth/logout", {
            method: "POST"
        });

        window.location.replace("/pharmacist/login");

    } catch (error) {

        notify(error.message, true);

        button.disabled = false;
    }
});

window.addEventListener("pageshow", event => {

    if (event.persisted) {
        window.location.reload();
    }
});

dialog.addEventListener("close", () => {
    $("prescription-ocr-text").value = "";
    $("prescription-ocr-status").textContent = "";
    $("prescription-ocr-draft").hidden = true;
});
