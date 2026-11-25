"""The eval helpers that need no model, LanguageTool server or eval dependencies."""

import importlib.util
import sys
from pathlib import Path

import pytest

from grammerli.languagetool import Issue

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


engines = _load("eval_engines")
eval_bea = _load("eval_bea")


def issue(text, original, *replacements, nth=0, utf16_shift=0):
    start = -1
    for _ in range(nth + 1):
        start = text.index(original, start + 1)
    return Issue(start=start + utf16_shift, end=start + utf16_shift + len(original), original=original,
                 message="", rule_id="R", category="GRAMMAR", replacements=list(replacements))


def test_apply_issues_takes_the_first_replacement():
    text = "She go to a apple."
    out = engines.apply_issues(text, [issue(text, "a", "an", "the", nth=0), issue(text, "go", "goes", "went")])
    assert out == "She goes to an apple."


def test_apply_issues_empty_replacement_deletes():
    text = "We sent sent it."
    assert engines.apply_issues(text, [issue(text, "sent sent", "sent")]) == "We sent it."
    assert engines.apply_issues(text, [issue(text, " sent", "")]) == "We sent it."


def test_apply_issues_skips_issues_without_a_replacement():
    text = "Qynhvex wrote."
    assert engines.apply_issues(text, [issue(text, "Qynhvex")]) == text


def test_apply_issues_skips_an_overlapping_issue():
    text = "He have went home."
    out = engines.apply_issues(text, [issue(text, "have went", "has gone"), issue(text, "went", "gone")])
    assert out == "He has gone home."


def test_apply_issues_reads_offsets_as_utf16():
    text = "🙂 She go home."
    # The emoji is one Python character but two UTF-16 code units, which is what LanguageTool counts.
    assert engines.apply_issues(text, [issue(text, "go", "goes", utf16_shift=1)]) == "🙂 She goes home."


def test_chain_runs_left_to_right():
    correct = engines.chain(lambda s: s + "a", lambda s: s + "b")
    assert correct("x") == "xab"


@pytest.mark.parametrize("q, expected", [(50, 2), (95, 4), (100, 4), (1, 1)])
def test_percentile_is_nearest_rank(q, expected):
    assert eval_bea.percentile([4, 1, 3, 2], q) == expected


def test_percentile_of_twenty_values():
    values = [i / 10 for i in range(1, 21)]
    assert eval_bea.percentile(values, 50) == 1.0
    assert eval_bea.percentile(values, 95) == 1.9
