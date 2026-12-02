"""Evaluate engines on BEA-2019 (ERRANT) or CoNLL-2014 (official M2).

Setup CoNLL explicitly: uv run --group eval python scripts/setup_conll2014.py
Use --score-only --out RUN to score saved predictions without loading an engine.
The legacy eval_bea.py command and its caches remain supported independently.
"""

import argparse
import hashlib
from difflib import SequenceMatcher
from functools import lru_cache
import importlib.metadata
import json
import math
import random
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import eval_bea
import eval_engines
from setup_conll2014 import ASSETS, sha256

ROOT = Path(__file__).resolve().parent.parent
DEFAULTS = {
    "bea2019": ROOT / "data/wi+locness/m2/ABCN.dev.gold.bea19.m2",
    "conll2014": ASSETS / "conll14st-test-data/noalt/official-2014.combined.m2",
}
M2_ARGS = ["--beta", "0.5", "--max_unchanged_words", "2"]


def fingerprint(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def versions(*names: str) -> dict[str, str]:
    return {name: importlib.metadata.version(name) for name in names}


def pipeline_identity() -> dict[str, str]:
    paths = [Path(__file__), ROOT / "scripts/eval_engines.py", ROOT / "scripts/eval_bea.py",
             ROOT / "src/grammerli/llm.py", ROOT / "src/grammerli/languagetool.py",
             ROOT / "src/grammerli/prompts.py"]
    return {path.name: sha256(path) for path in paths}


def read_m2(path: Path) -> list[tuple[str, list[str]]]:
    """Keep annotation sets and source tokens intact, including noop records."""
    blocks = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8").strip()):
        lines = block.splitlines()
        if not lines or not lines[0].startswith("S "):
            raise ValueError("Invalid M2 sentence block")
        source, annotations = lines[0][2:], lines[1:]
        if not source.strip():
            raise ValueError("Empty source sentence")
        for line in annotations:
            fields = line.split("|||")
            if not line.startswith("A ") or len(fields) != 6:
                raise ValueError("Invalid M2 annotation: " + line)
            start, end = map(int, fields[0][2:].split())
            if (start, end) != (-1, -1) and not 0 <= start <= end <= len(source.split()):
                raise ValueError("M2 annotation outside source: " + line)
        blocks.append((source, annotations))
    return blocks


def sample_ids(count: int, sample: int | None, seed: int) -> list[int]:
    if sample is not None and sample <= 0:
        raise ValueError("--sample must be positive")
    return sorted(random.Random(seed).sample(range(count), sample)) if sample and sample < count else list(range(count))


def detokenize(tokens: str) -> str:
    from nltk.tokenize.treebank import TreebankWordDetokenizer

    return TreebankWordDetokenizer().detokenize(tokens.split())


@lru_cache(maxsize=1)
def sentence_tokenizer():
    from nltk.tokenize.punkt import PunktSentenceTokenizer, load_punkt_params

    directory = ASSETS / "nltk_data/tokenizers/punkt_tab/english"
    if not directory.exists():
        raise ValueError("Missing English tokenizer data; run scripts/setup_conll2014.py")
    return PunktSentenceTokenizer(load_punkt_params(directory))


def tokenizer_identity(dataset: str) -> dict:
    if dataset == "bea2019":
        return versions("spacy")
    sentence_tokenizer()
    directory = ASSETS / "nltk_data/tokenizers/punkt_tab/english"
    return {**versions("nltk"), "punkt": {p.name: sha256(p) for p in sorted(directory.iterdir()) if p.is_file()}}


def tokenize(text: str) -> str:
    from nltk.tokenize.treebank import TreebankWordTokenizer

    tokenizer = TreebankWordTokenizer()
    tokens = [token for sentence in sentence_tokenizer().tokenize(" ".join(text.split()))
              for token in tokenizer.tokenize(sentence)]
    # CoNLL uses literal double quotes, not Treebank's opening/closing quote tokens.
    return " ".join('"' if token in ("``", "''") else token for token in tokens)


@lru_cache(maxsize=1)
def gector_tokenizer():
    import spacy

    return spacy.blank("en")


def scoring_tokens(source: str, raw: str, token_output: bool = False) -> str:
    text = detokenize(raw) if token_output else " ".join(raw.split())
    original_text = detokenize(source)
    if text == original_text:
        return source
    original = source.split()
    baseline_text = original_text
    if token_output:
        # Compare against the same spaCy -> token text adapter used by GECToR.
        # Its unchanged 'family - related' and 'his / her' are not model edits.
        baseline_text = detokenize(" ".join(t.text for t in gector_tokenizer()(original_text) if not t.is_space))
    baseline = tokenize(baseline_text).split()
    hypothesis = tokenize(text).split()
    # Preserve unusual gold token boundaries in regions the engine left unchanged.
    # Otherwise an unrelated correction could turn e.g. ',they' into a false edit.
    matches = SequenceMatcher(None, baseline, hypothesis, autojunk=False).get_matching_blocks()
    repairs = []
    for tag, a, b, c, d in SequenceMatcher(None, original, baseline, autojunk=False).get_opcodes():
        if tag == "equal" or c == d:
            continue
        for match in matches:
            if match.a <= c and d <= match.a + match.size:
                start = match.b + c - match.a
                repairs.append((start, start + d - c, original[a:b]))
                break
    for start, end, tokens in sorted(repairs, reverse=True):
        hypothesis[start:end] = tokens
    return " ".join(hypothesis)


def docker_score(image: str, hyp: Path, gold: Path) -> str:
    command = ["docker", "run", "--rm", "--network", "none", "--read-only",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "--mount", f"type=bind,source={hyp.resolve()},target=/input/hyp.txt,readonly",
               "--mount", f"type=bind,source={gold.resolve()},target=/input/ref.m2,readonly",
               image, *M2_ARGS, "/input/hyp.txt", "/input/ref.m2"]
    return subprocess.run(command, check=True, capture_output=True, text=True, timeout=1800).stdout


def scorer_identity(dataset: str) -> dict:
    if dataset == "bea2019":
        return {"metric": "ERRANT F0.5", **versions("errant", "spacy", "en-core-web-sm")}
    manifest_path = ASSETS / "assets.json"
    if not manifest_path.exists():
        raise ValueError("Run uv run --group eval python scripts/setup_conll2014.py first")
    assets = json.loads(manifest_path.read_text())
    if sha256(ASSETS / "scorer.tar.gz") != assets["archives"]["scorer"]["sha256"]:
        raise ValueError("Scorer archive checksum mismatch; restore the recorded assets")
    try:
        subprocess.run(["docker", "info"], check=True, capture_output=True, timeout=30)
        subprocess.run(["docker", "image", "inspect", assets["image_id"]],
                       check=True, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Start Docker and run scripts/setup_conll2014.py before evaluation") from exc
    return {"metric": "M2 F0.5", "version": "3.2", "image_id": assets["image_id"],
            "base_image": assets["base_image"], "archive_sha256": assets["archives"]["scorer"]["sha256"],
            "arguments": M2_ARGS}


def engine_identity(args: argparse.Namespace) -> dict:
    import httpx

    result = {"engine": args.engine}
    if "gector" in args.engine:
        from huggingface_hub import hf_hub_download

        config = Path(hf_hub_download(args.gector_model, "config.json"))
        result.update(model=args.gector_model, revision=config.parent.name, device=args.device,
                      keep_confidence=args.keep_confidence, min_error_prob=args.min_error_prob,
                      verb_vocab_sha256=sha256(eval_engines.VERB_VOCAB),
                      packages=versions("gector", "torch", "transformers", "spacy"))
    if "languagetool" in args.engine:
        from grammerli.languagetool import CHECK_URL

        response = httpx.post(CHECK_URL, data={"text": "A correct sentence.", "language": "en-US"},
                              timeout=30, trust_env=False)
        response.raise_for_status()
        result.update(languagetool=response.json()["software"], language="en-US", replacement="first")
    if args.engine == "ollama":
        import ollama
        from grammerli import prompts
        from grammerli.llm import NUM_CTX

        entry = next((m for m in ollama.list().models if m.model == args.model), None)
        if entry is None:
            raise ValueError("Model not installed; run ollama pull " + args.model)
        result.update(model=args.model, digest=entry.digest, num_ctx=NUM_CTX, temperature=0,
                      prompt_sha256=fingerprint([prompts.SYSTEM_PROMPT, prompts.GRMR_TEMPLATE, prompts.GRMR_STOP]),
                      packages=versions("ollama"))
    return result


def make_engine(config: dict) -> Callable[[str], str]:
    name = config["engine"]
    if name == "identity":
        return lambda text: text
    if name == "ollama":
        return eval_engines.ollama_engine(config["model"])
    if name == "languagetool":
        return eval_engines.languagetool_engine()
    gector = eval_engines.gector_engine(config["model"], config["keep_confidence"],
                                      config["min_error_prob"], config["device"],
                                      revision=config["revision"], warmup=False)
    return eval_engines.chain(eval_engines.languagetool_engine(), gector) if name == "languagetool+gector" else gector


def prepare_run(out: Path, manifest: dict) -> None:
    path = out / "manifest.json"
    if path.exists():
        if json.loads(path.read_text()) != manifest:
            raise ValueError("Run configuration differs from manifest; choose a new --out directory")
    else:
        if out.exists() and any(out.iterdir()):
            raise ValueError("Refusing a nonempty output directory without a manifest")
        out.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def load_predictions(out: Path, blocks: list, manifest: dict) -> dict[int, dict]:
    path = out / "hyp.jsonl"
    if not path.exists():
        return {}
    rows = {}
    ids = set(manifest["ids"])
    to_text = detokenize if manifest["dataset"] == "conll2014" else eval_bea.detokenize
    data = path.read_bytes()
    for line in data.splitlines(keepends=True):
        # A killed process may leave an incomplete final write. Repair only that suffix.
        try:
            row = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            if not line.endswith(b"\n") and data.endswith(line):
                with path.open("r+b") as handle:
                    handle.truncate(len(data) - len(line))
                break
            raise ValueError("Corrupt prediction cache: " + str(path))
        i = row["i"]
        if i not in ids or i in rows or row["src"] != to_text(blocks[i][0]):
            raise ValueError("Prediction cache has mismatched or duplicate sentence IDs")
        if not isinstance(row["hyp"], str) or not math.isfinite(row["secs"]) or row["secs"] < 0:
            raise ValueError("Invalid cached prediction")
        rows[i] = row
    if data and not data.endswith(b"\n") and rows and len(rows) == len(data.splitlines()):
        with path.open("ab") as handle:
            handle.write(b"\n")
    return rows


def collect(out: Path, blocks: list, manifest: dict, rows: dict, factory: Callable) -> dict:
    remaining = [i for i in manifest["ids"] if i not in rows]
    if not remaining:
        return rows
    correct = factory(manifest["engine"])
    correct("This is a correct warm-up sentence.")
    to_text = detokenize if manifest["dataset"] == "conll2014" else eval_bea.detokenize
    with (out / "hyp.jsonl").open("a", encoding="utf-8") as handle:
        for k, i in enumerate(remaining, 1):
            source = to_text(blocks[i][0])
            started = time.perf_counter()
            hypothesis = correct(source)
            elapsed = time.perf_counter() - started
            if not isinstance(hypothesis, str):
                raise ValueError("Engine returned a non-string prediction")
            row = {"i": i, "src": source, "hyp": hypothesis, "secs": elapsed}
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            rows[i] = row
            if k % 25 == 0 or k == len(remaining):
                print(f"{k}/{len(remaining)} new predictions ({len(rows)}/{len(manifest['ids'])} total)", file=sys.stderr)
    return rows


def parse_scores(output: str) -> dict[str, float]:
    patterns = {"precision": r"Precision\s*:\s*([\d.]+)",
                "recall": r"Recall\s*:\s*([\d.]+)", "f0.5": r"F_0[.]5\s*:\s*([\d.]+)"}
    scores = {}
    for key, pattern in patterns.items():
        match = re.search(pattern, output)
        if not match:
            raise ValueError("Unrecognized official scorer output: " + output)
        scores[key] = float(match[1])
    return scores


def score(out: Path, blocks: list, manifest: dict, rows: dict) -> dict:
    ids = manifest["ids"]
    if set(rows) != set(ids):
        raise ValueError("Predictions incomplete; resume inference before --score-only")
    started = time.perf_counter()
    if manifest["dataset"] == "bea2019":
        report = eval_bea.run(Path(manifest["m2"]), out, lambda _: (_ for _ in ()).throw(RuntimeError("Missing prediction")),
                               manifest["sample"], manifest["seed"], manifest["cat"])
        # ERRANT's overall row follows its TP/FP/FN/P/R/F header.
        match = re.search(r"(?m)^\s*\d+\s+\d+\s+\d+\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*$", report)
        if not match:
            raise ValueError("Unrecognized ERRANT report")
        scores = dict(zip(["precision", "recall", "f0.5"], map(float, match.groups())))
        changed = sum(rows[i]["hyp"] != rows[i]["src"] for i in ids)
        raw_report = report
    else:
        token_output = "gector" in manifest["engine"]["engine"]
        hypotheses = [scoring_tokens(blocks[i][0], rows[i]["hyp"], token_output) for i in ids]
        (out / "hyp.txt").write_text("\n".join(hypotheses) + "\n", encoding="utf-8")
        (out / "ref.m2").write_text("\n\n".join("\n".join(["S " + blocks[i][0], *blocks[i][1]]) for i in ids) + "\n\n", encoding="utf-8")
        raw_report = docker_score(manifest["scorer"]["image_id"], out / "hyp.txt", out / "ref.m2")
        scores = parse_scores(raw_report)
        changed = sum(hyp != blocks[i][0] for i, hyp in zip(ids, hypotheses))
    elapsed = time.perf_counter() - started
    times = [rows[i]["secs"] for i in ids]
    result = {"dataset": manifest["dataset"], "metric": manifest["scorer"]["metric"],
              "sentences": len(ids), "changed": changed, **scores,
              "inference_seconds": sum(times), "mean_seconds": sum(times) / len(times),
              "p50_seconds": eval_bea.percentile(times, 50), "p95_seconds": eval_bea.percentile(times, 95),
              "scoring_seconds": elapsed, "manifest_sha256": fingerprint(manifest)}
    (out / "scorer.txt").write_text(raw_report)
    (out / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    (out / "report.txt").write_text(f"{result['dataset']} — {result['metric']}\n" +
                                    "\n".join(f"{key}: {value}" for key, value in result.items()) + "\n\n" + raw_report)
    return result


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset", required=True, choices=DEFAULTS)
    p.add_argument("--m2", type=Path)
    p.add_argument("--engine", default="ollama", choices=["identity", "ollama", "languagetool", "gector", "languagetool+gector"])
    p.add_argument("-m", "--model", default="qwen2.5:7b")
    p.add_argument("--gector-model", default=eval_engines.GECTOR_MODEL)
    p.add_argument("--keep-confidence", type=float, default=0.0)
    p.add_argument("--min-error-prob", type=float, default=0.0)
    p.add_argument("--device", choices=["cpu", "mps"], default="cpu")
    p.add_argument("--sample", type=int)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--cat", type=int, choices=[1, 2, 3], default=2, help="BEA ERRANT categories only")
    p.add_argument("--out", type=Path)
    p.add_argument("--score-only", action="store_true", help="Use the stored run configuration; do not contact engines")
    return p


def main() -> None:
    args = parser().parse_args()
    try:
        tokenizer_identity(args.dataset)
        scorer = scorer_identity(args.dataset)  # Check before loading or contacting engines.
        if args.score_only:
            if args.out is None:
                raise ValueError("--score-only requires --out")
            out = args.out
            manifest = json.loads((out / "manifest.json").read_text())
            if manifest["dataset"] != args.dataset or manifest["scorer"] != scorer or manifest["pipeline"] != pipeline_identity():
                raise ValueError("Dataset, scorer, or pipeline differs from the saved run")
            if args.m2 and args.m2.resolve() != Path(manifest["m2"]):
                raise ValueError("--m2 differs from the saved run")
            if sha256(Path(manifest["m2"])) != manifest["dataset_sha256"]:
                raise ValueError("Dataset checksum differs from the saved run")
        else:
            m2 = (args.m2 or DEFAULTS[args.dataset]).resolve()
            blocks = read_m2(m2)
            ids = sample_ids(len(blocks), args.sample, args.seed)
            engine = engine_identity(args)
            manifest = {"schema": 1, "dataset": args.dataset, "m2": str(m2), "dataset_sha256": sha256(m2),
                        "ids": ids, "sample": args.sample, "seed": args.seed, "cat": args.cat,
                        "engine": engine, "scorer": scorer, "pipeline": pipeline_identity(),
                        "tokenizer": tokenizer_identity(args.dataset)}
            out = args.out or ROOT / "eval_runs" / f"{args.dataset}_{args.engine}_{len(ids)}_{fingerprint(manifest)[:12]}"
            prepare_run(out, manifest)
        blocks = read_m2(Path(manifest["m2"]))
        current_tokenizer = tokenizer_identity(args.dataset)
        if manifest["tokenizer"] != current_tokenizer:
            raise ValueError("Tokenizer differs from the saved run")
        rows = load_predictions(out, blocks, manifest)
        if not args.score_only:
            rows = collect(out, blocks, manifest, rows, make_engine)
        print(json.dumps(score(out, blocks, manifest, rows), indent=2))
        print("Saved to " + str(out), file=sys.stderr)
    except (OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
