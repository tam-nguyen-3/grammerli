"""Compare original vs corrected text and turn the differences into edits."""

import difflib
import re
from dataclasses import dataclass
from typing import Iterable

# Words, single punctuation marks, and whitespace runs. Every character falls into
# exactly one of these, so "".join(tokenize(s)) == s.
_TOKEN_RE = re.compile(r"\w+|[^\w\s]|\s+")


@dataclass(frozen=True)
class Edit:
    """Replace original[start:end] (== `original`) with `replacement`."""

    start: int
    end: int
    original: str
    replacement: str


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text)


def extract_edits(original: str, corrected: str) -> list[Edit]:
    a, b = tokenize(original), tokenize(corrected)
    offsets = [0]
    for tok in a:
        offsets.append(offsets[-1] + len(tok))

    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return [
        Edit(offsets[i1], offsets[i2], "".join(a[i1:i2]), "".join(b[j1:j2]))
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]


def apply_edits(original: str, edits: Iterable[Edit]) -> str:
    text = original
    for e in sorted(edits, key=lambda e: e.start, reverse=True):
        text = text[: e.start] + e.replacement + text[e.end :]
    return text


def utf16_offsets(text: str) -> list[int]:
    """Map Python string boundaries to browser (and LanguageTool) UTF-16 offsets."""
    offsets = [0]
    for char in text:
        offsets.append(offsets[-1] + (2 if ord(char) > 0xFFFF else 1))
    return offsets
