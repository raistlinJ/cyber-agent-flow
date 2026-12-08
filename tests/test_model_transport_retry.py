import pytest
import requests

import mcp_client


@pytest.mark.asyncio
async def test_transient_model_retries_use_configured_attempts(monkeypatch):
    monkeypatch.setenv("CAF_LLM_TRANSIENT_MAX_ATTEMPTS", "4")
    delays = []

    async def record_sleep(seconds):
        delays.append(seconds)

    monkeypatch.setattr(mcp_client.asyncio, "sleep", record_sleep)

    class Client:
        calls = 0

        def chat(self, **kwargs):
            self.calls += 1
            if self.calls < 4:
                raise requests.ConnectionError("Connection reset by peer")
            return {"message": {"content": "recovered"}}

    session = mcp_client.MCPSession(
        ollama_url="http://localhost:11434",
        llm_provider="openai",
        model="test",
        server_command="unused",
    )
    session._client = Client()

    result = await session._chat_with_transient_retry(
        messages=[], tools=None, options={}, turn_label="turn 1"
    )

    assert result["message"]["content"] == "recovered"
    assert session._client.calls == 4
    assert delays == [2, 4, 8]
