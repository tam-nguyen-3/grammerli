"""Correctors for scripts/eval_bea.py. Each factory returns a `text -> corrected text` function.

Eval-only for now: GECToR here takes one sentence and returns space-separated tokens, which is fine
for ERRANT (it re-tokenizes the output) but not for showing edits in an editor.
"""

import asyncio
import contextlib
import io
from collections.abc import Callable, Iterable
from grammerli.gector_engine import GECTOR_MODEL, VERB_VOCAB, load_predictor

from grammerli.edits import Edit, apply_edits, utf16_offsets
from grammerli.languagetool import Issue

Corrector = Callable[[str], str]

def ollama_engine(model: str) -> Corrector:
    from grammerli.llm import correct_paragraph

    return lambda text: correct_paragraph(text, model)


def apply_issues(text: str, issues: Iterable[Issue]) -> str:
    """Accept the first replacement of every issue, as a user clicking the top suggestion would.

    Issues without a replacement are skipped, and so is an issue overlapping one already accepted.
    """
    index = {offset: i for i, offset in enumerate(utf16_offsets(text))}
    edits: list[Edit] = []
    for issue in sorted(issues, key=lambda issue: issue.start):
        if not issue.replacements:
            continue
        start, end = index[issue.start], index[issue.end]
        if edits and start < edits[-1].end:
            continue
        edits.append(Edit(start, end, text[start:end], issue.replacements[0]))
    return apply_edits(text, edits)


def languagetool_engine() -> Corrector:
    import httpx

    from grammerli.languagetool import quick_check

    # One loop and one client for the whole run, like the API's lifespan client.
    loop = asyncio.new_event_loop()
    client = httpx.AsyncClient(timeout=5.0, trust_env=False)

    def correct(text: str) -> str:
        return apply_issues(text, loop.run_until_complete(quick_check(client, text, [])))

    return correct


def gector_engine(
    model_id: str = GECTOR_MODEL,
    keep_confidence: float = 0.0,
    min_error_prob: float = 0.0,
    device: str = "cpu",
    *,
    revision: str | None = None,
    warmup: bool = True,
) -> Corrector:
    import spacy

    predict_tokens = load_predictor(model_id, keep_confidence, min_error_prob, device, revision)
    # GECToR is trained on spaCy-style tokens ("do n't", "school ."), split on single spaces.
    nlp = spacy.blank("en")

    def correct(text: str) -> str:
        tokens = [token.text for token in nlp(text) if not token.is_space]
        if not tokens:
            return text
        # predict() prints a progress line per iteration.
        with contextlib.redirect_stdout(io.StringIO()):
            return predict_tokens(" ".join(tokens))

    if warmup:
        correct("Warm up so the first timed sentence does not pay for lazy initialisation .")
    return correct


def chain(*correctors: Corrector) -> Corrector:
    """Feed each corrector's output to the next, left to right."""

    def correct(text: str) -> str:
        for corrector in correctors:
            text = corrector(text)
        return text

    return correct
