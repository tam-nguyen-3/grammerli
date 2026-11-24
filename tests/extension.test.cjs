const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const vm = require("node:vm");
const { setImmediate: settle } = require("node:timers/promises");

require("../extension/editor.js");
require("../extension/adapters.js");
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
    const editor = new GrammerliEditor(new GrammerliTextarea(field), request, state => states.push(state));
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
    assert.deepEqual(s.calls.map(c => c.text), ["Untouched", "A1", "B2\nline", "  C  ", "End"]);
    s.type(s.field.value.replace("A1\n\nB2", "A1 B2"), 14);
    await s.tick();
    assert.equal(s.calls.at(-1).text, "A1 B2\nline");
    assert.equal(s.calls.length, 6);
});

test("closing a prefilled field cancels an initial scan with paragraphs still queued", async t => {
    const pending = Promise.withResolvers();
    const s = session(t, "One\n\nTwo", () => pending.promise);
    await s.tick();
    assert.deepEqual(s.calls.map(c => c.text), ["One"]);
    s.editor.close();
    pending.resolve([]);
    await settle();
    assert.ok(s.calls[0].signal.aborted);
    assert.equal(s.calls.length, 1);
    assert.equal(s.view.rows, undefined);
});

test("whitespace-only fields send no initial request", async t => {
    const s = session(t, " \n\n\t");
    await s.tick();
    assert.equal(s.calls.length, 0);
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
    const s = session(t, "Intro\n\n🙂 sent sent\t", (_, text) => text.includes("sent sent") ? [issue, issue] : []);
    await s.tick();
    assert.deepEqual(s.events, []);
    assert.equal(s.field.value, "Intro\n\n🙂 sent sent\t");
    const old = s.view.rows;
    old[0].accept("sent");
    old[1].accept("other");
    assert.equal(s.field.value, "Intro\n\n🙂 sent\t");
    assert.deepEqual(s.events.map(e => [e.type, e.bubbles]), [["input", true]]);
    await s.tick();
    assert.deepEqual(s.calls.map(c => c.text), ["Intro", "🙂 sent sent\t", "🙂 sent\t"]);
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

function quillSession(t, respond = () => [], configure = q => { q.container.__quill = q; }) {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const listeners = new AbortController();
    const container = { contains: node => node === root };
    let connect;
    const root = Object.assign(new EventTarget(), {
        isConnected: true, isContentEditable: true,
        matches: selector => selector === ".ql-editor", closest: () => container,
        contains: node => node === root, focus() {},
        dispatchEvent(event) {
            if (event.type === "grammerli:quill-connect") connect({ target: this });
            return EventTarget.prototype.dispatchEvent.call(this, event);
        },
    });
    let ops = [{ insert: "Intro\n🙂" }, { insert: { image: "sample" } },
        { insert: "go", attributes: { bold: true } }, { insert: " now\n" }];
    const applied = [];
    const calls = [];
    let changed;
    let state;
    const quill = {
        root, container, getSelection: () => null, update() {},
        getContents(index) {
            if (index === undefined) return { ops };
            let start = 0;
            for (const op of ops) {
                start += typeof op.insert === "string" ? op.insert.length : 1;
                if (start > index) return { ops: [op] };
            }
            return { ops: [] };
        },
        updateContents(delta, source) { applied.push({ ops: JSON.parse(JSON.stringify(delta.ops)), source }); },
        getModule: () => ({ cutoff: () => applied.push("cutoff") }),
        on(type, fn) { assert.equal(type, "editor-change"); changed = fn; },
        off(type, fn) { assert.equal(fn, changed); changed = null; },
    };
    configure(quill);
    vm.runInNewContext(readFileSync(require.resolve("../extension/quill-bridge.js"), "utf8"), {
        document: { activeElement: root, addEventListener(type, fn) {
            if (type === "grammerli:quill-start") fn();
            if (type === "grammerli:quill-connect") connect = fn;
        } },
        window: { Quill: { find: () => null } }, CustomEvent, queueMicrotask,
    });
    const adapter = new GrammerliQuill(root, { signal: listeners.signal });
    t.after(() => listeners.abort());
    if (adapter.value === undefined) return { adapter };
    const editor = new GrammerliEditor(adapter, async (type, text) => {
        calls.push({ type, text });
        return respond(type, text);
    }, next => { state = next; });
    adapter.listen((composing, caret) => editor.input(composing, caret), () => {});
    t.after(() => editor.close());
    return {
        editor, adapter, applied, calls, get state() { return state; },
        selection(range) { changed("selection-change", range); },
        changeWord(word) {
            const length = ops.find(op => op.attributes?.bold).insert.length;
            ops = ops.map(op => op.attributes?.bold ? { ...op, insert: word } : op);
            changed("text-change", { ops: [{ retain: 9 }, { insert: word }, { delete: length }] });
        },
        async tick() { t.mock.timers.tick(300); await settle(); },
    };
}

test("Quill checks only the changed segment and fixes UTF-16 positions after emoji and embeds", async t => {
    const s = quillSession(t, (_, text) => text === "goes now"
        ? [{ start: 0, end: 4, original: "goes", replacements: ["go"] }] : []);
    await s.tick();
    assert.deepEqual(s.calls.splice(0), ["Intro", "🙂", "go now"].map(text => ({ type: "quick", text })));
    s.changeWord("goes");
    await s.tick();
    assert.deepEqual(s.calls, [{ type: "quick", text: "goes now" }]);
    s.state.rows[0].accept("go");
    assert.deepEqual(s.applied, ["cutoff", { source: "user", ops: [
        { retain: 9 }, { insert: "go", attributes: { bold: true } }, { delete: 4 },
    ] }, "cutoff"]);
});

test("Quill keeps the selection across blur and applies only checked, structurally safe edits", async t => {
    const s = quillSession(t, () => [
        { start: 2, end: 3, original: "\n", replacement: "" }, // embed
        { start: 3, end: 5, original: "go", replacement: "went" },
        { start: 6, end: 9, original: "now", replacement: "today" },
        { start: 9, end: 9, original: "", replacement: "\n" },
    ]);
    s.selection({ index: 6, length: 10 }); // includes Quill's mandatory terminal newline
    s.selection(null);
    await s.editor.rewrite();
    assert.deepEqual(s.calls, [{ type: "rewrite", text: "🙂\ngo now" }]);
    assert.deepEqual(s.state.edits.map(e => e.original), ["go", "now"]);
    s.state.apply(new Set([1]));
    assert.deepEqual(s.applied, ["cutoff", { source: "user", ops: [
        { retain: 12 }, { insert: "today" }, { delete: 3 },
    ] }, "cutoff"]);
});

test("Quill discards a pending rewrite after a host edit and undo, even with identical final text", async t => {
    const response = Promise.withResolvers();
    const s = quillSession(t, () => response.promise);
    s.selection({ index: 9, length: 2 });
    const pending = s.editor.rewrite();
    s.changeWord("gone");
    s.changeWord("go");
    response.resolve([{ start: 0, end: 2, original: "go", replacement: "went" }]);
    await pending;
    assert.equal(s.state.mode, "quick");
    assert.equal(s.state.apply, undefined);
    assert.deepEqual(s.applied, []);
});

test("Quill applies multiple accepted edits as one history entry in the original coordinates", async t => {
    const s = quillSession(t, () => [
        { start: 0, end: 2, original: "go", replacement: "went" },
        { start: 3, end: 6, original: "now", replacement: "" },
    ]);
    await s.editor.rewrite(9, 15);
    s.state.apply(new Set([0, 1]));
    assert.deepEqual(s.applied, ["cutoff", { source: "user", ops: [
        { retain: 9 }, { insert: "went", attributes: { bold: true } }, { delete: 2 },
        { retain: 1 }, { delete: 3 },
    ] }, "cutoff"]);
});

for (const prefix of ["__reactInternalInstance$", "__reactFiber$"]) {
    test("ReactQuill discovers the exact owner through " + prefix, t => {
        let neighborCalls = 0;
        const s = quillSession(t, undefined, q => {
            const owner = { editingAreaRef: { current: q.container }, getEditor: () => q };
            const neighbor = { editingAreaRef: { current: {} }, getEditor() { neighborCalls++; } };
            q.container[prefix + "renderer"] = {
                stateNode: q.container, return: { stateNode: neighbor, return: { stateNode: owner } },
            };
        });
        assert.equal(s.adapter.value, "Intro\n🙂\ngo now");
        assert.equal(neighborCalls, 0);
    });
}

test("direct Quill discovery takes precedence over the wrapper", t => {
    let wrapperCalls = 0;
    const s = quillSession(t, undefined, q => {
        q.container.quill = q;
        q.container.__reactFiber$test = {
            stateNode: { editingAreaRef: { current: q.container }, getEditor() { wrapperCalls++; } },
        };
    });
    assert.ok(s.adapter.value);
    assert.equal(wrapperCalls, 0);
});

for (const [reason, getEditor] of [
    ["throwing wrapper", () => { throw new Error("unmounted"); }],
    ["different root", q => ({ ...q, root: {} })],
    ["different container", q => ({ ...q, container: {} })],
    ["incomplete editor API", q => ({ ...q, updateContents: null })],
]) {
    test("ReactQuill rejects a lookup result: " + reason, t => {
        const s = quillSession(t, undefined, q => {
            q.container.__reactFiber$test = {
                stateNode: { editingAreaRef: { current: q.container }, getEditor: () => getEditor(q) },
            };
        });
        assert.equal(s.adapter.value, undefined);
    });
}

test("a reviewed ReactQuill edit cannot write after its root unmounts", async t => {
    const s = quillSession(t, () => [{ start: 0, end: 2, original: "go", replacement: "went" }], q => {
        q.container.__reactFiber$test = {
            stateNode: { editingAreaRef: { current: q.container }, getEditor: () => q },
        };
    });
    await s.editor.rewrite(9, 11);
    s.adapter.root.isConnected = false;
    s.state.apply(new Set([0]));
    assert.deepEqual(s.applied, []);
});
