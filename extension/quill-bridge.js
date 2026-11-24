// Runs in MAIN, where the site's Quill instance lives. No extension APIs are used here.
(() => {
    if (globalThis.grammerliQuillBridge) return;
    globalThis.grammerliQuillBridge = true;
    let disconnect;

    function findEditor(root, container) {
        const ownsEditor = q => q?.root === root && q.container === container &&
            ["getContents", "getSelection", "update", "updateContents", "on", "off"].every(key => typeof q[key] === "function");
        let found;
        try { found = window.Quill?.find?.(container); } catch { /* Another version may own this editor. */ }
        const direct = [found, container.__quill, container.quill].find(ownsEditor);
        if (direct) return direct;

        // React DOM 16 and later renderers use different keys for the host fiber.
        // Follow only this container's ancestors. Other components can also expose getEditor().
        for (const key of Object.keys(container)) {
            if (!key.startsWith("__reactInternalInstance$") && !key.startsWith("__reactFiber$")) continue;
            try {
                let fiber = container[key];
                for (let depth = 0; fiber && depth < 24; depth++, fiber = fiber.return) {
                    const owner = fiber.stateNode;
                    if (owner?.editingAreaRef?.current !== container || typeof owner.getEditor !== "function") continue;
                    const quill = owner.getEditor();
                    if (ownsEditor(quill)) return quill;
                }
            } catch { /* The wrapper can be unmounted or its editor uninitialized. */ }
        }
    }

    // A newline stands for each embed, preserving its one-unit position and making it a
    // check boundary. Only Quill's terminal newline is excluded from the editable span.
    function plainText(quill) {
        const ops = quill.getContents().ops;
        const value = ops.map(op => typeof op.insert === "string" ? op.insert : "\n").join("");
        const last = ops.at(-1)?.insert;
        return typeof last === "string" && last.endsWith("\n") ? value.slice(0, -1) : value;
    }

    function inlineFormat(quill, value, edit) {
        let index = edit.start;
        if (edit.start === edit.end && index > 0 && value[index - 1] !== "\n") index--;
        if (index >= value.length || value[index] === "\n") return undefined;
        return quill.getContents(index, 1).ops[0]?.attributes;
    }

    function changes(quill, value, edits) {
        const ops = [];
        let position = 0;
        for (const edit of edits) {
            const { start, end, original, replacement } = edit;
            if (!Number.isInteger(start) || !Number.isInteger(end) || start < position || start > end ||
                end > value.length || value.slice(start, end) !== original || typeof replacement !== "string" ||
                /[\r\n]/.test(original) || /[\r\n]/.test(replacement)) return null;
            if (start > position) ops.push({ retain: start - position });
            if (replacement) ops.push({ insert: replacement, attributes: inlineFormat(quill, value, edit) });
            if (end > start) ops.push({ delete: end - start });
            position = end;
        }
        return { ops };
    }

    function connect(event) {
        const root = event.target;
        if (!root.matches?.(".ql-editor") || !root.contains(document.activeElement) || !root.isContentEditable) return;
        const container = root.closest(".ql-container");
        if (!container) return;
        disconnect?.();
        const quill = findEditor(root, container);
        if (!quill) return;
        let revision = 0;
        const send = state => root.dispatchEvent(new CustomEvent("grammerli:quill-state", {
            detail: JSON.stringify(state),
        }));
        function changed(type, change) {
            if (type === "selection-change") {
                // Blur sets the range to null. Preserve the selection for panel actions.
                if (change) send({ range: change });
            } else if (type === "text-change") {
                let caret = 0;
                for (const op of change.ops) {
                    if (typeof op.retain === "number") caret += op.retain;
                    else if (typeof op.insert === "string") caret += op.insert.length;
                    else if (op.insert || op.retain) caret++; // Embedded object or an update to one.
                }
                send({ value: plainText(quill), revision: ++revision, caret });
                // Quill finishes adjusting the native selection after the text-change event.
                queueMicrotask(() => {
                    if (disconnect === close && root.contains(document.activeElement)) {
                        const range = quill.getSelection();
                        if (range) send({ range });
                    }
                });
            }
        }
        function apply(event) {
            const batch = JSON.parse(event.detail);
            quill.update(); // Flush pending DOM edits before comparing revisions.
            if (!root.isConnected || !root.isContentEditable || revision !== batch.revision || !Array.isArray(batch.edits)) return;
            const delta = changes(quill, plainText(quill), batch.edits);
            if (!delta?.ops.length) return;
            const history = quill.getModule?.("history");
            history?.cutoff?.();
            quill.updateContents(delta, "user");
            history?.cutoff?.();
        }
        function close() {
            quill.off("editor-change", changed);
            root.removeEventListener("grammerli:quill-apply", apply);
            root.removeEventListener("grammerli:quill-close", close);
            disconnect = null;
        }
        disconnect = close;
        root.addEventListener("grammerli:quill-apply", apply);
        root.addEventListener("grammerli:quill-close", close);
        quill.on("editor-change", changed);
        const range = quill.getSelection();
        send({ value: plainText(quill), revision, range });
    }

    function stop() {
        disconnect?.();
        document.removeEventListener("grammerli:quill-connect", connect);
    }
    document.addEventListener("grammerli:quill-start", () => {
        document.addEventListener("grammerli:quill-connect", connect);
        document.addEventListener("grammerli:quill-stop", stop, { once: true });
    });
})();
