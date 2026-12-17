const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.resolve(__dirname, "../..");
const source = fs.readFileSync(path.join(root, "app/static/js/chat.js"), "utf8");

test("catalogue replies keep the selection command and use the product name as the chat label", async () => {
    const product = {
        product_name: 'Demo Medicine & Co.',
        stock_quantity: 5,
        select_command: "select-catalogue-product 123 100.25",
    };
    const context = {
        App: {page() {}},
        console,
        esc: (value) => String(value).replaceAll("&", "&amp;"),
        fetch: async () => ({
            ok: true,
            json: async () => ({response: "Choose a product.", candidates: [product]}),
        }),
    };
    const assistant = vm.runInNewContext(source + "\nAssistant", context);
    const reply = await assistant.respond("Find demo medicine");
    assert.match(reply.html, /data-agent-options/);
    assert.match(reply.html, /data-agent-reply="select-catalogue-product 123 100\.25"/);
    assert.match(reply.html, /data-agent-label="Select Demo Medicine &amp; Co\."/);

    const option = {
        dataset: {agentReply: product.select_command, agentLabel: "Select " + product.product_name},
        disabled: false,
        closest(selector) {
            if (selector === "button[data-agent-reply]") return this;
            if (selector === ".msg") return message;
            return null; // A standalone reply must also work without a button group.
        },
    };
    const message = {querySelectorAll: () => [option]};
    let click;
    const log = {
        lastElementChild: message,
        addEventListener(event, listener) {
            assert.equal(event, "click");
            click = () => listener({target: option});
        },
    };
    let busy = true;
    const submissions = [];
    assistant.bindReplies(log, () => busy, (...args) => submissions.push(args));
    click();
    assert.equal(option.disabled, false);
    busy = false;
    log.lastElementChild = {};
    click();
    assert.equal(option.disabled, false);
    log.lastElementChild = message;
    click();
    click();
    assert.equal(option.disabled, true);
    assert.deepEqual(submissions, [[product.select_command, "Select Demo Medicine & Co."]]);
});
