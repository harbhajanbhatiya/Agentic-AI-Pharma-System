const Assistant = {

  apiEndpoint: "/api/chat",

  busy: false,

  async reset(channel) {
    const response = await fetch(`/api/chat/reset?channel=${channel}`, {
      method: "POST",
      credentials: "same-origin"
    });
    if (!response.ok) throw new Error("Could not reset the conversation. Try again after signing in.");
  },

  bindReplies(log, isBusy, send) {
    log.addEventListener("click", (event) => {
      const stockAlert = event.target.closest("button[data-stock-alert]");
      if (stockAlert && !stockAlert.disabled) {
        stockAlert.disabled = true;
        fetch(`/user/api/stock-alerts/${encodeURIComponent(stockAlert.dataset.stockAlert)}`, {method: "POST"})
          .then(async response => {
            const result = await response.json();
            if (!response.ok) throw new Error(result.detail || "Could not save the stock alert.");
            stockAlert.textContent = "Stock alert saved";
          }).catch(error => {
            stockAlert.disabled = false;
            Toast.show(error.message, "error");
          });
        return;
      }
      const button = event.target.closest("button[data-agent-reply]");
      const message = button?.closest(".msg");
      if (!message || message !== log.lastElementChild || button.disabled || isBusy()) {
        return;
      }

      const group = button.closest(".agent-options, [data-agent-options]") || message;
      group.querySelectorAll("button[data-agent-reply]").forEach((option) => {
        option.disabled = true;
      });
      send(button.dataset.agentReply, button.dataset.agentLabel);
    });
  },

  async respond(text, opts = {}) {

    const message = String(text || "").trim();

    const channel = opts.voice === true
      ? "voice"
      : "chat";

    const reply = (message) => ({
      html: `<p>${esc(message)}</p>`,
      speech: message,
      action: null
    });

    if (!message) {
      return reply("Please enter a message.");
    }

    if (message.length > 2000) {
      return reply("Your message is too long.");
    }

    if (Assistant.busy) {
      return reply(
        "Please wait for the previous request to finish."
      );
    }

    Assistant.busy = true;

    try {

      const response = await fetch(
        `${Assistant.apiEndpoint}?channel=${channel}`,
        {
          method: "POST",

          credentials: "same-origin",

          headers: {
            "Content-Type": "application/json"
          },

          body: JSON.stringify({
            message: message,
            source: opts.voice === true ? "voice" : "text"
          })
        }
      );

      if (response.status === 401) {

        window.location.href = "/user/login";

        return reply("Please log in again.");
      }

      if (!response.ok) {

        return reply(
          "The assistant could not process your request. " +
          "Check your cart before trying again."
        );
      }

      const data = await response.json();

      if (typeof Layout !== "undefined") {
        Layout.refreshBadges();
      }

      const answer = data.response ||
        "I couldn't process your request.";

      let html = `<p style="white-space:pre-wrap">${esc(answer)}</p>`;

      const candidates = data.candidates || [];
      if (candidates.length) html += '<div data-agent-options>';
      for (const candidate of candidates) {
        const stock = candidate.stock_quantity == null ? null : candidate.stock_quantity > 0 ? "In stock" : "Out of stock";
        const prescription = {TRUE: "Prescription required", FALSE: "Prescription not required", UNKNOWN: "Policy needs pharmacist review"}[candidate.prescription_status];
        const labels = [
          candidate.brand_name, candidate.generic_name, candidate.strength, candidate.dosage_form, candidate.package_size,
          candidate.price_inr == null ? null : `₹${Number(candidate.price_inr).toFixed(2)}`,
          stock, prescription,
          candidate.is_simulated_policy ? "Simulated classification" : null,
          candidate.match_method === "FUZZY" ? "Similar spelling. Confirm the exact product." : null,
        ].filter(Boolean);
        html += `<div class="card"><strong>${esc(candidate.product_name)}</strong>
          <p>${esc(labels.join(" · "))}</p>
          <button type="button" class="btn btn-outline btn-sm" data-agent-reply="${esc(candidate.select_command)}"
            data-agent-label="${esc(`Select ${candidate.product_name}`)}"
            ${candidate.stock_quantity === 0 ? "disabled" : ""}>Select</button>
          ${candidate.stock_quantity === 0 ? `<button type="button" class="btn btn-outline btn-sm"
            data-stock-alert="${esc(candidate.product_id)}">Notify me when in stock</button>` : ""}
          </div>`;
      }

      if (candidates.length) html += "</div>";

      const answerLower = answer.toLowerCase();

      if (
        answerLower.includes("cart") ||
        answerLower.includes("checkout")
      ) {

        html += `
          <div class="btn-row mt-2">
            <a href="/user/cart"
               class="btn btn-outline btn-sm">
              <i class="fa-solid fa-cart-shopping"></i>
              View Cart
            </a>
          </div>
        `;
      }

      if (
        answerLower.includes("order status") ||
        answerLower.includes("previous orders")
      ) {

        html += `
          <div class="btn-row mt-2">
            <a href="/user/orders"
               class="btn btn-outline btn-sm">
              My Orders
            </a>
          </div>
        `;
      }

      const action = data.action;

      if (data.stage === "CHECKOUT_ON_HOLD") {

        html += `
          <div class="agent-options">

            <button type="button"
                    class="btn btn-primary btn-sm"
                    data-agent-reply="retry">

              <i class="fa-solid fa-rotate-right"></i>
              Retry Checkout

            </button>

            <button type="button"
                    class="btn btn-outline btn-sm"
                    data-agent-reply="cancel">

              Checkout Later

            </button>

          </div>
        `;
      }

      if (action?.type === "UPLOAD_PRESCRIPTION") {

        const cartId = Number(action.cart_id);
        const productId = Number(action.product_id);

        if (
          Number.isSafeInteger(cartId) &&
          Number.isSafeInteger(productId) &&
          cartId > 0 &&
          productId > 0
        ) {

          const uploadUrl =
            `/user/upload-prescription?cart_id=${cartId}` +
            `&product_id=${productId}&source=${channel}`;

          html += `
            <div class="btn-row mt-2">

              <a href="${uploadUrl}"
                 class="btn btn-primary">

                <i class="fa-solid fa-file-medical"></i>

                Upload Prescription

              </a>

            </div>
          `;

          return {
            html: html,
            speech: answer,
            action: {
              type: "UPLOAD_PRESCRIPTION",
              cart_id: cartId,
              product_id: productId,
              url: uploadUrl,
              navigate: false
            }
          };

        }
      }

      const productOptions = [
        ...answer.matchAll(/^(\d+)\.\s+(.+)$/gm)
      ];

      if (
        productOptions.length > 0 &&
        answerLower.includes("which product")
      ) {

        html += '<div class="agent-options">';

        for (const option of productOptions) {

          html += `
            <button type="button"
                    class="btn btn-outline btn-sm"
                    data-agent-reply="${esc(option[1])}">
              ${esc(option[2])}
            </button>
          `;
        }

        html += '</div>';
      }

      if (/\(yes\/no\)/i.test(answer)) {

        html += `
          <div class="agent-options">

            <button type="button"
                    class="btn btn-primary btn-sm"
                    data-agent-reply="yes">
              Yes
            </button>

            <button type="button"
                    class="btn btn-outline btn-sm"
                    data-agent-reply="no">
              No
            </button>

          </div>
        `;
      }

      if (
        action &&
        action.type === "INITIATE_PAYMENT"
      ) {

        const cartId = Number(action.cart_id);

        if (
          Number.isSafeInteger(cartId) &&
          cartId > 0
        ) {

          const checkoutUrl =
            `${action.delivery_confirmed ? "/checkout/payment" : "/checkout"}?cart_id=${cartId}&source=${channel}`;

          html += `
            <div class="btn-row mt-2">
              <a href="${checkoutUrl}"
                 class="btn btn-primary">
                <i class="fa-solid fa-lock"></i>
                Continue to Secure Checkout
              </a>
            </div>
          `;

          return {
            html: html,
            speech: answer,
            action: {
              type: "INITIATE_PAYMENT",
              cart_id: cartId,
              url: checkoutUrl,
              navigate: false
            }
          };
        }
      }

      return {
        html: html,
        speech: answer,
        action: null
      };

    } catch (error) {

      console.error("Assistant request failed:", error);

      return reply(
        "Unable to connect to the AI assistant. " +
        "Please check your cart before retrying."
      );

    } finally {

      Assistant.busy = false;
    }
  }
};

/* ------------------------------- Chat page ------------------------------- */

App.page('chat', () => {

    const log = $('#chatLog');
    const form = $('#chatForm');
    const input = $('#chatInput');
    const sendBtn = $('#sendBtn');

    const user = Layout.currentUser || {};

    const userName =
        user.full_name ||
        user.name ||
        "Customer";

    let busy = false;

    if (!log || !form || !input || !sendBtn) {
        console.error("Chat interface elements are missing.");
        return;
    }

    function addMsg(role, html, plain) {

        const el = document.createElement('div');

        el.className = 'msg ' + role;

        el.innerHTML = `
            <span class="avatar">
                ${
                    role === 'bot'
                    ? '<i class="fa-solid fa-robot"></i>'
                    : esc(Util.initials(userName))
                }
            </span>

            <div class="bubble">
                ${plain ? `<p>${esc(plain)}</p>` : html}
                <time>${Util.time()}</time>
            </div>
        `;

        log.appendChild(el);

        log.scrollTop = log.scrollHeight;

        return el;
    }

    function welcome() {

        log.innerHTML = '';

        addMsg('bot', `
            <p>Hello ${esc(userName.split(' ')[0])}!</p>

            <p>I am your AI pharmacy assistant.</p>

            <p>I can help you search medicines,
            check availability, manage your cart
            and proceed to secure checkout.</p>

            <p>What would you like today?</p>
        `);
    }

    async function restoreHistory() {

        busy = true;
        sendBtn.disabled = true;

        try {

            const response = await fetch(
                "/api/chat/history?channel=chat",
                {
                    credentials: "same-origin",
                    cache: "no-store"
                }
            );

            if (response.status === 401) {

                window.location.href = "/user/login";
                return false;
            }

            if (!response.ok) {

                throw new Error(
                    "Unable to load chat history."
                );
            }

            const data = await response.json();

            log.innerHTML = "";

            const messages = data.messages || [];

            if (!messages.length) {

                welcome();
                return true;
            }

            for (const message of messages) {

                if (message.role === "user") {

                    addMsg(
                        "user",
                        "",
                        message.content
                    );

                } else if (message.role === "bot") {

                    addMsg(
                        "bot",
                        `<p style="white-space:pre-wrap">${
                            esc(message.content)
                        }</p>`
                    );
                }
            }

            log.scrollTop = log.scrollHeight;

            return true;

        } catch (error) {

            console.error(
                "Chat history error:",
                error
            );

            log.innerHTML = "";

            addMsg(
                "bot",
                "<p>Unable to restore your conversation. " +
                "Please refresh the page.</p>"
            );

            return false;

        } finally {

            busy = false;
            sendBtn.disabled = false;
        }
    }

    async function send(text, label) {

        text = String(text || "").trim();

        if (!text || busy) {
            return;
        }

        busy = true;
        sendBtn.disabled = true;
        input.value = '';

        addMsg('user', '', label || text);

        const typing = addMsg('bot', `
            <div class="typing"
                 aria-label="Assistant is typing">
                <i></i><i></i><i></i>
            </div>
        `);

        try {

            const result = await Assistant.respond(text);

            typing.remove();

            addMsg('bot', result.html);

        } catch (error) {

            console.error("Chat error:", error);

            typing.remove();

            addMsg('bot', `
                <p>Unable to process your request.
                Please check your cart before retrying.</p>
            `);

        } finally {

            busy = false;
            sendBtn.disabled = false;
            input.focus();

            window.dispatchEvent(
                new Event("pharmagent:cart-updated")
            );
        }
    }

    form.addEventListener('submit', (event) => {

        event.preventDefault();

        send(input.value);
    });

    const suggestions = $('#suggestions');

    Assistant.bindReplies(log, () => busy, send);

    if (suggestions) {

        suggestions.addEventListener('click', (event) => {

            const button = event.target.closest('[data-q]');

            if (button) {
                send(button.dataset.q);
            }
        });
    }

    const clearButton = $('#clearChat');

    if (clearButton) {

        clearButton.addEventListener('click', async () => {

            if (busy) {
                return;
            }

            const confirmed = await Modal.confirm({

                title: 'Clear chat display?',

                message:
                    'Visible messages will be cleared. ' +
                    'The assistant will retain its conversation context.',

                confirmText: 'Clear',

                danger: true,

                icon: 'fa-eraser'
            });

            if (!confirmed || busy) return;
            busy = true;
            sendBtn.disabled = true;
            try {
                await Assistant.reset("chat");
                welcome();
                Toast.show("Chat reset.", "info");
            } catch (error) {
                Toast.show(error.message, "error");
            } finally {
                busy = false;
                sendBtn.disabled = false;
            }
        });
    }

        async function initializeChat() {

        const resumeParams = new URLSearchParams(
            window.location.search
        );

        if (resumeParams.get("resume") === "payment") {

            busy = true;
            sendBtn.disabled = true;

            try {

                const orderId = Number(
                    resumeParams.get("order_id")
                );

                if (
                    !Number.isSafeInteger(orderId) ||
                    orderId <= 0
                ) {
                    throw new Error("Invalid order ID.");
                }

                const response = await fetch(
                    "/api/chat/payment/resume",
                    {
                        method: "POST",

                        credentials: "same-origin",

                        headers: {
                            "Content-Type": "application/json"
                        },

                        body: JSON.stringify({
                            order_id: orderId,
                            channel: "chat"
                        })
                    }
                );

                const result = await response.json();

                if (!response.ok) {

                    throw new Error(
                        typeof result.detail === "string"
                            ? result.detail
                            : "Unable to confirm payment."
                    );
                }

                history.replaceState(
                    null,
                    "",
                    window.location.pathname
                );

                await restoreHistory();

            } catch (error) {

                console.error(
                    "Payment resume error:",
                    error
                );

                await restoreHistory();

                addMsg(
                    "bot",
                    "<p>Unable to restore your payment confirmation. " +
                    "Please check My Orders or refresh this page.</p>"
                );

            } finally {

                busy = false;
                sendBtn.disabled = false;
            }

            return;
        }

        const restored = await restoreHistory();

        if (!restored) {
            return;
        }

        if (
            resumeParams.get("resume") === "prescription"
        ) {

            history.replaceState(
                null,
                "",
                window.location.pathname
            );

            addMsg(
                "bot",
                "<p>Checking your updated prescription " +
                "and checkout requirements...</p>"
            );

            await send("Recheck checkout");
        }
    }

    initializeChat();

});