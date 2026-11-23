from unittest.mock import AsyncMock, Mock

import httpx
import ollama
import pytest
from fastapi.testclient import TestClient

from grammerli.api import app
from grammerli.languagetool import CHECK_URL
from grammerli.llm import DEFAULT_MODEL
from grammerli.prompts import REWRITE_PROMPT


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


@pytest.fixture
def lt_post(client, monkeypatch):
    post = AsyncMock(side_effect=AssertionError("Unexpected LanguageTool call"))
    monkeypatch.setattr(app.state.languagetool, "post", post)
    return post


@pytest.fixture
def rewrite_chat(monkeypatch):
    chat = Mock(side_effect=AssertionError("Unexpected Ollama call"))
    monkeypatch.setattr(ollama.Client, "chat", chat)
    return chat


def match(start, length, rule, category, replacements, issue_type="uncategorized"):
    return {
        "offset": start, "length": length, "message": "Check this span.",
        "rule": {"id": rule, "category": {"id": category}, "issueType": issue_type},
        "replacements": [{"value": value} for value in replacements],
    }


def respond(post, matches):
    post.side_effect = None
    post.return_value = httpx.Response(200, json={"matches": matches}, request=httpx.Request("POST", CHECK_URL))


def test_quick_uses_utf16_and_filters_only_dictionary_matches(client, lt_post, rewrite_chat):
    text = "🙂 Acme Quynh sent sent. quynh XQuynh Quynh."
    spell = "MORFOLOGIK_RULE_EN_US"
    respond(lt_post, [
        match(8, 5, spell, "TYPOS", ["Quinn"]),  # within the known multiword name
        match(14, 9, "ENGLISH_WORD_REPEAT_RULE", "MISC", ["sent"]),
        match(25, 5, spell, "TYPOS", ["Quinn", "queen"]),  # different case
        match(31, 6, spell, "TYPOS", []),  # longer word
        match(38, 5, spell, "TYPOS", []),  # outside the multiword name
        match(8, 5, "A_GRAMMAR_RULE", "GRAMMAR", []),  # grammar inside a name still counts
        match(3, 4, "STYLE_RULE", "STYLE", ["Other"]),
        match(3, 4, "STYLE_RULE", "GRAMMAR", ["Other"], issue_type="style"),
        match(43, 1, "PUNCT_RULE", "PUNCTUATION", [""]),
    ])
    result = client.post("/check/quick", json={"text": text, "known_names": ["Acme Quynh"]})
    assert result.status_code == 200
    issues = result.json()["issues"]
    assert issues[0] == {
        "start": 14, "end": 23, "original": "sent sent", "message": "Check this span.",
        "rule_id": "ENGLISH_WORD_REPEAT_RULE", "category": "MISC", "replacements": ["sent"],
    }
    assert [(issue["original"], issue["replacements"]) for issue in issues[1:]] == [
        ("quynh", ["Quinn", "queen"]), ("XQuynh", []), ("Quynh", []), ("Quynh", []), (".", [""]),
    ]
    lt_post.assert_awaited_once_with(CHECK_URL, data={"text": text, "language": "en-US"})
    rewrite_chat.assert_not_called()


def test_known_names_are_case_sensitive_whole_names_for_one_request(client, lt_post):
    text = "Qyn Qynx (Qyn) qyn"
    respond(lt_post, [match(start, 3, "MORFOLOGIK_RULE_EN_US", "TYPOS", []) for start in [0, 4, 10, 15]])
    result = client.post("/check/quick", json={"text": text, "known_names": ["Qyn"]})
    assert [i["start"] for i in result.json()["issues"]] == [4, 15]
    result = client.post("/check/quick", json={"text": text})
    assert len(result.json()["issues"]) == 4


@pytest.mark.parametrize("route,key", [("/check/quick", "issues"), ("/rewrite", "edits")])
def test_blank_skips_services(client, route, key, lt_post, rewrite_chat):
    assert client.post(route, json={"text": " \t\r\n "}).json() == {key: []}
    lt_post.assert_not_awaited()
    rewrite_chat.assert_not_called()


@pytest.mark.parametrize("error", [httpx.ConnectError("offline"), httpx.ReadTimeout("timeout")])
def test_quick_unavailable(client, lt_post, error):
    lt_post.side_effect = error
    result = client.post("/check/quick", json={"text": "Hello"})
    assert result.status_code == 503
    assert "LanguageTool" in result.json()["detail"]


def test_bad_utf16_match_from_languagetool(client, lt_post):
    respond(lt_post, [match(1, 1, "RULE", "GRAMMAR", [])])
    assert client.post("/check/quick", json={"text": "🙂"}).status_code == 503


def test_rewrite_returns_individual_edits_and_preserves_whitespace(client, rewrite_chat, lt_post):
    text = "  🙂 We are ready now.\r\n\r\n\tPlease kindly reply.  "
    rewrite_chat.side_effect = [
        ollama.ChatResponse(message={"role": "assistant", "content": content})
        for content in ["🙂 We are ready.", "Please reply."]
    ]
    result = client.post("/rewrite", json={"text": text, "model": "llama3.2:3b"})
    assert result.status_code == 200
    edits = result.json()["edits"]
    assert len(edits) == 2

    def apply(selected):
        data = text.encode("utf-16-le")
        for edit in reversed(selected):
            start, end = 2 * edit["start"], 2 * edit["end"]
            assert data[start:end].decode("utf-16-le") == edit["original"]
            data = data[:start] + edit["replacement"].encode("utf-16-le") + data[end:]
        return data.decode("utf-16-le")

    assert apply(edits) == "  🙂 We are ready.\r\n\r\n\tPlease reply.  "
    assert apply(edits[1:]) == text.replace("kindly ", "")
    for call in rewrite_chat.call_args_list:
        assert call.kwargs["model"] == "llama3.2:3b"
        assert call.kwargs["messages"][0] == {"role": "system", "content": REWRITE_PROMPT}
    lt_post.assert_not_awaited()


def test_rewrite_clear_text(client, rewrite_chat):
    rewrite_chat.side_effect = None
    rewrite_chat.return_value = ollama.ChatResponse(message={"role": "assistant", "content": "We are ready."})
    assert client.post("/rewrite", json={"text": "We are ready."}).json() == {"edits": []}
    assert rewrite_chat.call_args.kwargs["model"] == DEFAULT_MODEL


def test_rewrite_timeout(client, rewrite_chat):
    rewrite_chat.side_effect = httpx.ReadTimeout("slow")
    result = client.post("/rewrite", json={"text": "Hello"})
    assert result.status_code == 503
    assert "Ollama" in result.json()["detail"]


def test_grmr_remains_available_for_proofreading(client, monkeypatch, rewrite_chat):
    tag = "local/GRMR:4b"
    listing = ollama.ListResponse(models=[{"model": tag}, {"model": DEFAULT_MODEL}])
    monkeypatch.setattr(ollama, "list", lambda: listing)
    assert client.get("/models").json()["models"] == sorted([tag, DEFAULT_MODEL])
    assert client.get("/models?task=rewrite").json() == {"default_model": DEFAULT_MODEL, "models": [DEFAULT_MODEL]}
    result = client.post("/rewrite", json={"text": "We are ready.", "model": tag})
    assert result.status_code == 422
    assert "/check" in result.json()["detail"]
    generate = Mock(return_value=ollama.GenerateResponse(response="We are ready."))
    monkeypatch.setattr(ollama, "generate", generate)
    assert client.post("/check", json={"text": "We are ready.", "model": tag}).json() == {"edits": []}
    assert generate.call_args.kwargs["raw"] is True
    rewrite_chat.assert_not_called()
