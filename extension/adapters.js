// Runs in the isolated world. Only the Quill adapter exchanges events with the page.
(() => {
    class TextareaAdapter {
        constructor(root) {
            this.root = this.anchor = root;
            this.separators = /\n\s*\n/g;
        }

        get editable() { return this.root.isConnected && !this.root.matches(":disabled, [readonly]"); }
        get value() { return this.root.value; }
        get selection() { return { start: this.root.selectionStart, end: this.root.selectionEnd }; }
        supports() { return true; }

        listen(input, selection, options) {
            this.root.addEventListener("input", event => input(event.isComposing), options);
            this.root.addEventListener("selectionchange", selection, options);
            this.root.addEventListener("select", selection, options);
        }

        apply(edits, start, end) {
            let result = this.value.slice(start, end);
            for (const edit of edits.toReversed()) {
                result = result.slice(0, edit.start - start) + edit.replacement + result.slice(edit.end - start);
            }
            this.root.setRangeText(result, start, end, "preserve");
            this.root.dispatchEvent(new InputEvent("input", {
                bubbles: true, composed: true, inputType: "insertReplacementText", data: result,
            }));
        }
    }

    class QuillAdapter {
        constructor(root, options) {
            this.root = root;
            this.anchor = root.closest(".ql-container");
            this.separators = /\n/g;
            this.selection = { start: 0, end: 0 };
            root.addEventListener("grammerli:quill-state", event => {
                const state = JSON.parse(event.detail);
                if (typeof state.value === "string") {
                    this.value = state.value;
                    this.revision = state.revision;
                    this.selection = { start: 0, end: 0 };
                    this.onInput?.(false, state.caret);
                }
                if (state.range) {
                    this.selection = { start: state.range.index, end: state.range.index + state.range.length };
                    this.onSelection?.();
                }
            }, options);
            root.dispatchEvent(new Event("grammerli:quill-connect", { bubbles: true }));
            options.signal.addEventListener("abort", () => root.dispatchEvent(new Event("grammerli:quill-close")),
                { once: true });
        }

        get editable() { return this.root.isConnected && this.root.isContentEditable && this.anchor.contains(this.root); }
        supports(edit) { return !/[\r\n]/.test(edit.original) && !/[\r\n]/.test(edit.replacement); }

        listen(input, selection) {
            this.onInput = input;
            this.onSelection = selection;
        }

        apply(edits) {
            this.root.dispatchEvent(new CustomEvent("grammerli:quill-apply", {
                detail: JSON.stringify({ revision: this.revision, edits }),
            }));
        }
    }

    globalThis.GrammerliTextarea = TextareaAdapter;
    globalThis.GrammerliQuill = QuillAdapter;
})();
