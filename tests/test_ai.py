"""Provider request/response handling, with the network mocked (no real API calls)."""
import json

import httpx
import pytest

import ai
from ai import ProviderError, analyze_json_schema, parse_json_text, to_gemini_schema

gemini_mod = groq_mod = ai

PAYLOAD = {"project_summary": "x", "findings": []}


class FakeResponse:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data

    def json(self):
        return self._data


def test_gemini_request_shape_and_parse(monkeypatch):
    seen = {}

    def fake_post(url, headers, json, timeout):
        seen.update(url=url, headers=headers, body=json)
        return FakeResponse(200, {"candidates": [{"content": {"parts": [{"text": __import__("json").dumps(PAYLOAD)}]}}]})

    monkeypatch.setattr(gemini_mod.httpx, "post", fake_post)
    p = gemini_mod.GeminiProvider(api_key="k", model="m")
    assert p.complete_json("sys", "user", analyze_json_schema()) == PAYLOAD
    assert seen["url"].endswith("/models/m:generateContent")
    assert seen["headers"]["x-goog-api-key"] == "k"  # key in header, never in the URL
    cfg = seen["body"]["generationConfig"]
    assert cfg["responseMimeType"] == "application/json" and cfg["responseSchema"]["type"] == "OBJECT"
    assert "additionalProperties" not in json.dumps(cfg["responseSchema"])


def test_groq_request_shape_and_parse(monkeypatch):
    seen = {}

    def fake_post(url, headers, json, timeout):
        seen.update(headers=headers, body=json)
        return FakeResponse(200, {"choices": [{"message": {"content": __import__("json").dumps(PAYLOAD)}}]})

    monkeypatch.setattr(groq_mod.httpx, "post", fake_post)
    p = groq_mod.GroqProvider(api_key="k", model="openai/gpt-oss-120b")
    assert p.complete_json("sys", "user", analyze_json_schema()) == PAYLOAD
    rf = seen["body"]["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["strict"] is True
    assert seen["headers"]["Authorization"] == "Bearer k"


@pytest.mark.parametrize("mod,cls", [(gemini_mod, "GeminiProvider"), (groq_mod, "GroqProvider")])
def test_http_errors_become_provider_errors(monkeypatch, mod, cls):
    monkeypatch.setattr(mod.httpx, "post", lambda *a, **k: FakeResponse(429, {}))
    with pytest.raises(ProviderError):
        getattr(mod, cls)(api_key="k").complete_json("s", "u", {})

    def boom(*a, **k):
        raise httpx.ConnectTimeout("t")

    monkeypatch.setattr(mod.httpx, "post", boom)
    with pytest.raises(ProviderError):
        getattr(mod, cls)(api_key="k").complete_json("s", "u", {})


def test_missing_key_is_not_available():
    assert not gemini_mod.GeminiProvider(api_key="").available()
    assert not groq_mod.GroqProvider(api_key="").available()


def test_parse_json_text_handles_fences_and_garbage():
    assert parse_json_text('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(ProviderError):
        parse_json_text("not json")
    with pytest.raises(ProviderError):
        parse_json_text("[1, 2]")


def test_gemini_schema_conversion():
    g = to_gemini_schema(analyze_json_schema())
    assert g["properties"]["findings"]["items"]["properties"]["status"]["enum"] == ["confirmed", "unclear", "missing"]
