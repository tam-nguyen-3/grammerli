(() => {
    if (globalThis.grammerliToggle) return;

    async function request(type, text, signal) {
        signal.throwIfAborted();
        const id = ++sequence;
        const cancel = () => chrome.runtime.sendMessage({ type: "cancel", id }).catch(() => {});
        signal.addEventListener("abort", cancel, { once: true });
        try {
            const response = await chrome.runtime.sendMessage({ type, text, id });
            if (response.error) throw new Error(response.error);
            return response.data;
        } finally {
            signal.removeEventListener("abort", cancel);
        }
    }

    let sequence = 0;
    let enabled;
    globalThis.grammerliToggle = (css) => {
        if (enabled) {
            enabled.abort();
            enabled = null;
            return;
        }

        enabled = new AbortController();
        const signal = enabled.signal;
        document.dispatchEvent(new Event("grammerli:quill-start"));
        let detach;
        let field;
        function attach(target) {
            const next = target instanceof HTMLTextAreaElement ? target : target?.closest?.(".ql-editor");
            if (!next || next === field) return;
            const listeners = new AbortController();
            const options = { signal: listeners.signal };
            let adapter;
            if (next instanceof HTMLTextAreaElement) {
                adapter = new GrammerliTextarea(next);
                if (!adapter.editable) return;
                detach?.();
            } else {
                if (!next.isContentEditable || !next.closest(".ql-container")) return;
                detach?.();
                adapter = new GrammerliQuill(next, options);
            }
            field = next;
            const panel = new GrammerliPanel(adapter, css);
            let editor;
            if (adapter.value === undefined) {
                panel.render({ mode: "quick", message: "Grammerli can’t access this Quill editor." });
            } else {
                editor = new GrammerliEditor(adapter, request, state => panel.render(state));
                panel.editor = editor;
                adapter.listen((composing, caret) => editor.input(composing || editor.composing, caret),
                    () => panel.selection(), options);
                field.addEventListener("compositionstart", () => editor.input(true), options);
                field.addEventListener("compositionend", () => editor.input(false), options);
            }
            panel.root.addEventListener("keydown", event => {
                if (event.key === "Escape" && panel.reviewing) {
                    event.preventDefault();
                    editor.cancelReview();
                }
            }, options);
            const reposition = () => panel.position();
            window.addEventListener("resize", reposition, options);
            document.addEventListener("scroll", reposition, { ...options, capture: true, passive: true });
            const resize = new ResizeObserver(reposition);
            resize.observe(adapter.anchor);
            resize.observe(panel.host);
            const observer = new MutationObserver(() => {
                if (!adapter.editable || !panel.host.isConnected) detach();
                else reposition();
            });
            observer.observe(document.documentElement, {
                subtree: true, childList: true, attributes: true, attributeFilter: ["readonly", "disabled", "contenteditable"],
            });
            detach = () => {
                editor?.close();
                listeners.abort();
                observer.disconnect();
                resize.disconnect();
                panel.host.remove();
                field = null;
                detach = null;
            };
        }
        document.addEventListener("focusin", event => attach(event.target), { capture: true, signal });
        signal.addEventListener("abort", () => {
            detach?.();
            document.dispatchEvent(new Event("grammerli:quill-stop"));
        }, { once: true });
        window.addEventListener("pagehide", () => {
            enabled.abort();
            enabled = null;
        }, { once: true, signal });
        attach(document.activeElement);
    };
})();
