# Repository Guidelines

## Project Structure & Module Organization

The Python package lives in `src/grammerli/`. `cli.py` defines the Typer command, `llm.py` handles Ollama requests and paragraph splitting, `edits.py` extracts and applies text edits, and `prompts.py` stores model prompts. Unit tests are in `tests/test_edits.py` and `tests/test_llm.py`. `scripts/eval_bea.py` runs the optional BEA-2019 evaluation; its downloaded inputs in `data/` and generated reports in `eval_runs/` are ignored by Git.

## Build, Test, and Development Commands

- `uv sync`: install the Python 3.12 project and development dependencies from `uv.lock`.
- `ollama pull qwen2.5:7b`: fetch the default local model; start Ollama before running the CLI.
- `uv run grammerli "She go to school."`: run the interactive grammar checker.
- `uv run pytest`: run unit tests without Ollama or a model.
- `uv build`: create a distribution using the configured `uv_build` backend.
- `uv sync --group eval` followed by `uv run python scripts/eval_bea.py --sample 300`: install evaluation dependencies and score a sample after downloading the BEA data as described in `README.md`.

## Coding Style & Naming Conventions

Follow the existing Python style: four-space indentation, type hints for public functions, `snake_case` functions and modules, and `PascalCase` classes. Keep the pure edit logic in `edits.py` separate from Ollama calls. No formatter or linter is configured; match nearby code and keep changes focused. Manage dependencies with `uv add` and commit the resulting `pyproject.toml` and `uv.lock` changes together.

## Testing Guidelines

Use pytest and name files `test_*.py` and cases `test_*`. Add regression cases for edit offsets, partial acceptance, and lossless text handling when changing those paths. The key invariants are `apply_edits(original, extract_edits(original, corrected)) == corrected` and preservation of paragraph whitespace. Mock Ollama in unit tests; use the evaluation script for model quality comparisons. No coverage threshold is configured.

## Commit & Pull Request Guidelines

Recent commits use short imperative subjects, such as `Add Typer CLI with inline diff and per-edit review`. Keep each commit focused. Pull requests should describe the behavior changed, include `uv run pytest` results, link a relevant issue when one exists, and show a CLI example or output for user-facing changes. Include evaluation results when changing prompts or model behavior.
