"""Shared test setup: no real API calls, no real LangSmith traces."""
import os

# Set BEFORE app modules are imported. Plain assignment (not setdefault) for
# tracing so a real .env can never send test data to LangSmith.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGCHAIN_TRACING"] = "false"

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

from app.main import app, limiter


def ai(text: str) -> AIMessage:
    return AIMessage(content=text)


@pytest.fixture
def llm():
    """Mock for ChatOpenAI.invoke (used by both primary and fallback models).
    Default reply is 'Fake answer'. Override with llm.return_value / llm.side_effect."""
    with patch.object(ChatOpenAI, "invoke", return_value=ai("Fake answer")) as mock:
        yield mock


@pytest.fixture
def client(llm):
    """Fresh app state (cache, metrics, agent) for every test via lifespan."""
    limiter.reset()                      # rate-limit counters are global
    with TestClient(app) as c:
        yield c


def chat(client, message, **extra):
    return client.post("/chat", json={"message": message, **extra})