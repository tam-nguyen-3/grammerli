"""Evaluation regression tests; optional real scorer tests use RUN_M2_INTEGRATION=1."""

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("evaluation", SCRIPTS / "eval.py")
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


@pytest.fixture
def tokenizer(monkeypatch):
    pytest.importorskip("nltk")
    from nltk.tokenize.punkt import PunktSentenceTokenizer

    # Unit fixtures need no downloaded tokenizer data. The full-data check uses the pinned model.
    monkeypatch.setattr(evaluation, "sentence_tokenizer", lambda: PunktSentenceTokenizer())


@pytest.fixture
def corpus(tmp_path):
    path = tmp_path / "gold.m2"
    path.write_text("S She go home .\nA 1 2|||SVA|||goes|||REQUIRED|||-NONE-|||0\n"
                    "A 1 2|||SVA|||went|||REQUIRED|||-NONE-|||1\n\n"
                    "S He is happy .\nA -1 -1|||noop|||-NONE-|||REQUIRED|||-NONE-|||0\n\n")
    return path


def manifest():
    return {"dataset": "conll2014", "ids": [0, 1], "engine": {"engine": "identity"}}


def test_m2_preserves_both_annotators_and_noop(corpus):
    blocks = evaluation.read_m2(corpus)
    assert len(blocks) == 2
    assert blocks[0][1][0].endswith("|||0")
    assert blocks[0][1][1].endswith("|||1")
    assert "noop" in blocks[1][1][0]


@pytest.mark.parametrize("text", ["", "garbage", "S ", "S A .\nA 8 9|||X|||x|||REQUIRED|||-NONE-|||0"])
def test_malformed_m2_fails(tmp_path, text):
    path = tmp_path / "bad.m2"
    path.write_text(text)
    with pytest.raises(ValueError):
        evaluation.read_m2(path)


def test_sampling_is_fixed_and_sorted():
    assert evaluation.sample_ids(100, 10, 7) == evaluation.sample_ids(100, 10, 7)
    assert evaluation.sample_ids(100, 10, 7) != evaluation.sample_ids(100, 10, 8)
    assert evaluation.sample_ids(2, 30, 0) == [0, 1]
    with pytest.raises(ValueError):
        evaluation.sample_ids(10, 0, 0)


@pytest.mark.usefixtures("tokenizer")
@pytest.mark.parametrize("source,raw,token_output,expected", [
    ("I 'm late .", "I'm late.", False, "I 'm late ."),
    ("I 'm late .", "I 'm late .", True, "I 'm late ."),
    ("I 'm late .", "I 'm early .", True, "I 'm early ."),
    ('She say , " I ca n\'t . "', 'She says, "I can\'t."', False, 'She says , " I ca n\'t . "'),
    ("She go .", "She goes.\nReally!", False, "She goes . Really !"),
    ("🙂 She go .", "🙂 She goes.", False, "🙂 She goes ."),
    ("I like apples .", "I like red apples.", False, "I like red apples ."),
    ("I like red apples .", "I like apples.", False, "I like apples ."),
])
def test_scoring_tokens(source, raw, token_output, expected):
    assert evaluation.scoring_tokens(source, raw, token_output) == expected


@pytest.mark.usefixtures("tokenizer")
def test_identity_preserves_noncanonical_source_tokens():
    source = "odd-token / spacing ."
    assert evaluation.scoring_tokens(source, evaluation.detokenize(source)) == source


def test_resume_rejects_different_manifest_and_legacy_cache(tmp_path):
    out = tmp_path / "run"
    evaluation.prepare_run(out, manifest())
    evaluation.prepare_run(out, manifest())
    with pytest.raises(ValueError, match="differs"):
        evaluation.prepare_run(out, dict(manifest(), ids=[1]))
    other = tmp_path / "legacy"
    other.mkdir()
    (other / "hyp.jsonl").write_text("")
    with pytest.raises(ValueError, match="without a manifest"):
        evaluation.prepare_run(other, manifest())


@pytest.mark.usefixtures("tokenizer")
def test_resume_only_generates_missing_and_warms_once(tmp_path, corpus):
    blocks = evaluation.read_m2(corpus)
    out = tmp_path / "run"
    evaluation.prepare_run(out, manifest())
    row = {"i": 0, "src": "She go home.", "hyp": "She goes home.", "secs": 0.1}
    (out / "hyp.jsonl").write_text(json.dumps(row) + "\n")
    calls = []
    def factory(_):
        def correct(text):
            calls.append(text)
            return text
        return correct
    rows = evaluation.load_predictions(out, blocks, manifest())
    rows = evaluation.collect(out, blocks, manifest(), rows, factory)
    assert len(calls) == 2  # warm-up + only the missing sentence
    assert calls[-1] == "He is happy."
    assert rows[0] == row
    assert len(evaluation.load_predictions(out, blocks, manifest())) == 2
    evaluation.collect(out, blocks, manifest(), rows, lambda _: pytest.fail("loaded completed engine"))


@pytest.mark.usefixtures("tokenizer")
def test_truncated_cache_tail_is_repaired(tmp_path, corpus):
    row = {"i": 0, "src": "She go home.", "hyp": "She goes home.", "secs": 0.1}
    complete = json.dumps(row) + "\n"
    (tmp_path / "hyp.jsonl").write_text(complete + '{"i":')
    rows = evaluation.load_predictions(tmp_path, evaluation.read_m2(corpus), manifest())
    assert rows == {0: row}
    assert (tmp_path / "hyp.jsonl").read_text() == complete


@pytest.mark.usefixtures("tokenizer")
def test_duplicate_and_invalid_source_cache_rejected(tmp_path, corpus):
    row = {"i": 0, "src": "She go home.", "hyp": "She goes home.", "secs": 0.1}
    (tmp_path / "hyp.jsonl").write_text((json.dumps(row) + "\n") * 2)
    with pytest.raises(ValueError, match="duplicate"):
        evaluation.load_predictions(tmp_path, evaluation.read_m2(corpus), manifest())
    row["src"] = "different input"
    (tmp_path / "hyp.jsonl").write_text(json.dumps(row) + "\n")
    with pytest.raises(ValueError, match="mismatched"):
        evaluation.load_predictions(tmp_path, evaluation.read_m2(corpus), manifest())


def test_scorer_uses_isolated_container(monkeypatch, tmp_path):
    calls = []
    def run(command, **kwargs):
        calls.append((command, kwargs))
        return type("Result", (), {"stdout": "Precision : 0.8\nRecall : 0.8\nF_0.5 : 0.8\n"})()
    monkeypatch.setattr(evaluation.subprocess, "run", run)
    output = evaluation.docker_score("sha256:example", tmp_path / "hyp", tmp_path / "gold")
    assert evaluation.parse_scores(output) == {"precision": 0.8, "recall": 0.8, "f0.5": 0.8}
    command, kwargs = calls[0]
    assert command[command.index("--network") + 1] == "none"
    assert "--read-only" in command
    assert sum("readonly" in part for part in command) == 2
    assert kwargs["check"] is True


@pytest.mark.usefixtures("tokenizer")
def test_score_saved_predictions_preserves_refs(monkeypatch, tmp_path, corpus):
    blocks = evaluation.read_m2(corpus)
    config = dict(manifest(), scorer={"metric": "M2 F0.5", "image_id": "image"})
    rows = {i: {"i": i, "src": evaluation.detokenize(s), "hyp": evaluation.detokenize(s), "secs": 0.1}
            for i, (s, _) in enumerate(blocks)}
    monkeypatch.setattr(evaluation, "docker_score", lambda *args: "Precision : 1\nRecall : 0\nF_0.5 : 0\n")
    result = evaluation.score(tmp_path, blocks, config, rows)
    assert result["changed"] == 0
    assert result["sentences"] == 2
    assert (tmp_path / "hyp.txt").read_text().splitlines() == [b[0] for b in blocks]
    assert evaluation.read_m2(tmp_path / "ref.m2") == blocks
    with pytest.raises(ValueError, match="incomplete"):
        evaluation.score(tmp_path, blocks, config, {0: rows[0]})


@pytest.mark.skipif(os.environ.get("RUN_M2_INTEGRATION") != "1", reason="requires explicitly prepared Docker scorer")
def test_official_scorer_example_and_gold(tmp_path):
    scorer = evaluation.scorer_identity("conll2014")
    image = scorer["image_id"]
    example = evaluation.ASSETS / "m2scorer/example"
    result = evaluation.parse_scores(evaluation.docker_score(image, example / "system", example / "source_gold"))
    assert result == {"precision": 0.8, "recall": 0.8, "f0.5": 0.8}
    gold = tmp_path / "gold.m2"
    hyp = tmp_path / "hyp.txt"
    gold.write_text("S She go .\nA 1 2|||SVA|||goes|||REQUIRED|||-NONE-|||0\n\n"
                    "S I like apple .\nA 2 2|||ArtOrDet|||an|||REQUIRED|||-NONE-|||0\n\n"
                    "S We we left .\nA 1 2|||R|||\u002dNONE-|||REQUIRED|||-NONE-|||0\n\n")
    hyp.write_text("She goes .\nI like an apple .\nWe left .\n")
    assert evaluation.parse_scores(evaluation.docker_score(image, hyp, gold)) == {"precision": 1, "recall": 1, "f0.5": 1}


@pytest.mark.usefixtures("tokenizer")
def test_changed_output_retains_unusual_unchanged_source_boundaries():
    source = "By doing this ,they may be able to save some live ."
    raw = "By doing this,they may be able to save some lives."
    assert evaluation.scoring_tokens(source, raw) == "By doing this ,they may be able to save some lives ."


@pytest.mark.usefixtures("tokenizer")
def test_score_only_does_not_contact_engines(monkeypatch, tmp_path, corpus):
    scorer = {"metric": "M2 F0.5", "image_id": "image"}
    config = dict(manifest(), scorer=scorer, m2=str(corpus),
                  dataset_sha256=evaluation.sha256(corpus), pipeline=evaluation.pipeline_identity(), tokenizer={})
    out = tmp_path / "run"
    evaluation.prepare_run(out, config)
    blocks = evaluation.read_m2(corpus)
    evaluation.collect(out, blocks, config, {}, lambda _: lambda text: text)
    monkeypatch.setattr(evaluation, "scorer_identity", lambda _: scorer)
    monkeypatch.setattr(evaluation, "tokenizer_identity", lambda _: {})
    monkeypatch.setattr(evaluation, "engine_identity", lambda _: pytest.fail("contacted engine"))
    monkeypatch.setattr(evaluation, "make_engine", lambda _: pytest.fail("loaded engine"))
    monkeypatch.setattr(evaluation, "docker_score", lambda *args: "Precision : 1\nRecall : 0\nF_0.5 : 0\n")
    monkeypatch.setattr(sys, "argv", ["eval.py", "--dataset", "conll2014", "--score-only", "--out", str(out)])
    evaluation.main()
    assert json.loads((out / "report.json").read_text())["sentences"] == 2
    corpus.write_text(corpus.read_text().replace("She", "They"))
    with pytest.raises(SystemExit, match="checksum"):
        evaluation.main()


def test_docker_failure_precedes_engine_loading(monkeypatch):
    monkeypatch.setattr(evaluation, "tokenizer_identity", lambda _: {})
    def missing(_):
        raise ValueError("Start Docker")
    monkeypatch.setattr(evaluation, "scorer_identity", missing)
    monkeypatch.setattr(evaluation, "engine_identity", lambda _: pytest.fail("contacted engine"))
    monkeypatch.setattr(sys, "argv", ["eval.py", "--dataset", "conll2014"])
    with pytest.raises(SystemExit, match="Start Docker"):
        evaluation.main()


@pytest.mark.usefixtures("tokenizer")
@pytest.mark.parametrize("source,raw,expected", [
    ("This is family-related .", "This is family - related .", "This is family-related ."),
    ("Inform his/her relatives .", "Inform his / her relatives .", "Inform his/her relatives ."),
    ("More family-related dilemma .", "More family - related dilemmas .", "More family-related dilemmas ."),
    ("It affect his/her relative .", "It affects his / her relatives .", "It affects his/her relatives ."),
])
def test_gector_input_tokenization_does_not_create_edits(source, raw, expected):
    pytest.importorskip("spacy")
    assert evaluation.scoring_tokens(source, raw, token_output=True) == expected
