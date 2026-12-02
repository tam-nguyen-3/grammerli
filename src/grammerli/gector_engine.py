"""GECToR prediction and source-aligned browser suggestions."""

from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path
from threading import Lock

from grammerli.edits import utf16_offsets
from grammerli.languagetool import Issue

VERB_VOCAB = Path(__file__).resolve().parents[2] / "data/gector/verb-form-vocab.txt"
VERB_VOCAB_URL = "https://github.com/grammarly/gector/raw/master/data/verb-form-vocab.txt"
GECTOR_MODEL = "gotutiyan/gector-roberta-base-5k"


def load_predictor(model_id=GECTOR_MODEL, keep_confidence=0.3, min_error_prob=0.6,
                   device="cpu", revision=None) -> Callable[[str], str]:
    if not VERB_VOCAB.exists():
        raise FileNotFoundError(f"Missing {VERB_VOCAB}. Download it from {VERB_VOCAB_URL}")

    from gector import GECToR, load_verb_dict, predict
    from transformers import AutoTokenizer

    model = GECToR.from_pretrained(model_id, revision=revision).eval().to(device)
    tokenizer = AutoTokenizer.from_pretrained(model_id, revision=revision)
    encode, decode = load_verb_dict(str(VERB_VOCAB))

    def predict_tokens(tokens: str) -> str:
        return predict(
            model, tokenizer, [tokens], encode, decode,
            keep_confidence=keep_confidence, min_error_prob=min_error_prob, batch_size=1,
        )[0]

    return predict_tokens


def separator(left: str, right: str) -> str:
    if right.startswith(("'", "’")) or right in {".", ",", "!", "?", ":", ";", ")", "]", "n't"}:
        return ""
    return "" if left in {"(", "["} else " "


def sentence_issues(tokens, prediction: str, text: str, offsets: list[int]) -> list[Issue]:
    source = [t.text for t in tokens]
    target = prediction.split()
    issues = []
    for op, a, b, c, d in SequenceMatcher(None, source, target, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        start = tokens[a].idx if a < len(tokens) else tokens[-1].idx + len(source[-1])
        end = tokens[b - 1].idx + len(source[b - 1]) if b > a else start
        words = target[c:d]
        replacement = "".join((separator(words[i - 1], w) if i else "") + w for i, w in enumerate(words))
        if op == "insert":
            if a == len(tokens):
                replacement = separator(source[-1], words[0]) + replacement
            elif a and not separator(source[a - 1], words[0]):
                start = end = tokens[a - 1].idx + len(source[a - 1])
            else:
                if a and tokens[a - 1].idx + len(source[a - 1]) == start:
                    replacement = separator(source[a - 1], words[0]) + replacement
                replacement += separator(words[-1], source[a])
        elif op == "delete":
            left_gap = text[tokens[a - 1].idx + len(source[a - 1]):start] if a else ""
            right_gap = text[end:tokens[b].idx] if b < len(tokens) else ""
            needs_separator = a > 0 and b < len(tokens) and separator(source[a - 1], source[b]) == " "
            # Keep the only gap between tokens that would otherwise run together.
            if left_gap == " " and (right_gap or not needs_separator):
                start -= 1
            elif right_gap == " " and (left_gap or not needs_separator):
                end += 1
        issues.append(Issue(start=offsets[start], end=offsets[end], original=text[start:end],
                            replacements=[replacement], message="Suggested grammar correction.",
                            rule_id="GECTOR", category="GRAMMAR"))
    return issues


class GectorChecker:
    def __init__(self):
        self.lock = Lock()
        self.predict = None
        self.nlp = None

    def check(self, text: str) -> list[Issue]:
        if not text.strip():
            return []
        with self.lock:
            if self.predict is None:
                import spacy

                self.nlp = spacy.blank("en")
                self.nlp.add_pipe("sentencizer")
                self.predict = load_predictor()
            issues = []
            offsets = utf16_offsets(text)
            pos = 0
            for line in text.splitlines(keepends=True):
                line_offsets = utf16_offsets(line)
                for sentence in self.nlp(line).sents:
                    tokens = [t for t in sentence if not t.is_space]
                    if tokens:
                        prediction = self.predict(" ".join(t.text for t in tokens))
                        for issue in sentence_issues(tokens, prediction, line, line_offsets):
                            issue.start += offsets[pos]
                            issue.end += offsets[pos]
                            issues.append(issue)
                pos += len(line)
            return issues
