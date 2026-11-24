(() => {
    function element(tag, text) {
        const node = document.createElement(tag);
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function button(label, action) {
        const node = element("button", label);
        node.type = "button";
        node.addEventListener("click", action);
        return node;
    }

    class Panel {
        constructor(adapter, css) {
            this.adapter = adapter;
            this.host = element("grammerli-panel");
            this.root = this.host.attachShadow({ mode: "open" });
            const sheet = new CSSStyleSheet();
            sheet.replaceSync(css);
            this.root.adoptedStyleSheets = [sheet];

            const panel = element("section");
            panel.setAttribute("aria-label", "Grammerli suggestions");
            const header = element("header");
            const name = element("strong", "Grammerli");
            this.rewrite = button("Rewrite", () => this.editor.rewrite());
            this.rewrite.title = "Rewrite selected text";
            header.append(name, this.rewrite);
            this.status = element("p");
            this.status.setAttribute("role", "status");
            this.body = element("div");
            this.footer = element("footer");
            panel.append(header, this.status, this.body, this.footer);
            this.root.append(panel);
            // Adjacent DOM placement makes the panel next in keyboard tab order.
            adapter.anchor.after(this.host);
            this.render({ mode: "quick", message: "Type to check, or select text to rewrite." });
        }

        selection() {
            const { value, selection } = this.adapter;
            this.rewrite.disabled = this.reviewing || this.editor?.composing
                || !value?.slice(selection.start, selection.end).trim();
        }

        position() {
            const rect = this.adapter.anchor.getBoundingClientRect();
            const width = document.documentElement.clientWidth;
            const height = document.documentElement.clientHeight;
            const gap = 8;
            const panelWidth = Math.min(290, width - gap * 2);
            const beside = rect.right + panelWidth + 2 * gap <= width;
            const left = beside ? rect.right + gap : Math.max(gap, Math.min(rect.left, width - panelWidth - gap));
            let top = beside ? Math.max(gap, rect.top) : rect.bottom + gap;
            if (!beside && top + this.host.offsetHeight > height && rect.top >= this.host.offsetHeight + gap) {
                top = rect.top - this.host.offsetHeight - gap;
            }
            top = Math.min(top, height - this.host.offsetHeight - gap);
            Object.assign(this.host.style, {
                left: left + "px", top: Math.max(gap, top) + "px", width: panelWidth + "px",
                visibility: !rect.width || !rect.height || rect.bottom < 0 || rect.top > height ? "hidden" : "visible",
            });
        }

        render(state) {
            const hadFocus = !!this.root.activeElement;
            this.reviewing = state.mode === "review";
            this.selection();
            this.status.textContent = state.message;
            this.body.replaceChildren();
            this.footer.replaceChildren();

            for (const row of state.rows ?? []) {
                const item = element("article");
                item.append(element("samp", row.issue.original), element("p", row.issue.message));
                const actions = element("div");
                actions.className = "actions";
                for (const choice of row.issue.replacements) {
                    const accept = button(choice || "Delete", () => row.accept(choice));
                    accept.setAttribute("aria-label", choice ? "Replace with " + choice : "Delete suggested span");
                    actions.append(accept);
                }
                if (row.issue.rule_id === "MORFOLOGIK_RULE_EN_US") {
                    actions.append(button("Remember this name", row.remember));
                }
                item.append(actions);
                this.body.append(item);
            }

            if (state.edits?.length) {
                const selected = new Set();
                const apply = button("Apply selected", () => state.apply(selected));
                apply.className = "primary";
                apply.disabled = true;
                state.edits.forEach((edit, index) => {
                    const label = element("label");
                    const checkbox = element("input");
                    checkbox.type = "checkbox";
                    checkbox.addEventListener("change", () => {
                        if (checkbox.checked) selected.add(index);
                        else selected.delete(index);
                        apply.disabled = !selected.size;
                    });
                    const change = element("span");
                    if (edit.original) change.append(element("del", edit.original));
                    if (edit.original && edit.replacement) change.append(" → ");
                    if (edit.replacement) change.append(element("ins", edit.replacement));
                    checkbox.setAttribute("aria-label", edit.original
                        ? (edit.replacement ? "Replace " + edit.original + " with " + edit.replacement : "Delete " + edit.original)
                        : "Insert " + edit.replacement);
                    label.append(checkbox, change);
                    this.body.append(label);
                });
                this.footer.append(apply);
            }
            if (state.retry) this.footer.append(button("Retry", state.retry));
            if (this.reviewing) {
                this.footer.append(button(state.edits?.length === 0 ? "Done" : "Cancel", () => this.editor.cancelReview()));
            }
            if (hadFocus && (!this.root.activeElement || this.root.activeElement.disabled)) {
                const next = this.body.querySelector("input, button") ?? this.footer.querySelector("button:enabled");
                (next ?? this.adapter.root).focus({ preventScroll: true });
            }
            this.position();
        }
    }

    globalThis.GrammerliPanel = Panel;
})();
