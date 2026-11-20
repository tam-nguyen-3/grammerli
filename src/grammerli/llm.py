"""Sentence splitting + Ollama calls."""

import re
import warnings
from typing import Callable

import httpx
import ollama

with warnings.catch_warnings():  # pysbd ships regexes with invalid escapes
    warnings.simplefilter("ignore", SyntaxWarning)
    import pysbd

from grammerli.prompts import GRMR_STOP, GRMR_TEMPLATE, SYSTEM_PROMPT

DEFAULT_MODEL = "qwen2.5:7b"
_QUOTES = "\"'“”‘’`"


class LLMError(RuntimeError):
    pass


def split_sentences(text: str) -> list[str]:
    """Split into sentences such that "".join(result) == text (whitespace kept)."""
    if not text:
        return []
    spans = pysbd.Segmenter(language="en", clean=False, char_span=True).segment(text)
    cuts = sorted({0, *(s.start for s in spans if 0 < s.start < len(text))})
    return [text[i:j] for i, j in zip(cuts, cuts[1:] + [len(text)])]


def is_grmr(model: str) -> bool:
    """GRMR grammar-correction models need their own raw prompt format (see prompts.GRMR_TEMPLATE)."""
    return "grmr" in model.lower()


def _ask(sentence: str, model: str) -> str:
    if is_grmr(model):
        resp = ollama.generate(
            model=model,
            prompt=GRMR_TEMPLATE.format(text=sentence),
            raw=True,
            # Cap output so a runaway generation can't hang the CLI; corrections are about as long as the input.
            options={"temperature": 0, "stop": GRMR_STOP, "num_predict": 64 + 2 * len(sentence)},
        )
        return resp.response
    resp = ollama.chat(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": sentence},
        ],
        options={"temperature": 0},
    )
    return resp.message.content


def correct_sentence(sentence: str, model: str = DEFAULT_MODEL) -> str:
    try:
        raw = _ask(sentence, model)
    except ollama.ResponseError as e:
        if e.status_code == 404:
            raise LLMError(f"Model '{model}' not found. Run: ollama pull {model}") from e
        raise LLMError(f"Ollama error: {e.error}") from e
    except (ConnectionError, httpx.ConnectError) as e:
        raise LLMError("Can't reach Ollama. Start it with `ollama serve` or open the Ollama app.") from e

    out = raw.strip()
    # Small models sometimes wrap the answer in quotes the input didn't have.
    if len(out) >= 2 and out[0] in _QUOTES and out[-1] in _QUOTES and sentence[0] not in _QUOTES:
        out = out[1:-1].strip()
    # GRMR sometimes breaks a run-on line into several lines; don't add line breaks the input didn't have.
    if "\n" not in sentence:
        out = re.sub(r"[ \t]*\n\s*", " ", out)
    return out or sentence


def correct_text(
    text: str,
    model: str = DEFAULT_MODEL,
    on_sentence: Callable[[int, int], None] | None = None,
) -> str:
    """Correct `text` one sentence at a time, keeping the original whitespace around each sentence."""
    segments = split_sentences(text)
    out = []
    for i, seg in enumerate(segments, 1):
        if on_sentence:
            on_sentence(i, len(segments))
        core = seg.strip()
        if not core:
            out.append(seg)
            continue
        lead = seg[: len(seg) - len(seg.lstrip())]
        trail = seg[len(seg.rstrip()) :]
        out.append(lead + correct_sentence(core, model) + trail)
    return "".join(out)
