"""Evaluate grammerli on the BEA-2019 dev set (W&I+LOCNESS) with ERRANT.

Usage:
    uv sync --group eval
    uv run python scripts/eval_bea.py --sample 300                 # quick run, ~5-10 min
    uv run python scripts/eval_bea.py                              # full dev set (4,384 sentences)
    uv run python scripts/eval_bea.py -m llama3.2:3b --sample 300  # compare a model on the same sample
    uv run python scripts/eval_bea.py --engine languagetool --sample 300   # needs LanguageTool on port 8081
    uv sync --group eval --group gector
    uv run python scripts/eval_bea.py --engine gector --keep-confidence 0.3 --min-error-prob 0.6 --sample 300

Get the data (free for non-commercial use, no form):
    https://www.cl.cam.ac.uk/research/nl/bea2019st/data/wi+locness_v2.1.bea19.tar.gz
    -> wi+locness/m2/ABCN.dev.gold.bea19.m2   (A/B/C = learner CEFR levels, N = native)

Pipeline per sentence: the M2 source is spaCy-tokenized ("I do n't know ."), so it is
detokenized into normal text, sent to the model with the same prompt the CLI uses,
and the output is re-tokenized by ERRANT. ERRANT then extracts and classifies the edits,
and errant_compare scores them against the gold edits (span-based correction F0.5,
the BEA-2019 metric).

Outputs go to eval_runs/<model>_<n>/ and progress is saved after every sentence,
so re-running the same command resumes where it stopped.
"""

import argparse
import json
import random
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent


# ---------- M2 parsing ----------

def read_m2(path: Path) -> list[tuple[str, list[str]]]:
    """Return [(tokenized source sentence, [raw 'A ...' lines])] in file order."""
    blocks = []
    for block in path.read_text(encoding="utf-8").strip().split("\n\n"):
        lines = block.strip().split("\n")
        if not lines or not lines[0].startswith("S "):
            continue
        blocks.append((lines[0][2:], lines[1:]))
    return blocks


# ---------- detokenization ----------

_CONTRACTIONS = re.compile(r" (n't|'s|'re|'ve|'ll|'d|'m|'S|'RE|'VE|'LL|'D|'M|N'T)\b")
_NO_SPACE_BEFORE = re.compile(r" ([.,!?;:%)\]}…])")
_NO_SPACE_AFTER = re.compile(r"([(\[{$£#]) ")


def detokenize(tokens: str) -> str:
    """Undo spaCy-style tokenization well enough to give the model natural text."""
    s = _CONTRACTIONS.sub(r"\1", tokens)
    s = _NO_SPACE_BEFORE.sub(r"\1", s)
    s = _NO_SPACE_AFTER.sub(r"\1", s)
    s = re.sub(r" ([-/]) ", r"\1", s) if re.search(r"\w [-/] \w", s) else s
    # Straight double quotes come in pairs: attach the opening one to the next word
    # and the closing one to the previous word.
    out, opening = [], True
    for part in re.split(r'( ?" ?)', s):
        if part.strip() == '"':
            # Keep a space before an opening quote / after a closing one only if
            # the source had one there (e.g. 'words:"You' stays glued).
            if opening:
                out.append((" " if part.startswith(" ") and out and out[-1] else "") + '"')
            else:
                out.append('"' + (" " if part.endswith(" ") else ""))
            opening = not opening
        else:
            out.append(part)
    s = "".join(out)
    s = re.sub(r'"\s+([.,!?;:])', r'"\1', s)
    return re.sub(r"\s{2,}", " ", s).strip()


# ---------- run ----------

def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile: the smallest value with at least q% of the values at or below it."""
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * q // 100) - 1)]


def run(
    m2_path: Path,
    out_dir: Path,
    correct: Callable[[str], str],
    sample: int | None = None,
    seed: int = 0,
    cats: int = 2,
) -> str:
    import errant  # imported here so `--help` works without the eval deps

    blocks = read_m2(m2_path)
    idx = list(range(len(blocks)))
    if sample and sample < len(blocks):
        idx = sorted(random.Random(seed).sample(idx, sample))

    out_dir.mkdir(parents=True, exist_ok=True)
    hyp_path = out_dir / "hyp.jsonl"
    done: dict[int, dict] = {}
    if hyp_path.exists():
        for line in hyp_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                done[r["i"]] = r
    todo = [i for i in idx if i not in done]
    print(f"{len(idx)} sentences from {m2_path.name}; {len(done)} already done, {len(todo)} to go", file=sys.stderr)

    t0 = time.time()
    with hyp_path.open("a", encoding="utf-8") as f:
        for k, i in enumerate(todo, 1):
            src = detokenize(blocks[i][0])
            s = time.time()
            hyp = correct(src) if src else src
            r = {"i": i, "src": src, "hyp": hyp, "secs": round(time.time() - s, 3)}
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            done[i] = r
            if k % 25 == 0 or k == len(todo):
                rate = (time.time() - t0) / k
                print(f"  {k}/{len(todo)}  {rate:.2f}s/sent  ~{rate * (len(todo) - k) / 60:.0f} min left", file=sys.stderr)

    # ERRANT: orig = gold tokenization, cor = model output re-tokenized by spaCy.
    print("Extracting edits with ERRANT…", file=sys.stderr)
    annotator = errant.load("en")
    ref_lines, hyp_lines, changed = [], [], 0
    for i in idx:
        src_tok, gold = blocks[i]
        ref_lines.append("\n".join([f"S {src_tok}", *gold]) + "\n")
        orig = annotator.parse(src_tok)
        # M2 is line-based, so a newline in the output would corrupt hyp.m2.
        cor = annotator.parse(" ".join(done[i]["hyp"].split()), tokenise=True)
        edits = annotator.annotate(orig, cor)
        changed += bool(edits)
        a_lines = [e.to_m2() for e in edits] or ["A -1 -1|||noop|||-NONE-|||REQUIRED|||-NONE-|||0"]
        hyp_lines.append("\n".join([f"S {src_tok}", *a_lines]) + "\n")
    (out_dir / "ref.m2").write_text("\n".join(ref_lines), encoding="utf-8")
    (out_dir / "hyp.m2").write_text("\n".join(hyp_lines), encoding="utf-8")

    compare = Path(sys.executable).with_name("errant_compare")
    cmd = [str(compare), "-hyp", str(out_dir / "hyp.m2"), "-ref", str(out_dir / "ref.m2")]
    overall = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    by_type = subprocess.run(cmd + ["-cat", str(cats)], capture_output=True, text=True, check=True).stdout

    secs = [done[i]["secs"] for i in idx]
    report = (
        f"m2: {m2_path.name}   sentences: {len(idx)}   changed by model: {changed}\n"
        f"model time: {sum(secs) / 60:.1f} min total, {sum(secs) / len(secs):.2f} s/sentence\n"
        f"latency per sentence: p50 {percentile(secs, 50):.3f} s, p95 {percentile(secs, 95):.3f} s\n"
        f"{overall}\n{by_type}"
    )
    (out_dir / "report.txt").write_text(report, encoding="utf-8")
    return report


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--m2", type=Path, default=ROOT / "data/wi+locness/m2/ABCN.dev.gold.bea19.m2")
    p.add_argument("-m", "--model", default=None, help="Ollama model (default: grammerli's default)")
    p.add_argument("--engine", default="ollama", choices=["ollama", "languagetool", "gector", "languagetool+gector"],
                   help="what corrects the text; 'languagetool+gector' runs GECToR on LanguageTool's output")
    p.add_argument("--gector-model", default="gotutiyan/gector-roberta-base-5k", help="Hugging Face id of a GECToR model")
    p.add_argument("--keep-confidence", type=float, default=0.0, help="GECToR: bias added to the KEEP tag")
    p.add_argument("--min-error-prob", type=float, default=0.0, help="GECToR: skip sentences below this error probability")
    p.add_argument("--device", default="cpu", choices=["cpu", "mps"], help="GECToR: torch device")
    p.add_argument("--sample", type=int, default=None, help="random subset size (default: all)")
    p.add_argument("--seed", type=int, default=0, help="sampling seed; keep it fixed to compare models")
    p.add_argument("--cat", type=int, default=2, choices=[1, 2, 3],
                   help="error-type breakdown: 1 = M/R/U, 2 = POS type (VERB, PREP…), 3 = full (R:VERB:TENSE…)")
    p.add_argument("--out", type=Path, default=None, help="output dir (default: eval_runs/<engine or model>_<n>)")
    a = p.parse_args()

    if not a.m2.exists():
        sys.exit(f"Can't find {a.m2}. Download and extract the data (see --help) or pass --m2.")

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import eval_engines
    from grammerli.languagetool import LanguageToolError
    from grammerli.llm import DEFAULT_MODEL, LLMError

    def gector() -> tuple[str, Callable[[str], str]]:
        name = f"{a.gector_model.split('/')[-1]}_k{a.keep_confidence:g}_e{a.min_error_prob:g}_{a.device}"
        return name, eval_engines.gector_engine(a.gector_model, a.keep_confidence, a.min_error_prob, a.device)

    try:
        if a.engine == "ollama":
            model = a.model or DEFAULT_MODEL
            name, correct = model.replace(":", "-").replace("/", "-"), eval_engines.ollama_engine(model)
        elif a.engine == "languagetool":
            name, correct = "languagetool", eval_engines.languagetool_engine()
        elif a.engine == "gector":
            name, correct = gector()
        else:
            name, second = gector()
            name, correct = "languagetool+" + name, eval_engines.chain(eval_engines.languagetool_engine(), second)
    except (FileNotFoundError, ImportError) as e:
        sys.exit(f"{e}\nGECToR needs: uv sync --group eval --group gector")

    n = a.sample or "all"
    out = a.out or ROOT / "eval_runs" / f"{name}_{a.m2.name.split('.')[0]}_{n}_s{a.seed}"
    try:
        report = run(a.m2, out, correct, a.sample, a.seed, a.cat)
    except (LLMError, LanguageToolError) as e:
        sys.exit(str(e))
    print(report)
    print(f"Saved to {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
