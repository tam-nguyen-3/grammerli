# grammerli

Local grammar correction in the terminal. A small Ollama model corrects your text one paragraph at a time. grammerli then shows the edits as an inline diff and lets you accept all of them or review each one.

## Setup

```bash
# Ollama (https://ollama.com) must be installed and running
ollama pull qwen2.5:7b        # default model (~4.7 GB)
ollama pull llama3.2:3b       # optional, smaller model to compare (~2 GB)
ollama pull hf.co/qingy2024/GRMR-V3-G4B-GGUF:Q8_0   # optional, 4B model fine-tuned for grammar correction (~4.1 GB)

uv sync
```

## Usage

```bash
uv run grammerli "She go to school yesterday and buyed a apple."
echo "Their going too the park." | uv run grammerli --yes
uv run grammerli -f notes.txt -w            # review, then write accepted edits back
uv run grammerli -m llama3.2:3b "..."       # try another model
uv run grammerli -m hf.co/qingy2024/GRMR-V3-G4B-GGUF:Q8_0 "..."
```

Any model whose name contains `grmr` gets its own trained prompt format (`<start_of_turn>text … <start_of_turn>corrected`), sent as a raw prompt with no system prompt. GRMR was fine-tuned without one, and Ollama's GGUF import gives it a generic Gemma template, which makes its corrections worse.

| flag | meaning |
|---|---|
| `-f/--file` | read text from a file (otherwise TEXT arg or stdin) |
| `-m/--model` | Ollama model (default `qwen2.5:7b`) |
| `-y/--yes` | accept all edits without asking |
| `-w/--write` | write the result back to `--file` |

The diff and prompts go to stderr and the final text goes to stdout, so you can pipe the output: `uv run grammerli -y -f in.txt > out.txt`.

## Tests

```bash
uv run pytest
```

## Evaluation (BEA-2019 dev set)

Scores grammerli with ERRANT span-based F0.5, the BEA-2019 shared-task metric, on W&I+LOCNESS dev (4,384 sentences: learner essays at CEFR levels A/B/C plus native essays).

```bash
uv sync --group eval
mkdir -p data && curl -L https://www.cl.cam.ac.uk/research/nl/bea2019st/data/wi+locness_v2.1.bea19.tar.gz | tar xz -C data

uv run python scripts/eval_bea.py --sample 300                  # quick run on a fixed random subset
uv run python scripts/eval_bea.py -m llama3.2:3b --sample 300   # same subset, another model
uv run python scripts/eval_bea.py                               # full dev set
uv run python scripts/eval_bea.py --m2 data/wi+locness/m2/N.dev.gold.bea19.m2   # one level only
```

Results go to `eval_runs/<run>/report.txt` (overall P/R/F0.5 + per-error-type table), with `hyp.jsonl` holding every model output. Re-running the same command resumes an interrupted run.

Notes: the M2 source is pre-tokenized, so the script detokenizes it before sending it to the model and lets ERRANT re-tokenize the output. A do-nothing corrector gets F0.5 = 0.0 (9 spurious edits over the whole set). Returning the gold corrections scores about 0.86, not 1.0, because ERRANT 3 splits some edits differently from the version used to build the gold files. Compare runs with each other rather than against an ideal of 1.0.
