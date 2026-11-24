// Shared review logic. Offsets are UTF-16 positions in the adapter's text snapshot.
(() => {
    function paragraphs(value, separators) {
        const ranges = [];
        let start = 0;
        function add(end) {
            const text = value.slice(start, end);
            if (text.trim()) ranges.push({ start, text, issues: null });
        }
        for (const separator of value.matchAll(separators)) {
            add(separator.index);
            start = separator.index + separator[0].length;
        }
        add(value.length);
        return ranges;
    }

    function changedParagraphs(previous, next, priorRanges, caret, separators) {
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
        const ranges = paragraphs(next, separators);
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
        constructor(adapter, request, show) {
            this.adapter = adapter;
            this.request = request;
            this.show = show;
            this.value = adapter.value;
            this.revision = adapter.revision;
            this.ranges = paragraphs(this.value, adapter.separators);
            this.work = new AbortController();
            this.composing = false;
            this.closed = false;
            if (this.ranges.length) this.schedule();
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
            return !this.closed && this.work === work && this.adapter.editable
                && this.adapter.revision === this.revision && this.adapter.value === this.value;
        }

        input(composing = false, caret = this.adapter.selection.end) {
            this.invalidate();
            this.composing = composing;
            this.ranges = changedParagraphs(this.value, this.adapter.value, this.ranges, caret, this.adapter.separators);
            this.value = this.adapter.value;
            this.revision = this.adapter.revision;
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
                // Large prefilled fields can have many paragraphs. Check one at a time
                // so changing fields or typing can also cancel the remaining requests.
                for (const range of dirty) {
                    const issues = await this.request("quick", range.text, work.signal);
                    if (!this.current(work)) return;
                    if (!Array.isArray(issues) || !issues.every(issue => validSpan(range.text, issue)
                        && Array.isArray(issue.replacements) && issue.replacements.every(r => typeof r === "string"))) {
                        throw new Error("Grammerli returned an invalid suggestion.");
                    }
                    range.issues = issues.flatMap(issue => {
                        if (!issue.replacements.length) return [issue];
                        const replacements = issue.replacements.filter(replacement =>
                            this.adapter.supports({ original: issue.original, replacement }));
                        return replacements.length ? [{ ...issue, replacements }] : [];
                    });
                }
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
                    const start = range.start + issue.start;
                    const end = range.start + issue.end;
                    this.replace([{ start, end, original: issue.original, replacement }], start, end);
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

        async rewrite(start = this.adapter.selection.start, end = this.adapter.selection.end) {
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
                const applicable = edits.filter(edit => this.adapter.supports(edit));
                let message = applicable.length ? "Choose edits to apply." : "No edits suggested.";
                if (applicable.length < edits.length) message = "Edits that change line breaks or embeds were skipped.";
                this.show({
                    mode: "review", message, edits: applicable, apply: selected => {
                        if (!this.current(work) || !selected.size) return;
                        const accepted = applicable.filter((_, i) => selected.has(i)).map(edit => ({
                            ...edit, start: start + edit.start, end: start + edit.end,
                        }));
                        if (accepted.length) this.replace(accepted, start, end);
                    },
                });
            } catch (error) {
                if (this.current(work)) this.failure(error, () => this.rewrite(start, end), true);
            }
        }

        cancelReview() {
            this.invalidate();
            this.adapter.root.focus({ preventScroll: true });
            return this.check(this.work);
        }

        replace(edits, start, end) {
            const work = this.work;
            this.adapter.root.focus({ preventScroll: true });
            if (this.current(work)) this.adapter.apply(edits, start, end);
        }
    }

    globalThis.GrammerliEditor = Editor;
})();
