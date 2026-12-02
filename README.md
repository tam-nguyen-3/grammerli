# Grammerli

Grammerli is a local English writing assistant and a project for comparing grammar-correction engines.

- [Use the Chrome extension](#use-the-chrome-extension) to catch mistakes as you type and review rewrites of selected text.
- [Explore the benchmarks](#explore-the-benchmarks) to see which engines catch more errors, which make fewer unwanted edits, and how long they take.

## Use the Chrome extension

**Quick checks** use GECToR by default or LanguageTool for rule-based suggestions in textareas and supported Quill editors. Pick a suggested replacement to apply it. If a name gets flagged, **Remember this name** saves its exact spelling in your Chrome profile.

**Rewrite** uses a local Ollama model to suggest clearer, more concise wording for a passage you select. Tick the edits you want and click **Apply selected**. The prompt asks the model to preserve names, facts, tone, and formatting.

### Get your first suggestion

1. From the repository root, install the Python 3.12+ project with `uv sync`.
2. For GECToR, prepare its verb vocabulary from the repository root. The first nonblank check loads the model and downloads uncached weights.

   ```bash
   mkdir -p data/gector
   curl -fL -o data/gector/verb-form-vocab.txt https://raw.githubusercontent.com/grammarly/gector/master/data/verb-form-vocab.txt
   ```

   For LanguageTool, start LanguageTool on `127.0.0.1:8081`. The following commands use Homebrew on macOS.

   ```bash
   brew install languagetool
   brew services start languagetool
   ```

   For other platforms, see the [LanguageTool HTTP server instructions](https://dev.languagetool.org/http-server).
3. Start the Grammerli API in a terminal and leave it running.

   ```bash
   # GECToR (default, or set GRAMMERLI_QUICK_ENGINE=gector explicitly)
   uv run --group gector uvicorn grammerli.api:app --host 127.0.0.1 --port 8000

   # Alternatively, use LanguageTool
   GRAMMERLI_QUICK_ENGINE=languagetool uv run uvicorn grammerli.api:app --host 127.0.0.1 --port 8000
   ```

4. Open `chrome://extensions`, enable **Developer mode**, and choose **Load unpacked**. Select the repository's `extension/` directory.
5. On a page with a textarea, click the Grammerli toolbar icon and focus the field. Type `Quynh sent sent the invoice.` and apply the repeated-word suggestion. To try the bundled demo, run the command below and open the [textarea demo](http://127.0.0.1:8001/textarea.html).

   ```bash
   uv run python -m http.server 8001 --bind 127.0.0.1 --directory tests
   ```

For **Rewrite**, install and start Ollama, then run `ollama pull qwen2.5:7b` once. Select a passage in an enabled field and click **Rewrite**. Quick checks run independently of Ollama.

Draft text goes to the local API on port 8000 for processing on your machine. The extension stores remembered names in Chrome. Click the toolbar icon again to turn Grammerli off for that page.

## Explore the benchmarks

The benchmarks give each engine the same sentences and score its proposed edits against human corrections. **Precision** is the share of proposed edits that match a reference. **Recall** is the share of reference edits the engine finds. **F0.5** gives precision more weight than recall, so extra edits can hurt the score. The runs evaluate proofreading, while Rewrite in Chrome aims to improve clarity.

### What each dataset is for

| Dataset | What it helps you compare |
| --- | --- |
| BEA-2019, W&I+LOCNESS development set | Compare 4,384 sentences from learners at three English proficiency levels (A, B, C) and native-speaker essays. ERRANT gives a breakdown by error type, such as spelling or verb tense. [BEA-2019 shared task](https://www.cl.cam.ac.uk/research/nl/bea2019st/) |
| CoNLL-2014 test set | See how the same settings perform on a second collection of learner writing. The 1,312 sentences come from university essays with two independent annotators. The official M² scorer matches proposed edits to the references. [CoNLL-2014 shared-task paper](https://aclanthology.org/W14-1701/) |

Compare results within each benchmark. ERRANT and M² match edits differently.

### What each engine or model is for

| Engine or model | Role in Grammerli |
| --- | --- |
| LanguageTool | Fast, rule-based US English checking. It optionally powers live suggestions in Chrome. The benchmark takes the first replacement for each eligible issue, while Chrome shows the available choices. |
| GECToR | A dedicated model that predicts targeted edits, such as changing a verb form. Its confidence thresholds control how readily it edits. |
| LanguageTool → GECToR | Runs GECToR on LanguageTool's corrected text to test whether a second pass catches more reference edits and what it costs in precision and latency. |
| Qwen 2.5 7B | The default general-purpose Ollama model. It handles rewrites in Chrome, and the evaluator uses it with a proofreading prompt. |
| GRMR-V3-G4B | A model fine-tuned for grammar correction. It uses its own prompt format and serves as a proofreading comparison on Ollama. |
| Llama 3.2 3B | An optional, smaller general-purpose Ollama model for comparing what changes with a smaller model. |
| Identity | Returns every sentence unchanged to check the scoring pipeline. |

### What the runs show

GECToR had the highest F0.5 in both tables. Qwen found the most reference edits on CoNLL-2014 and took longer per sentence. LanguageTool was fastest. On the BEA sample, running LanguageTool before GECToR at the same thresholds raised recall from 0.31 to 0.38 and lowered precision from 0.65 to 0.57.

#### BEA-2019 development sample

300 sentences, seed `0`, scored with ERRANT. Latencies are per sentence on a MacBook Air M5.

| Engine | Precision | Recall | F0.5 | p50 latency | p95 latency |
|---|---|---|---|---|---|
| LanguageTool 6.8, first replacement | 0.46 | 0.13 | 0.30 | 8 ms | 14 ms |
| GECToR roberta-base, 0.3 / 0.7, CPU | 0.65 | 0.31 | 0.53 | 24 ms | 68 ms |
| GECToR roberta-base, 0.3 / 0.6, CPU | 0.63 | 0.37 | **0.55** | 23 ms | 67 ms |
| LanguageTool → GECToR, 0.3 / 0.7, CPU | 0.57 | 0.38 | 0.52 | 44 ms | 83 ms |
| GRMR-V3-G4B Q8 (Ollama) | 0.47 | 0.34 | 0.43 | 817 ms | 2,032 ms |
| qwen2.5:7b (Ollama) | 0.38 | 0.43 | 0.39 | 932 ms | 2,130 ms |

#### CoNLL-2014 full test set

1,312 sentences, scored with the official M² scorer on November 24, 2026. The engines ran sequentially on the same host with their existing settings. Latencies are per sentence after warm-up and exclude model initialization and scoring.

| Engine | Precision | Recall | M² F0.5 | p50 latency | p95 latency |
|---|---|---|---|---|---|
| GECToR roberta-base, 0.3 / 0.6, CPU | 0.7376 | 0.4056 | **0.6338** | 43 ms | 67 ms |
| qwen2.5:7b (Ollama) | 0.5757 | **0.5377** | 0.5677 | 1,391 ms | 2,634 ms |
| LanguageTool 6.8, first replacement | 0.5686 | 0.1035 | 0.2994 | 7 ms | 11 ms |

The GECToR threshold pairs are `--keep-confidence` and `--min-error-prob`. In both tables, p50 is the median latency and p95 is the time within which 95% of sentences finished.

### Run a comparison

Install the evaluation dependencies and download the BEA development data.

```bash
uv sync --group eval
mkdir -p data
curl -fL https://www.cl.cam.ac.uk/research/nl/bea2019st/data/wi+locness_v2.1.bea19.tar.gz | tar xz -C data
```

With LanguageTool and Ollama running and `qwen2.5:7b` installed, run both engines on the same five sentences.

```bash
uv run --group eval python scripts/eval.py --dataset bea2019 --engine languagetool --sample 5 --seed 0
uv run --group eval python scripts/eval.py --dataset bea2019 --engine ollama -m qwen2.5:7b --sample 5 --seed 0
```

For CoNLL-2014, start Docker and run the setup command. It downloads and verifies the data, scorer, and tokenizer resources and builds the scorer image.

```bash
uv run --group eval python scripts/setup_conll2014.py
uv run --group eval python scripts/eval.py --dataset conll2014 --engine languagetool --sample 5 --seed 0
uv run --group eval python scripts/eval.py --dataset conll2014 --engine ollama -m qwen2.5:7b --sample 5 --seed 0
```

Use `--sample 300 --seed 0` to select the BEA sample reported above, or omit `--sample` to run the full dataset. Open `report.txt` under `eval_runs/<run>/` for scores and latency, or `hyp.jsonl` to inspect individual predictions. See the evaluation appendix for engine setup and scoring notes.

## Reference

<details>
<summary>Command line</summary>

Start Ollama and run `ollama pull qwen2.5:7b` before using the CLI.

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

</details>

<details>
<summary>Local API</summary>

Use the local server from the [Chrome setup](#get-your-first-suggestion).

`GET /models` lists the exact tags installed in Ollama. The response includes the default even when the installed list is empty. Use `GET /models?task=rewrite` to filter out GRMR tags.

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

**Quick checks and rewrites**

LanguageTool mode needs LanguageTool on loopback port 8081. The CLI and Ollama endpoints can run independently of LanguageTool.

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

</details>

<details>
<summary>Editor compatibility, smoke tests, and troubleshooting</summary>

The panel follows one editable field in the top-level page. Quill 1.3 and 2.x are supported when the site exposes the editor instance directly or through a ReactQuill component with a matching editing-area ref. In Quill, quick checks cover changed text between line breaks and embeds. A rewrite can span multiple lines, and the panel skips edits that would change a line break or embed. Each accepted batch is one undo step with Quill’s History module. Clicking the toolbar icon again turns it off, and reloading starts with it off. Text goes to FastAPI at `127.0.0.1:8000`. The extension stores only remembered names.

Start the demo server from the [Chrome setup](#get-your-first-suggestion).

Open the [textarea smoke test](http://127.0.0.1:8001/textarea.html) in Chrome.

- Enable Grammerli, focus **Draft**, and type `Quynh sent sent the invoice.` Accept the repeated-word suggestion. The field should read `Quynh sent the invoice.` If the name is flagged, choose **Remember this name** and check that the spelling alert disappears.
- Try a rewrite with two paragraphs, such as “At this point in time, we are in a position to send the invoice.” and “Due to the fact that it is late, we will postpone the meeting until a later date.” Select both, click **Rewrite**, and apply just one edit. The other proposed edits should leave the draft untouched.
- Request another rewrite and type before it returns. Your newer text should survive. Focus **Notes** to move the panel, then toggle the extension off and verify that further typing leaves it closed.
- To test recovery, stop the FastAPI process you started and type in an enabled field. Restart FastAPI and choose **Retry**. A failed downstream service instead shows the backend’s LanguageTool or Ollama error.

Open the [Quill smoke test](http://127.0.0.1:8001/quill.html) for real Quill 1.3.7 and 2.0.3 editors side by side with a textarea. It also includes a read-only and an editable ReactQuill field. The fixture loads pinned browser builds from jsDelivr.

- Focus each Quill editor with Grammerli enabled. The repeated-word suggestion should appear for the existing sample before you type. Accept the fix. The image, bold text, and link should survive. Press Undo once to restore the repetition.
- Select formatted text, move focus to **Rewrite**, and apply a subset of the proposed edits. Switch to the textarea and back, then toggle Grammerli off. The panel should follow focus while enabled and stay closed after disabling.
- In the editable ReactQuill field, type `We sent sent the draft.` and apply the repeated-word fix. Verify the read-only field stays intact. Start another review, click **Remount editable field**, and focus the fresh field. Its initial text should be **Draft** and the old suggestions should be gone.

```bash
uv run pytest
node --test tests/extension.test.cjs   # Node 22+; uses mocked extension requests
```

</details>

<details>
<summary>Evaluation setup, artifacts, and methodology</summary>

### Engine setup

Use `--engine` to choose the corrector. Start LanguageTool for `languagetool` or `languagetool+gector`. For Ollama comparisons, pull the desired model and pass its tag with `-m`.

```bash
ollama pull llama3.2:3b
ollama pull hf.co/qingy2024/GRMR-V3-G4B-GGUF:Q8_0

uv run --group eval python scripts/eval.py --dataset bea2019 --engine languagetool --sample 300 --seed 0

uv sync --group eval --group gector
mkdir -p data/gector && curl -L -o data/gector/verb-form-vocab.txt https://github.com/grammarly/gector/raw/master/data/verb-form-vocab.txt
uv run --group eval --group gector python scripts/eval.py --dataset bea2019 --engine gector --keep-confidence 0.3 --min-error-prob 0.7 --sample 300 --seed 0
uv run --group eval --group gector python scripts/eval.py --dataset bea2019 --engine languagetool+gector --keep-confidence 0.3 --min-error-prob 0.7 --sample 300 --seed 0
```

- `languagetool` accepts the first replacement of every issue that `/check/quick` would show.
- `gector` runs [gotutiyan/gector](https://github.com/gotutiyan/gector), a PyTorch reimplementation of GECToR, one sentence at a time. `--gector-model` picks the Hugging Face weights (default `gotutiyan/gector-roberta-base-5k`, licensed for non-commercial use only) and `--device mps` uses the GPU. The group pins `transformers<5` because the package fails to load on 5.x.
- `languagetool+gector` runs GECToR on LanguageTool's output.

### Run records and rescoring

Setup downloads the [official test data and scorer](https://www.comp.nus.edu.sg/~nlp/conll14st.html)
and English Punkt tokenizer resources into ignored `data/conll2014/`. It checks
pinned checksums and builds a local scorer image from a pinned Python 2.7 image.
The legacy interpreter is used only inside Docker; inference runs in Python 3.
Scoring runs with networking disabled and read-only inputs. No downloads happen
implicitly in the scoring path. Engine initialization can fetch missing GECToR weights.
Use the GECToR verb-vocabulary setup command above if it is not already installed.

With the data prepared, run the identity baseline or the full comparisons. Start LanguageTool and Ollama for their respective runs and pull `qwen2.5:7b` for the Qwen run.

```bash
# Sanity check: an unchanged prediction must produce zero proposed edits.
uv run --group eval python scripts/eval.py --dataset conll2014 --engine identity --out eval_runs/conll2014_example_identity

uv run --group eval --group gector python scripts/eval.py --dataset conll2014 --engine gector --keep-confidence 0.3 --min-error-prob 0.6 --device cpu --out eval_runs/conll2014_example_gector
uv run --group eval python scripts/eval.py --dataset conll2014 --engine languagetool --out eval_runs/conll2014_example_languagetool
uv run --group eval python scripts/eval.py --dataset conll2014 --engine ollama -m qwen2.5:7b --out eval_runs/conll2014_example_ollama

# Rescore saved predictions without contacting or loading an engine.
uv run --group eval python scripts/eval.py --dataset conll2014 --score-only --out eval_runs/conll2014_example_gector
```

For a smoke check, use `--sample 5 --seed 0` with a separate output directory.
Without `--sample`, the entire dataset is evaluated. `--m2` overrides the default
input file. `--cat` controls BEA's ERRANT category breakdown only.

Every new run records a manifest with the dataset checksum, selected sentence IDs,
engine settings, model revision/digest, prompt and pipeline fingerprints, tokenizer
versions and resource hashes, and scorer image identity. An explicit `--out` resumes
only a matching run; mismatched settings and legacy caches are rejected. Without
`--out`, the directory name includes a configuration hash. `--score-only` uses the
saved engine configuration and requires the same dataset, tokenizer, scorer, and
pipeline. Use `uv run --group eval python scripts/eval_bea.py --sample 300 --seed 0` for the legacy BEA evaluator, which can resume older BEA caches.

Every run saves its input, predictions, sentence IDs, and inference times in
`hyp.jsonl`, plus `scorer.txt`, `report.json`, and `report.txt`. CoNLL runs also
save the scoring tokens in `hyp.txt` and the references in `ref.m2`. Predictions are flushed after every
sentence. A truncated final JSON record is discarded on resume. Completed records are retained. Each engine receives one explicit untimed warm-up. Reports separate inference
latency from scoring time and exclude engine initialization.

CoNLL input is detokenized for inference and output is tokenized with NLTK Treebank
and English Punkt, retaining one output line per source record. GECToR's tokenized
output is detokenized first. Unchanged text keeps its original source tokens, and
unusual gold token boundaries are retained in unchanged regions of otherwise
corrected text. This avoids artificial edits from attached commas and quotes.
The reference annotations and their offsets are never retokenized.

Run the evaluation tests with the optional dependencies installed.

```bash
uv run --group eval pytest tests/test_eval.py
# Optional integration tests after the explicit setup above:
RUN_M2_INTEGRATION=1 uv run --group eval pytest tests/test_eval.py
```

Tokenization unit tests require the eval group but no downloaded data. Other unit
tests require no running services. The integration tests check the official bundled
example (P/R/F0.5 = 0.8) and controlled perfect-correction fixtures.

### Benchmark notes and examples

GECToR thresholds were explored on a separate BEA sample (seed `1`), where 0.3 / 0.7 gave precision 0.70 and F0.5 0.57. On MPS, that setting took 17 ms at p50 and 50 ms at p95 on the seed `0` sample.

**Scoring caveats**

- GECToR was trained on W&I+LOCNESS, the corpus used for the BEA development set. CoNLL-2014 checks how the same settings perform on a different set of essays.
- The data is British English and LanguageTool runs as `en-US`, so it loses points for edits such as `kilometres` → `kilometers`. Scoring uses its first replacement. A correct alternative can still be available in the editor.
- GECToR's output is scored as space-separated tokens, which ERRANT sometimes re-splits (`'m` → `' m`). That can create false positives.

The M2 source is pre-tokenized, so the script detokenizes it before sending it to the model and lets ERRANT re-tokenize the output. A do-nothing corrector gets F0.5 = 0.0 (9 spurious edits over the whole set). Replaying the gold corrections scores about 0.86 because ERRANT 3 splits some edits differently from the version used to build the gold files.

Total inference time was approximately 49 seconds for GECToR, 10 seconds
for LanguageTool, and 33 minutes for Qwen. The identity baseline produced zero
proposed edits on all 1,312 records. A separate check also passed all 1,312 records
through GECToR's input tokenization without model edits and recovered the exact
original scoring tokens.

Final local artifacts are in `eval_runs/conll2014_verified_{gector,languagetool,ollama}/`.
The runs preserve the resolved GECToR revision, Ollama model digest, dependencies,
and exact scorer/tokenizer versions. During validation, unchanged GECToR hyphen
and slash boundaries were found to create false edits. The adapter was fixed and
the saved predictions were rescored, producing the table above. Original predictions
and manifests remain in `eval_runs/conll2014_full_*/`; each verified run also has
`prediction_manifest.json` and `rescore_provenance.json`. The migration verified
that prediction-generation functions were unchanged. The archived adapter source
and one-time rescoring script are in `eval_runs/conll2014_scoring_fix/`.

A qualitative review sampled 30 disagreements by shuffling all sentence IDs with
seed 0, then taking the first 30 whose scoring-ready outputs differed. The full
sample, original references, all outputs, and observations are saved locally in
`eval_runs/conll2014_review.json`. The examples use zero-based sentence IDs.

| ID | Observation |
|---|---|
| 76 | LanguageTool's first suggestion changes `againt his` to `again this`; GECToR and Qwen correctly use `against his`. |
| 623 | GECToR fixes `experiences` but misses `shwing`; LanguageTool fixes the spelling but misses the plural; Qwen fixes both. |
| 709 | GECToR produces `social network site are`, fixing only part of the agreement problem. |
| 923 | Qwen changes `using social media` to `on social media` in a sentence with no annotated errors. |
| 420 | GECToR and Qwen make a plausible but unannotated preposition change, illustrating reference coverage limits. |

These examples describe individual behaviors from the sample.

</details>
