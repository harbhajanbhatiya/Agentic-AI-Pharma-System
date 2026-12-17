const registrationList = document.getElementById("pharmacist-registrations");
const staffReviewMessage = document.getElementById("staff-review-message");
const invitationForm = document.getElementById("admin-invitation");

async function staffRequest(path, method = "GET", body) {
    const response = await fetch(path, {
        method,
        ...(body && {headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)}),
    });
    const data = await response.json();
    if (!response.ok) {
        throw new Error(typeof data.detail === "string" ? data.detail : "The request could not be completed.");
    }
    return data;
}

async function loadRegistrations() {
    try {
        const rows = await staffRequest("/admin/api/pharmacist-registrations");
        registrationList.replaceChildren();
        if (!rows.length) registrationList.textContent = "No pharmacist registrations.";
        for (const row of rows) {
            const item = document.createElement("li");
            const description = document.createElement("p");
            description.textContent = [row.full_name, row.email, row.phone, row.licence_number, row.qualification, row.status].join(" · ");
            item.append(description);
            const actions = {
                PENDING: [["Approve", "APPROVED"], ["Reject", "REJECTED"]],
                APPROVED: [["Deactivate", "DEACTIVATED"]],
            };
            for (const [label, status] of actions[row.status] || []) {
                const button = document.createElement("button");
                button.type = "button";
                button.className = "btn btn-outline btn-sm";
                button.textContent = label;
                button.addEventListener("click", async () => {
                    button.disabled = true;
                    try {
                        const result = await staffRequest(
                            "/admin/api/pharmacist-registrations/" + encodeURIComponent(row.customer_id),
                            "PATCH", {status},
                        );
                        staffReviewMessage.textContent = result.message;
                        await loadRegistrations();
                    } catch (error) {
                        staffReviewMessage.textContent = error.message;
                        button.disabled = false;
                    }
                });
                item.append(button);
            }
            registrationList.append(item);
        }
    } catch (error) {
        staffReviewMessage.textContent = error.message;
    }
}

invitationForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const output = document.getElementById("admin-invitation-code");
    const email = new FormData(invitationForm).get("email");
    const button = invitationForm.querySelector("button");
    button.disabled = true;
    output.value = "";
    try {
        const result = await staffRequest("/admin/api/invitations?email=" + encodeURIComponent(email), "POST");
        output.value = result.invitation;
        output.focus();
        output.select();
        staffReviewMessage.textContent = "Invitation created. Share the code with the intended administrator. It expires in 24 hours.";
    } catch (error) {
        staffReviewMessage.textContent = error.message;
    } finally {
        button.disabled = false;
    }
});
document.getElementById("load-staff-registrations").addEventListener("click", loadRegistrations);
