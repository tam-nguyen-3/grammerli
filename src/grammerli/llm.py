"""Paragraph splitting + Ollama calls."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Callable

import httpx
import ollama

from grammerli.prompts import GRMR_STOP, GRMR_TEMPLATE, REWRITE_PROMPT, SYSTEM_PROMPT

DEFAULT_MODEL = "qwen2.5:7b"
# Fixed (not per-call) so Ollama doesn't reload the model between paragraphs; big enough that long paragraphs
# aren't silently truncated by Ollama's smaller default context.
NUM_CTX = 8192
_QUOTES = "\"'“”‘’`"


class LLMError(RuntimeError):
    pass


def split_paragraphs(text: str) -> list[str]:
    """Split on blank lines such that "".join(result) == text; separators are their own whitespace-only items."""
    return [p for p in re.split(r"(\n\s*\n)", text) if p]


def is_grmr(model: str) -> bool:
    """GRMR grammar-correction models need their own raw prompt format (see prompts.GRMR_TEMPLATE)."""
    return "grmr" in model.lower()


def _ask(text: str, model: str) -> str:
    if is_grmr(model):
        resp = ollama.generate(
            model=model,
            prompt=GRMR_TEMPLATE.format(text=text),
            raw=True,
            # Cap output so a runaway generation can't hang the CLI; corrections are about as long as the input.
            options={"temperature": 0, "stop": GRMR_STOP, "num_predict": 64 + 2 * len(text), "num_ctx": NUM_CTX},
        )
        return resp.response
    resp = ollama.chat(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        options={"temperature": 0, "num_ctx": NUM_CTX},
    )
    return resp.message.content


@contextmanager
def _ollama_errors(model: str | None = None) -> Iterator[None]:
    try:
        yield
    except ollama.ResponseError as e:
        if e.status_code == 404 and model is not None:
            raise LLMError(f"Model '{model}' not found. Run: ollama pull {model}") from e
        raise LLMError(f"Ollama error: {e.error}") from e
    except (ConnectionError, httpx.TransportError) as e:
        raise LLMError("Can't reach Ollama. Start it with `ollama serve` or open the Ollama app.") from e


def list_models() -> list[str]:
    with _ollama_errors():
        return sorted(entry.model for entry in ollama.list().models if entry.model)


def correct_paragraph(text: str, model: str = DEFAULT_MODEL) -> str:
    with _ollama_errors(model):
        raw = _ask(text, model)

    return _clean_output(text, raw)


def _clean_output(text: str, raw: str) -> str:
    out = raw.strip()
    # Small models sometimes wrap the answer in quotes the input didn't have.
    if len(out) >= 2 and out[0] in _QUOTES and out[-1] in _QUOTES and text[0] not in _QUOTES:
        out = out[1:-1].strip()
    # GRMR sometimes breaks a run-on line into several lines; don't add line breaks the input didn't have.
    if "\n" not in text:
        out = re.sub(r"[ \t]*\n\s*", " ", out)
    return out or text


def correct_text(
    text: str,
    model: str = DEFAULT_MODEL,
    on_paragraph: Callable[[int, int], None] | None = None,
) -> str:
    """Correct `text` one paragraph at a time, keeping the original whitespace around each paragraph."""
    return _map_paragraphs(text, lambda core: correct_paragraph(core, model), on_paragraph)


def rewrite_text(text: str, model: str = DEFAULT_MODEL) -> str:
    """Rewrite each paragraph for clarity while preserving the original separators."""
    if not text.strip():
        return text
    with ollama.Client(timeout=60.0) as client, _ollama_errors(model):
        def rewrite(core: str) -> str:
            response = client.chat(
                model=model,
                messages=[
                    {"role": "system", "content": REWRITE_PROMPT},
                    {"role": "user", "content": core},
                ],
                options={"temperature": 0, "num_ctx": NUM_CTX},
            )
            return _clean_output(core, response.message.content or "")

        return _map_paragraphs(text, rewrite)


def _map_paragraphs(
    text: str,
    transform: Callable[[str], str],
    on_paragraph: Callable[[int, int], None] | None = None,
) -> str:
    segments = split_paragraphs(text)
    todo = sum(1 for s in segments if s.strip())
    out = []
    i = 0
    for seg in segments:
        core = seg.strip()
        if not core:
            out.append(seg)
            continue
        i += 1
        if on_paragraph:
            on_paragraph(i, todo)
        lead = seg[: len(seg) - len(seg.lstrip())]
        trail = seg[len(seg.rstrip()) :]
        out.append(lead + transform(core) + trail)
    return "".join(out)
