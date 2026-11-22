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

## Local HTTP API

After setup, start the server on the loopback interface.

```bash
uv run uvicorn grammerli.api:app --host 127.0.0.1 --port 8000
```

`GET /models` lists the exact tags installed in Ollama. The response includes the default even when the installed list is empty.

```bash
curl http://127.0.0.1:8000/models
# {"default_model":"qwen2.5:7b","models":["llama3.2:3b","qwen2.5:7b"]}
```

`POST /check` accepts the original text and an optional model tag. Omit `model` to use `qwen2.5:7b`, or include a field such as `"model":"llama3.2:3b"` for this request.

```bash
curl -sS http://127.0.0.1:8000/check \
  -H 'Content-Type: application/json' \
  -d '{"text":"🙂 She go home."}'
# Example: {"edits":[{"start":7,"end":9,"original":"go","replacement":"goes"}]}
```

Offsets count UTF-16 code units in the submitted text. For each edit, JavaScript's `text.slice(start, end)` equals `original`. Insertions have equal offsets and deletions have an empty replacement. Apply accepted edits from last to first. If the field has changed since submission, discard the response and check the new text.

Unchanged, empty, and whitespace-only input returns `{"edits":[]}`. Invalid fields return HTTP 422. An unavailable Ollama instance or missing model returns HTTP 503 with a message in `detail`.

### Chrome extension integration

Give the extension the `storage` permission and `http://127.0.0.1/*` in `host_permissions`. Send API requests from its service worker. [Chrome extension network requests](https://developer.chrome.com/docs/extensions/develop/concepts/network-requests)

When the model picker opens, fetch `GET /models` and read `model` from `chrome.storage.local`. Show **Default** labeled with the returned `default_model`, followed by the installed tags. Save a selected tag with `await chrome.storage.local.set({ model: tag })`. Choosing **Default** clears the override with `await chrome.storage.local.remove("model")`. If a saved tag disappears from the list, show it as unavailable and keep it selected until the user chooses again. [Chrome extension storage](https://developer.chrome.com/docs/extensions/reference/api/storage)

The service worker can use this function for each check. With no saved preference, `JSON.stringify` omits the undefined `model` field. Display the error message if a model is missing and let the user reopen the picker.

```js
async function checkText(text) {
  const { model } = await chrome.storage.local.get("model");
  const response = await fetch("http://127.0.0.1:8000/check", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, model }),
  });
  const result = await response.json();
  if (!response.ok) {
    throw new Error(typeof result.detail === "string" ? result.detail : `Check failed (HTTP ${response.status})`);
  }
  return result.edits;
}
```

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
