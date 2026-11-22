from types import SimpleNamespace

import pytest

from grammerli import llm


@pytest.mark.parametrize("text", [
    "She go to school yesterday. Their going too the park!  Is it ok?\n\nNew para. Dr. Smith said hi.\n",
    "  leading space. trailing\n",
    "no punctuation at all",
    "Hi there.\n\n- item one\n- item two",
    "",
    "a\n\n\n  b\n",
    "\n\nx",
])
def test_split_paragraphs_is_lossless(text):
    assert "".join(llm.split_paragraphs(text)) == text


def test_split_paragraphs_only_on_blank_lines():
    parts = llm.split_paragraphs("A. B.\n- x\n- y\n\nC.")
    assert [p for p in parts if p.strip()] == ["A. B.\n- x\n- y", "C."]


def test_correct_text_keeps_whitespace(monkeypatch):
    seen = []
    progress = []

    def fake(text, model=llm.DEFAULT_MODEL):
        seen.append(text)
        return text.replace("go ", "goes ")

    monkeypatch.setattr(llm, "correct_paragraph", fake)
    text = "  She go home. He go out.\n\nThey go .  "
    out = llm.correct_text(text, on_paragraph=lambda i, n: progress.append((i, n)))
    assert out == "  She goes home. He goes out.\n\nThey goes .  "
    assert seen == ["She go home. He go out.", "They go ."]  # stripped paragraphs sent to the model
    assert progress == [(1, 2), (2, 2)]


def test_grmr_model_gets_raw_template_without_system_prompt(monkeypatch):
    calls = []

    def fake_generate(**kw):
        calls.append(kw)
        return SimpleNamespace(response="She went home.\n")

    def no_chat(**kw):
        raise AssertionError("GRMR models must not go through chat()")

    monkeypatch.setattr(llm.ollama, "generate", fake_generate)
    monkeypatch.setattr(llm.ollama, "chat", no_chat)
    out = llm.correct_paragraph("She go home.", "hf.co/qingy2024/GRMR-V3-G4B-GGUF:Q8_0")
    assert out == "She went home."
    (kw,) = calls
    assert kw["raw"] is True
    assert kw["prompt"] == "<start_of_turn>text\nShe go home.<end_of_turn>\n<start_of_turn>corrected\n"
    assert "proofreader" not in kw["prompt"]
    assert kw["options"]["temperature"] == 0
    assert kw["options"]["num_ctx"] == llm.NUM_CTX
    assert "<end_of_turn>" in kw["options"]["stop"]


def test_other_models_use_chat_with_system_prompt(monkeypatch):
    calls = []

    def fake_chat(**kw):
        calls.append(kw)
        return SimpleNamespace(message=SimpleNamespace(content="She went home."))

    monkeypatch.setattr(llm.ollama, "chat", fake_chat)
    assert llm.correct_paragraph("She go home.", "qwen2.5:7b") == "She went home."
    (kw,) = calls
    assert kw["messages"][0] == {"role": "system", "content": llm.SYSTEM_PROMPT}
    assert kw["messages"][1] == {"role": "user", "content": "She go home."}
    assert kw["options"] == {"temperature": 0, "num_ctx": llm.NUM_CTX}


def test_no_new_line_breaks_added(monkeypatch):
    monkeypatch.setattr(llm.ollama, "generate",
                        lambda **kw: SimpleNamespace(response="It rains. \nAs a result, we stayed."))
    assert llm.correct_paragraph("it rains. as a result we stayed.", "grmr") == "It rains. As a result, we stayed."
