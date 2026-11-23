// Loaded in the extension's isolated world. Each session owns exactly one textarea.
(() => {
    function paragraphs(value) {
        const ranges = [];
        let start = 0;
        function add(end) {
            const text = value.slice(start, end);
            if (text.trim()) ranges.push({ start, text, issues: null });
        }
        for (const separator of value.matchAll(/\n\s*\n/g)) {
            add(separator.index);
            start = separator.index + separator[0].length;
        }
        add(value.length);
        return ranges;
    }

    function changedParagraphs(previous, next, priorRanges, caret) {
        // Live input normally leaves the caret at the end of the changed span.
        // Use that boundary to disambiguate identical neighboring paragraphs.
        let left = 0;
        let end = next.length;
        const delta = next.length - previous.length;
        if (caret >= 0 && caret - delta >= 0 && previous.slice(caret - delta) === next.slice(caret)) {
            end = caret;
        }
        while (left < end && left < end - delta && previous[left] === next[left]) left++;
        while (end > left && end - delta > left && previous[end - delta - 1] === next[end - 1]) end--;

        const previousAt = new Map(priorRanges.map(range => [range.start, range]));
        const ranges = paragraphs(next);
        for (const range of ranges) {
            const before = range.start + range.text.length <= left;
            if (!before && range.start < end) continue;
            const old = previousAt.get(before ? range.start : range.start - delta);
            if (old?.text === range.text) range.issues = old.issues;
        }
        return ranges;
    }

    function validSpan(text, edit) {
        return Number.isInteger(edit.start) && Number.isInteger(edit.end)
            && edit.start >= 0 && edit.end >= edit.start && edit.end <= text.length
            && text.slice(edit.start, edit.end) === edit.original;
    }

    class Editor {
        constructor(field, request, show) {
            this.field = field;
            this.request = request;
            this.show = show;
            this.value = field.value;
            this.ranges = paragraphs(this.value);
            // Activation alone does not submit existing text.
            for (const range of this.ranges) range.issues = [];
            this.work = new AbortController();
            this.composing = false;
            this.closed = false;
        }

        invalidate() {
            // Controller identity is the revision, even after an edit followed by undo.
            clearTimeout(this.timer);
            this.work.abort();
            this.work = new AbortController();
        }

        close() {
            this.closed = true;
            this.invalidate();
        }

        current(work) {
            return !this.closed && this.work === work && this.field.isConnected
                && !this.field.matches(":disabled, [readonly]") && this.field.value === this.value;
        }

        input(composing = false) {
            this.invalidate();
            this.composing = composing;
            this.ranges = changedParagraphs(this.value, this.field.value, this.ranges, this.field.selectionEnd);
            this.value = this.field.value;
            this.show({ mode: "quick", message: "" });
            if (!composing) this.schedule();
        }

        schedule() {
            const work = this.work;
            this.timer = setTimeout(() => this.check(work), 300);
        }

        async check(work) {
            if (!this.current(work)) return;
            const dirty = this.ranges.filter(range => range.issues === null);
            if (dirty.length) this.show({ mode: "quick", message: "Checking…" });
            try {
                await Promise.all(dirty.map(async range => {
                    const issues = await this.request("quick", range.text, work.signal);
                    if (!this.current(work)) return;
                    if (!Array.isArray(issues) || !issues.every(issue => validSpan(range.text, issue)
                        && Array.isArray(issue.replacements) && issue.replacements.every(r => typeof r === "string"))) {
                        throw new Error("Grammerli returned an invalid suggestion.");
                    }
                    range.issues = issues;
                }));
            } catch (error) {
                if (this.current(work)) {
                    this.invalidate();
                    this.failure(error, () => this.check(this.work));
                }
                return;
            }
            if (!this.current(work)) return;
            const rows = this.ranges.flatMap(range => range.issues.map(issue => ({
                issue,
                accept: replacement => {
                    if (!this.current(work) || !validSpan(range.text, issue)) return;
                    range.issues = null;
                    this.replace(range.start + issue.start, range.start + issue.end, replacement);
                },
                remember: () => this.remember(work, issue.original),
            })));
            this.show({ mode: "quick", rows, message: rows.length ? "" : "No suggestions." });
        }

        failure(error, retry, reviewing = false) {
            const work = this.work;
            this.show({
                mode: reviewing ? "review" : "quick", message: error.message,
                retry: () => { if (this.current(work)) return retry(); },
            });
        }

        async remember(previousWork, name) {
            if (!this.current(previousWork)) return;
            this.invalidate();
            const work = this.work;
            // Keep these checks pending even if typing supersedes the save response.
            for (const range of this.ranges) {
                if (range.issues?.some(issue => issue.original === name)) range.issues = null;
            }
            this.show({ mode: "quick", message: "Saving name…" });
            try {
                await this.request("remember", name, work.signal);
            } catch (error) {
                if (this.current(work)) this.failure(error, () => this.remember(this.work, name));
                return;
            }
            await this.check(work);
        }

        async rewrite(start = this.field.selectionStart, end = this.field.selectionEnd) {
            if (!this.current(this.work) || this.composing) return;
            const text = this.value.slice(start, end);
            if (!text.trim()) return;
            this.invalidate();
            const work = this.work;
            this.show({ mode: "review", message: "Rewriting selection…" });
            try {
                const edits = await this.request("rewrite", text, work.signal);
                if (!this.current(work)) return;
                if (!Array.isArray(edits) || !edits.every((edit, i) => validSpan(text, edit)
                    && typeof edit.replacement === "string" && (!i || edits[i - 1].end <= edit.start))) {
                    throw new Error("Grammerli returned an invalid rewrite.");
                }
                this.show({
                    mode: "review", message: edits.length ? "Choose edits to apply." : "No edits suggested.",
                    edits, apply: selected => {
                        if (!this.current(work) || !selected.size) return;
                        let result = text;
                        for (let i = edits.length - 1; i >= 0; i--) {
                            if (!selected.has(i)) continue;
                            const edit = edits[i];
                            if (!validSpan(this.field.value.slice(start, end), edit)) return;
                            result = result.slice(0, edit.start) + edit.replacement + result.slice(edit.end);
                        }
                        this.replace(start, end, result);
                    },
                });
            } catch (error) {
                if (this.current(work)) this.failure(error, () => this.rewrite(start, end), true);
            }
        }

        cancelReview() {
            this.invalidate();
            this.field.focus({ preventScroll: true });
            return this.check(this.work);
        }

        replace(start, end, replacement) {
            const work = this.work;
            this.field.focus({ preventScroll: true });
            if (!this.current(work)) return;
            this.field.setRangeText(replacement, start, end, "preserve");
            this.field.dispatchEvent(new InputEvent("input", {
                bubbles: true, composed: true, inputType: "insertReplacementText", data: replacement,
            }));
        }
    }

    globalThis.GrammerliEditor = Editor;
})();
