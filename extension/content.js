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

    function editable(field) {
        return field instanceof HTMLTextAreaElement && field.isConnected && !field.matches(":disabled, [readonly]");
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
        let detach;
        let field;
        function attach(next) {
            if (!editable(next) || next === field) return;
            detach?.();
            field = next;
            const listeners = new AbortController();
            const options = { signal: listeners.signal };
            const panel = new GrammerliPanel(field, css);
            const editor = new GrammerliEditor(field, request, state => panel.render(state));
            panel.editor = editor;
            field.addEventListener("input", event => editor.input(event.isComposing || editor.composing), options);
            field.addEventListener("compositionstart", () => editor.input(true), options);
            field.addEventListener("compositionend", () => editor.input(false), options);
            field.addEventListener("selectionchange", () => panel.selection(), options);
            field.addEventListener("select", () => panel.selection(), options);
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
            resize.observe(field);
            resize.observe(panel.host);
            const observer = new MutationObserver(() => {
                if (!editable(field) || !panel.host.isConnected) detach();
                else reposition();
            });
            observer.observe(document.documentElement, {
                subtree: true, childList: true, attributes: true, attributeFilter: ["readonly", "disabled"],
            });
            detach = () => {
                editor.close();
                listeners.abort();
                observer.disconnect();
                resize.disconnect();
                panel.host.remove();
                field = null;
                detach = null;
            };
        }
        document.addEventListener("focusin", event => attach(event.target), { capture: true, signal });
        signal.addEventListener("abort", () => detach?.(), { once: true });
        window.addEventListener("pagehide", () => {
            enabled.abort();
            enabled = null;
        }, { once: true, signal });
        attach(document.activeElement);
    };
})();
