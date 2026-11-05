import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from intake_workflow import Engine  # noqa: E402


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Tests never touch a real model."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture
def engine():
    return Engine()
