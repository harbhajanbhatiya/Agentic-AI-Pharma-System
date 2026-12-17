const staffForm = document.getElementById("staff-auth");

staffForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = staffForm.querySelector("button");
    const message = document.getElementById("staff-message");
    button.disabled = true;
    message.textContent = "Submitting…";
    try {
        const response = await fetch(staffForm.dataset.endpoint, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(Object.fromEntries(new FormData(staffForm))),
        });
        const data = await response.json();
        if (!response.ok) {
            throw new Error(typeof data.detail === "string" ? data.detail : "Check the fields and try again.");
        }
        if (data.redirect) {
            window.location.assign(data.redirect);
        } else {
            staffForm.reset();
            message.textContent = data.message;
        }
    } catch (error) {
        message.textContent = error.message;
    } finally {
        button.disabled = false;
    }
});
