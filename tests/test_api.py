from unittest.mock import Mock

import ollama
import pytest
from fastapi.testclient import TestClient

from grammerli.api import app
from grammerli.llm import DEFAULT_MODEL

client = TestClient(app)


@pytest.fixture
def chat(monkeypatch):
    mock = Mock(side_effect=AssertionError("Unexpected Ollama chat request"))
    monkeypatch.setattr(ollama, "chat", mock)
    return mock


@pytest.mark.parametrize("tags", [[], ["qwen2.5:7b", "llama3.2:3b"]])
def test_models(monkeypatch, tags):
    listing = ollama.ListResponse(models=[{"model": tag} for tag in tags])
    monkeypatch.setattr(ollama, "list", lambda: listing)
    response = client.get("/models")
    assert response.status_code == 200
    assert response.json() == {"default_model": DEFAULT_MODEL, "models": sorted(tags)}


def test_check_uses_model_for_one_request(chat):
    chat.side_effect = None
    chat.return_value = ollama.ChatResponse(message={"role": "assistant", "content": "She goes home."})
    for selection in [{}, {"model": "llama3.2:3b"}, {}]:
        response = client.post("/check", json={"text": "She go home.", **selection})
        assert response.status_code == 200
        assert response.json() == {"edits": [
            {"start": 4, "end": 6, "original": "go", "replacement": "goes"},
        ]}
    assert [call.kwargs["model"] for call in chat.call_args_list] == [
        DEFAULT_MODEL, "llama3.2:3b", DEFAULT_MODEL,
    ]


@pytest.mark.parametrize("text", ["", " \t\n\n "])
def test_blank_text_skips_ollama(chat, text):
    response = client.post("/check", json={"text": text})
    assert response.status_code == 200
    assert response.json() == {"edits": []}
    chat.assert_not_called()


def test_unchanged_text(chat):
    chat.side_effect = None
    chat.return_value = ollama.ChatResponse(message={"role": "assistant", "content": "All good."})
    response = client.post("/check", json={"text": "All good."})
    assert response.status_code == 200
    assert response.json() == {"edits": []}


def test_browser_edits_round_trip_and_partial_acceptance(chat):
    text = "  🙂 She go home\r\n\r\n\tIt is is fine.  "
    chat.side_effect = [
        ollama.ChatResponse(message={"role": "assistant", "content": paragraph})
        for paragraph in ["🙂 She goes home.", "It is fine."]
    ]
    response = client.post("/check", json={"text": text})
    assert response.status_code == 200
    edits = response.json()["edits"]
    assert [(e["original"], e["replacement"]) for e in edits] == [
        ("go", "goes"), ("", "."), (" is", ""),
    ]

    def apply_browser_edits(selected):
        data = text.encode("utf-16-le")
        for edit in reversed(selected):
            start, end = 2 * edit["start"], 2 * edit["end"]
            assert data[start:end].decode("utf-16-le") == edit["original"]
            data = data[:start] + edit["replacement"].encode("utf-16-le") + data[end:]
        return data.decode("utf-16-le")

    assert apply_browser_edits(edits) == "  🙂 She goes home.\r\n\r\n\tIt is fine.  "
    assert apply_browser_edits(edits[1:2]) == "  🙂 She go home.\r\n\r\n\tIt is is fine.  "


@pytest.mark.parametrize("body", [
    {}, {"text": 42}, {"text": None}, {"text": "Hi", "model": "  "},
    {"text": "Hi", "model": 3}, {"text": "Hi", "modle": "typo"},
])
def test_invalid_check(body, chat):
    assert client.post("/check", json=body).status_code == 422
    chat.assert_not_called()


def test_missing_model(chat):
    chat.side_effect = ollama.ResponseError("model not found", status_code=404)
    response = client.post("/check", json={"text": "Hi", "model": "removed:7b"})
    assert response.status_code == 503
    assert "ollama pull removed:7b" in response.json()["detail"]
    chat.assert_called_once()


def test_ollama_unavailable(monkeypatch, chat):
    chat.side_effect = ConnectionError()
    monkeypatch.setattr(ollama, "list", Mock(side_effect=ConnectionError()))
    for response in [client.get("/models"), client.post("/check", json={"text": "Hi"})]:
        assert response.status_code == 503
        assert "ollama serve" in response.json()["detail"]
