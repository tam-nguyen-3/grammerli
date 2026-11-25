# grammerli

Local grammar correction in the terminal and in Chrome textareas and Quill editors. A small Ollama model corrects your text one paragraph at a time. grammerli then shows the edits as an inline diff and lets you accept all of them or review each one.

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

### Extension endpoints

For live US English checks, start LanguageTool on loopback port 8081. On macOS:

```bash
brew install languagetool
brew services start languagetool
```

FastAPI contacts the local service for each quick check. The CLI, BEA evaluator, and Ollama endpoints can run independently of LanguageTool. [LanguageTool server setup](https://dev.languagetool.org/http-server)

```bash
curl -sS http://127.0.0.1:8000/check/quick \
  -H 'Content-Type: application/json' \
  -d '{"text":"🙂 Qynhvex sent sent the invoice.","known_names":["Qynhvex"]}'
```

For that example, LanguageTool 6.8 returned:

```json
{"issues":[{"start":11,"end":20,"original":"sent sent","message":"Possible typo: you repeated a word.","rule_id":"ENGLISH_WORD_REPEAT_RULE","category":"MISC","replacements":["sent"]}]}
```

Quick checks surface spelling, typos, capitalization, grammar, punctuation, repeated words, and article errors. Each issue includes the engine's ordered replacement choices. An empty list means there is no proposed fix. An empty string in the list proposes deleting the span. The optional `known_names` list suppresses dictionary alerts for exact, case-sensitive name occurrences in this request, including multiword names. Other rules still check the sentence.

For an explicit rewrite, send the selected text and optionally an Ollama model tag:

```bash
curl -sS http://127.0.0.1:8000/rewrite \
  -H 'Content-Type: application/json' \
  -d '{"text":"At this point in time, Quynh is ready to send the invoice."}'
# Example: {"edits":[{"start":0,"end":23,"original":"At this point in time, ","replacement":""}]}
```

The rewrite prompt asks for clearer, more concise wording while preserving names, facts, tone, and formatting. Accept individual edits using the same UTF-16 offsets as `/check`. GRMR models support proofreading at `/check` and return HTTP 422 at `/rewrite`. Blank input returns an empty list on either extension route. A service connection failure or timeout returns HTTP 503 with the service named in `detail`.

## Chrome extension

1. Start LanguageTool and the local FastAPI server using the commands above. For **Rewrite**, start Ollama and run `ollama pull qwen2.5:7b` once.
2. Open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, and choose this repository’s `extension/` directory. Pin **Grammerli** from Chrome’s Extensions menu for quick access.
3. On a page with a textarea or Quill editor, click the toolbar icon and focus the field. After a 300 ms pause, Grammerli scans the text already in the focused field with local LanguageTool. As you type, it rechecks changed paragraphs. Choose a replacement to apply it. **Remember this name** saves the exact spelling in this Chrome profile for future quick checks.
4. Select a passage and click **Rewrite**. Tick the edits you want and choose **Apply selected**, or choose **Cancel** to keep the passage. Rewrite uses the backend’s default model. You can use Tab, Space, and Enter to review from the keyboard.

The panel follows one editable field in the top-level page. Quill 1.3 and 2.x are supported when the site exposes the editor instance directly or through a ReactQuill component with a matching editing-area ref. In Quill, quick checks cover changed text between line breaks and embeds. A rewrite can span multiple lines, and the panel skips edits that would change a line break or embed. Each accepted batch is one undo step with Quill’s History module. Clicking the toolbar icon again turns it off, and reloading starts with it off. Text goes to FastAPI at `127.0.0.1:8000`. The extension stores only remembered names.

### Try it locally

From the repository root, run:

```bash
uv run python -m http.server 8001 --bind 127.0.0.1 --directory tests
```

Open the [textarea smoke test](http://127.0.0.1:8001/textarea.html) in Chrome.

- Enable Grammerli, focus **Draft**, and type `Quynh sent sent the invoice.` Accept the repeated-word suggestion. The field should read `Quynh sent the invoice.` If the name is flagged, choose **Remember this name** and check that the spelling alert disappears.
- Try a rewrite with two paragraphs, such as “At this point in time, we are in a position to send the invoice.” and “Due to the fact that it is late, we will postpone the meeting until a later date.” Select both, click **Rewrite**, and apply just one edit. The other proposed edits should leave the draft untouched.
- Request another rewrite and type before it returns. Your newer text should survive. Focus **Notes** to move the panel, then toggle the extension off and verify that further typing leaves it closed.
- To test recovery, stop the FastAPI process you started and type in an enabled field. Restart FastAPI and choose **Retry**. A failed downstream service instead shows the backend’s LanguageTool or Ollama error.

Open the [Quill smoke test](http://127.0.0.1:8001/quill.html) for real Quill 1.3.7 and 2.0.3 editors side by side with a textarea. It also includes a read-only and an editable ReactQuill field. The fixture loads pinned browser builds from jsDelivr.

- Focus each Quill editor with Grammerli enabled. The repeated-word suggestion should appear for the existing sample before you type. Accept the fix. The image, bold text, and link should survive. Press Undo once to restore the repetition.
- Select formatted text, move focus to **Rewrite**, and apply a subset of the proposed edits. Switch to the textarea and back, then toggle Grammerli off. The panel should follow focus while enabled and stay closed after disabling.
- In the editable ReactQuill field, type `We sent sent the draft.` and apply the repeated-word fix. Verify the read-only field stays intact. Start another review, click **Remount editable field**, and focus the fresh field. Its initial text should be **Draft** and the old suggestions should be gone.

## Tests

```bash
uv run pytest
node --test tests/extension.test.cjs   # Node 22+; uses mocked extension requests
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

Results go to `eval_runs/<run>/report.txt` (overall P/R/F0.5, p50/p95 latency per sentence, and a per-error-type table), with `hyp.jsonl` holding every model output. Re-running the same command resumes an interrupted run.

### Other engines

`--engine` scores something other than an Ollama model on the same sentences.

```bash
uv run python scripts/eval_bea.py --engine languagetool --sample 300    # needs LanguageTool on port 8081

uv sync --group eval --group gector                                      # adds torch and transformers (~2 GB)
mkdir -p data/gector && curl -L -o data/gector/verb-form-vocab.txt https://github.com/grammarly/gector/raw/master/data/verb-form-vocab.txt
uv run python scripts/eval_bea.py --engine gector --keep-confidence 0.3 --min-error-prob 0.7 --sample 300
uv run python scripts/eval_bea.py --engine languagetool+gector --keep-confidence 0.3 --min-error-prob 0.7 --sample 300
```

- `languagetool` accepts the first replacement of every issue that `/check/quick` would show.
- `gector` runs [gotutiyan/gector](https://github.com/gotutiyan/gector), a PyTorch reimplementation of GECToR, one sentence at a time. `--gector-model` picks the Hugging Face weights (default `gotutiyan/gector-roberta-base-5k`, licensed for non-commercial use only) and `--device mps` uses the GPU. The group pins `transformers<5` because the package fails to load on 5.x.
- `languagetool+gector` runs GECToR on LanguageTool's output.

### Results (300 sentences, `--sample 300 --seed 0`)

| Engine | Precision | Recall | F0.5 | p50 latency | p95 latency |
|---|---|---|---|---|---|
| LanguageTool 6.8, first replacement | 0.46 | 0.13 | 0.30 | 8 ms | 14 ms |
| GECToR roberta-base, 0.3 / 0.7, CPU | 0.65 | 0.31 | 0.53 | 24 ms | 68 ms |
| GECToR roberta-base, 0.3 / 0.6, CPU | 0.63 | 0.37 | 0.55 | 23 ms | 67 ms |
| LanguageTool → GECToR, 0.3 / 0.7 | 0.57 | 0.38 | 0.52 | 44 ms | 83 ms |
| GRMR-V3-G4B Q8 (Ollama) | 0.47 | 0.34 | 0.43 | 817 ms | 2,032 ms |
| qwen2.5:7b (Ollama) | 0.38 | 0.43 | 0.39 | 932 ms | 2,130 ms |

The GECToR pairs are `--keep-confidence` / `--min-error-prob`. They were chosen on a different sample (`--seed 1`), where 0.3 / 0.7 gave precision 0.70 and F0.5 0.57. On `--device mps` the same model takes 17 ms (p50) and 50 ms (p95). Measured on a MacBook Air M5 with LanguageTool running and no Ollama model loaded.

How to read these:

- GECToR was trained on W&I+LOCNESS, the corpus this dev set comes from, so its lead here is larger than it would be on other writing.
- The data is British English and LanguageTool runs as `en-US`, so it loses points for edits such as `kilometres` → `kilometers`. It also loses a point whenever its first replacement is wrong, although the editor shows the alternatives.
- GECToR's output is scored as space-separated tokens, which ERRANT sometimes re-splits (`'m` → `' m`). That accounts for 6 of its 94 false positives.

Notes: the M2 source is pre-tokenized, so the script detokenizes it before sending it to the model and lets ERRANT re-tokenize the output. A do-nothing corrector gets F0.5 = 0.0 (9 spurious edits over the whole set). Returning the gold corrections scores about 0.86, not 1.0, because ERRANT 3 splits some edits differently from the version used to build the gold files. Compare runs with each other rather than against an ideal of 1.0.
