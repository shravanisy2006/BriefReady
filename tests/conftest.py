from __future__ import annotations
import os
import sys
from pathlib import Path

# Tests never call real AI providers: force the offline analyser and no keys.
os.environ["PROVIDER_ORDER"] = "rules"
os.environ["GEMINI_API_KEY"] = ""
os.environ["GROQ_API_KEY"] = ""
os.environ["RATE_LIMIT_PER_MINUTE"] = "1000"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from ai import ProviderError  # noqa: E402


class FakeProvider:
    """Returns a fixed dict (or raises) — lets tests feed the pipeline any 'model output'."""

    def __init__(self, output=None, error: Exception | None = None, name="fake", available=True):
        self.output = output
        self.error = error
        self.name = name
        self._available = available
        self.calls = 0

    def available(self):
        return self._available

    def complete_json(self, system, user, schema):
        self.calls += 1
        if self.error:
            raise self.error
        out = self.output(user) if callable(self.output) else self.output
        return out


@pytest.fixture
def fake():
    return FakeProvider


@pytest.fixture
def provider_error():
    return ProviderError
