"""Local US English checks using LanguageTool's HTTP API."""

import re

import httpx
from pydantic import BaseModel

from grammerli.edits import utf16_offsets

CHECK_URL = "http://127.0.0.1:8081/v2/check"
_QUICK_CATEGORIES = {"TYPOS", "GRAMMAR", "PUNCTUATION", "CASING"}
# LanguageTool puts both of these common errors in its broader MISC category.
_QUICK_RULES = {"ENGLISH_WORD_REPEAT_RULE", "EN_A_VS_AN"}


class LanguageToolError(RuntimeError):
    pass


class Issue(BaseModel):
    start: int
    end: int
    original: str
    message: str
    rule_id: str
    category: str
    replacements: list[str]


async def quick_check(client: httpx.AsyncClient, text: str, known_names: list[str]) -> list[Issue]:
    if not text.strip():
        return []

    try:
        response = await client.post(CHECK_URL, data={"text": text, "language": "en-US"})
        response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise LanguageToolError("Local LanguageTool timed out.") from exc
    except httpx.HTTPError as exc:
        raise LanguageToolError("LanguageTool request failed. Check the local server on port 8081.") from exc

    # LT returns Java String indices. Only complete code points can be sliced in Python.
    boundaries = {offset: i for i, offset in enumerate(utf16_offsets(text))}
    names = [
        match.span()
        for name in set(known_names) if name.strip()
        for match in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text)
    ]
    issues = []
    try:
        for match in response.json()["matches"]:
            rule = match["rule"]
            rule_id = rule["id"]
            category = rule["category"]["id"]
            if rule.get("issueType") == "style" or (category not in _QUICK_CATEGORIES and rule_id not in _QUICK_RULES):
                continue
            start = match["offset"]
            end = start + match["length"]
            if end < start:
                raise ValueError("Negative match length")
            first, last = boundaries[start], boundaries[end]
            if rule_id == "MORFOLOGIK_RULE_EN_US" and any(a <= first and last <= b for a, b in names):
                continue
            issues.append(Issue(
                start=start, end=end, original=text[first:last], message=match["message"],
                rule_id=rule_id, category=category, replacements=[r["value"] for r in match["replacements"]],
            ))
    except (KeyError, TypeError, ValueError) as exc:
        raise LanguageToolError("Local LanguageTool returned an invalid match response.") from exc
    return issues
