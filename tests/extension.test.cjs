const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const vm = require("node:vm");
const { setImmediate: settle } = require("node:timers/promises");

require("../extension/editor.js");
// The fake textarea only consumes the standard Event fields.
globalThis.InputEvent = Event;

function session(t, initial, respond = () => []) {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const calls = [];
    const states = [];
    const events = [];
    const field = {
        value: initial, selectionEnd: initial.length, isConnected: true,
        matches: () => false, focus() {},
        setRangeText(replacement, start, end) {
            this.value = this.value.slice(0, start) + replacement + this.value.slice(end);
            this.selectionEnd = start + replacement.length;
        },
        dispatchEvent(event) {
            events.push(event);
            editor.input();
        },
    };
    const request = async (type, text, signal) => {
        calls.push({ type, text, signal });
        return respond(type, text);
    };
    const editor = new GrammerliEditor(field, request, state => states.push(state));
    t.after(() => editor.close());
    return {
        editor, field, calls, events, states,
        get view() { return states.at(-1); },
        type(value, caret = value.length, composing = false) {
            field.value = value;
            field.selectionEnd = caret;
            editor.input(composing);
        },
        async tick(ms = 300) { t.mock.timers.tick(ms); await settle(); },
    };
}

test("debounces and coalesces paragraph edits and paste, retaining whitespace", async t => {
    const s = session(t, "Untouched\n\nA\n\nB\n\nEnd");
    s.type("Untouched\n\nA1\n\nB\n\nEnd", 13);
    await s.tick(299);
    s.type("Untouched\n\nA1\n\nB2\nline\n \n  C  \n\nEnd", 29);
    await s.tick(299);
    assert.equal(s.calls.length, 0);
    await s.tick(1);
    assert.deepEqual(s.calls.map(c => c.text), ["A1", "B2\nline", "  C  "]);
    s.type(s.field.value.replace("A1\n\nB2", "A1 B2"), 14);
    await s.tick();
    assert.equal(s.calls.at(-1).text, "A1 B2\nline");
    assert.equal(s.calls.length, 4);
});

test("defers composing input and checks the committed text once", async t => {
    const s = session(t, "");
    s.type("Quy", 3, true);
    await s.tick(700);
    assert.equal(s.calls.length, 0);
    s.type("Quỳnh");
    await s.tick();
    assert.deepEqual(s.calls.map(c => c.text), ["Quỳnh"]);
});

test("quick fix uses UTF-16 paragraph offsets and rechecks overlapping issues", async t => {
    const issue = { start: 3, end: 12, original: "sent sent", replacements: ["sent"] };
    const s = session(t, "Intro\n\n", () => s.calls.length === 1 ? [issue, issue] : []);
    s.type("Intro\n\n🙂 sent sent\t");
    await s.tick();
    const old = s.view.rows;
    old[0].accept("sent");
    old[1].accept("other");
    assert.equal(s.field.value, "Intro\n\n🙂 sent\t");
    assert.deepEqual(s.events.map(e => [e.type, e.bubbles]), [["input", true]]);
    await s.tick();
    assert.deepEqual(s.calls.map(c => c.text), ["🙂 sent sent\t", "🙂 sent\t"]);
});

test("remember rechecks the flagged name and keeps other grammar issues", async t => {
    let saved = false;
    const spell = { start: 0, end: 5, original: "Quynh", replacements: [], rule_id: "MORFOLOGIK_RULE_EN_US" };
    const repeat = { start: 6, end: 15, original: "sent sent", replacements: ["sent"] };
    const s = session(t, "", (type, text) => {
        if (type === "remember") { saved = text === "Quynh"; return; }
        return saved ? [repeat] : [spell, repeat];
    });
    s.type("Quynh sent sent");
    await s.tick();
    await s.view.rows[0].remember();
    assert.deepEqual(s.calls.map(c => c.type), ["quick", "remember", "quick"]);
    assert.deepEqual(s.view.rows.map(row => row.issue), [repeat]);
});

test("rewrite applies a subset once, including insertion and deletion, preserving surrounding text", async t => {
    const selection = "🙂 I  go now";
    const edits = [
        { start: 3, end: 3, original: "", replacement: "yes, " },
        { start: 4, end: 6, original: "  ", replacement: " " },
        { start: 8, end: 12, original: " now", replacement: "" },
    ];
    const s = session(t, "First\n\n  before " + selection + "\tafter", type => type === "rewrite" ? edits : []);
    const start = s.field.value.indexOf(selection);
    await s.editor.rewrite(start, start + selection.length);
    assert.deepEqual(s.calls.map(c => c.text), [selection]);
    s.view.apply(new Set([0, 2]));
    assert.equal(s.field.value, "First\n\n  before 🙂 yes, I  go\tafter");
    assert.equal(s.events.length, 1);
    await s.tick();
    assert.equal(s.calls.at(-1).text, "  before 🙂 yes, I  go\tafter");
});

test("a quick reply cannot supersede a rewrite and restored text cannot revive an old revision", async t => {
    const quick = Promise.withResolvers();
    const rewrite = Promise.withResolvers();
    const s = session(t, "", type => type === "quick" ? quick.promise : rewrite.promise);
    s.type("Hello");
    await s.tick();
    const review = s.editor.rewrite(0, 5);
    assert.equal(s.calls[0].signal.aborted, true);
    quick.resolve([]);
    await settle();
    assert.equal(s.view.message, "Rewriting selection…");
    s.type("Hello!");
    s.type("Hello");
    rewrite.resolve([]);
    await review;
    assert.equal(s.view.mode, "quick");
    assert.equal(s.view.edits, undefined);
});

test("closing a field ignores its pending rewrite response", async t => {
    const response = Promise.withResolvers();
    const s = session(t, "Hello", () => response.promise);
    const pending = s.editor.rewrite(0, 5);
    s.editor.close();
    response.resolve([]);
    await pending;
    assert.equal(s.states.length, 1);
    assert.ok(s.calls[0].signal.aborted);
});

test("rewrite checks the live snapshot again before applying a reviewed edit", async t => {
    const s = session(t, "Hello", () => [{ start: 0, end: 5, original: "Hello", replacement: "Hi" }]);
    await s.editor.rewrite(0, 5);
    s.field.value = "Hello to you";
    s.view.apply(new Set([0]));
    assert.equal(s.field.value, "Hello to you");
    assert.equal(s.events.length, 0);
});

test("invalid spans show a retry that resubmits the original selection; empty results can be closed", async t => {
    const s = session(t, "xx Hello", () => s.calls.length === 1
        ? [{ start: 0, end: 1, original: "x", replacement: "" }] : []);
    await s.editor.rewrite(3, 8);
    assert.match(s.view.message, /invalid rewrite/);
    await s.view.retry();
    assert.deepEqual(s.calls.map(c => c.text), ["Hello", "Hello"]);
    assert.equal(s.view.message, "No edits suggested.");
    await s.editor.cancelReview();
    assert.equal(s.view.mode, "quick");
    assert.equal(s.field.value, "xx Hello");
});

function worker(fetch) {
    let listener;
    const storage = {};
    vm.runInNewContext(readFileSync(require.resolve("../extension/worker.js"), "utf8"), {
        AbortController, fetch,
        chrome: {
            action: { onClicked: { addListener() {} } },
            runtime: { onMessage: { addListener(fn) { listener = fn; } } },
            storage: { local: {
                async get() { return structuredClone(storage); },
                async set(data) { Object.assign(storage, structuredClone(data)); },
            } },
        },
    });
    let id = 0;
    return {
        storage,
        send(type, text) {
            return new Promise(resolve => listener({ type, text, id: ++id },
                { tab: {}, frameId: 0, documentId: "doc" }, result => resolve(structuredClone(result))));
        },
    };
}

test("worker remembers case-sensitive names across concurrent saves and uses the default rewrite model", async () => {
    const requests = [];
    const w = worker(async (url, options) => {
        requests.push([url, JSON.parse(options.body)]);
        return Response.json({ issues: [], edits: [] });
    });
    await Promise.all(["Quynh", "Acme", "Quynh", "quynh"].map(name => w.send("remember", name)));
    const names = ["Quynh", "Acme", "quynh"];
    assert.deepEqual(w.storage, { known_names: names });
    await w.send("quick", "hello");
    await w.send("rewrite", "hello");
    assert.deepEqual(requests, [
        ["http://127.0.0.1:8000/check/quick", { text: "hello", known_names: names }],
        ["http://127.0.0.1:8000/rewrite", { text: "hello" }],
    ]);
});

test("worker distinguishes unreachable API and backend service failures", async () => {
    const offline = worker(async () => { throw TypeError("Failed to fetch"); });
    assert.match((await offline.send("quick", "hello")).error, /local API on port 8000/);
    for (const service of ["LanguageTool", "Ollama"]) {
        const w = worker(async () => Response.json({ detail: service + " timed out." }, { status: 503 }));
        assert.equal((await w.send("rewrite", "hello")).error, service + " timed out.");
    }
});
