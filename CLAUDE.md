# CLAUDE.md

## What this is
grammerli is a local-only English grammar checker, built for a class project and for daily use on a MacBook Air M5 with 24 GB.
Iteration 1 is a CLI. It sends text to a small local Ollama model one paragraph at a time, works out the edits between the
original and corrected text, shows them as an inline diff, and lets the user accept all edits or review each one.

## Commands
- `uv sync` installs deps (Python 3.12, managed by uv; never use pip directly)
- `uv add <pkg>` / `uv add --dev <pkg>` add a dependency
- `uv run pytest` runs the tests (no model or Ollama needed)
- `uv sync --group eval && uv run python scripts/eval_bea.py --sample 300` runs the BEA-2019 ERRANT eval (data in `data/`, results in `eval_runs/`, see README)
- `uv run grammerli "text"` runs the CLI (needs Ollama running and `ollama pull qwen2.5:7b`)

## Layout (`src/grammerli/`)
- `prompts.py`: `SYSTEM_PROMPT`, the proofreading instructions sent with every paragraph.
- `llm.py`: the Ollama code. `split_paragraphs()` splits only on blank lines and keeps the separators as their own
  whitespace-only items, so `"".join(segments) == text` always holds (no sentence splitting: the model sees whole
  paragraphs). `correct_paragraph()` makes one `ollama.chat` call with temperature 0 and a fixed `NUM_CTX`, and turns
  connection or missing-model errors into `LLMError`. Models whose name contains `grmr` (fine-tuned GEC models) skip
  the system prompt and get `prompts.GRMR_TEMPLATE` as a raw `ollama.generate` prompt. `correct_text()` corrects each
  stripped paragraph and puts the original whitespace back.
- `edits.py`: the core, with no model dependency. `tokenize()` (words / single punctuation / whitespace runs, lossless),
  `extract_edits(original, corrected)` (difflib over tokens, returns `Edit(start, end, original, replacement)` with
  character offsets into the original), and `apply_edits(original, edits)` (applies a subset, right to left).
- `cli.py`: the Typer app (`grammerli = grammerli.cli:app`). Rich UI goes to stderr and the final text goes to stdout.
  When stdin is piped, prompts are read from `/dev/tty`.

## Conventions / invariants
- Edits are always computed against the original text, and `apply_edits(orig, extract_edits(orig, corr)) == corr`.
  Keep the tests that check this passing.
- Paragraph splitting must stay lossless, because whitespace and newlines in the original have to survive.
- Ollama is the only backend for now. A later iteration will add a backend abstraction (other LLMs, CoEdIT, GECToR,
  LanguageTool) so they can be compared. Don't add that abstraction early.
