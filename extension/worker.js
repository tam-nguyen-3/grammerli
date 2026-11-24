const api = "http://127.0.0.1:8000";
const pending = new Map();
let savingNames = Promise.resolve();

chrome.action.onClicked.addListener(async (tab) => {
    try {
        const css = await (await fetch(chrome.runtime.getURL("panel.css"))).text();
        const [injection] = await chrome.scripting.executeScript({
            target: { tabId: tab.id },
            files: ["adapters.js", "editor.js", "panel.js", "content.js"],
        });
        const target = { tabId: tab.id, documentIds: [injection.documentId] };
        await chrome.scripting.executeScript({ target, world: "MAIN", files: ["quill-bridge.js"] });
        await chrome.scripting.executeScript({
            target,
            func: (stylesheet) => globalThis.grammerliToggle(stylesheet),
            args: [css],
        });
    } catch (error) {
        // Chrome disallows injection on its own pages and in the Web Store.
        console.warn("Could not toggle Grammerli on this page.", error.message);
    }
});

async function knownNames() {
    const { known_names = [] } = await chrome.storage.local.get("known_names");
    return known_names;
}

function remember(name) {
    // Serialize updates from separate tabs so two saves cannot lose a name.
    const save = savingNames.then(async () => {
        const names = await knownNames();
        if (!names.includes(name)) {
            await chrome.storage.local.set({ known_names: [...names, name] });
        }
    });
    savingNames = save.catch(() => {});
    return save;
}

async function handle(message, sender) {
    const { type, text, id } = message;
    const key = sender.documentId + "/" + id;
    if (type === "cancel") {
        pending.get(key)?.abort();
        return;
    }
    if (type === "remember") return remember(text);

    const controller = new AbortController();
    pending.set(key, controller);
    try {
        const quick = type === "quick";
        if (quick) await savingNames;
        const body = quick ? { text, known_names: await knownNames() } : { text };
        let response;
        try {
            response = await fetch(api + (quick ? "/check/quick" : "/rewrite"), {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body), signal: controller.signal,
            });
        } catch (error) {
            if (controller.signal.aborted) throw error;
            throw new Error("Cannot reach Grammerli. Start the local API on port 8000.");
        }
        const result = await response.json();
        if (!response.ok) {
            throw new Error(typeof result.detail === "string" ? result.detail : "Grammerli could not check this text.");
        }
        return quick ? result.issues : result.edits;
    } finally {
        pending.delete(key);
    }
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (!sender.tab || sender.frameId !== 0 || !["quick", "rewrite", "remember", "cancel"].includes(message?.type)) return;
    handle(message, sender).then(
        (data) => respond({ data: data ?? null }),
        (error) => respond({ error: error.message }),
    );
    return true;
});
