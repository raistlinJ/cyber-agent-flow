import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

import mcp_client


@pytest.mark.asyncio
async def test_last_two_turns_submit_flags_without_tools(monkeypatch):
    session = mcp_client.MCPSession(
        ollama_url="http://localhost", model="test", server_command="unused",
        max_turns=4, final_answer_turns=2, final_answer_format="flags_found",
    )
    session._started = True
    session._logger = MagicMock()
    session._client = MagicMock()
    session._ollama_tools = [{"type": "function", "function": {"name": "shell"}}]
    session.tool_names = ["shell"]
    tool_reply = {"message": {"content": "", "tool_calls": [{"function": {"name": "shell", "arguments": {}}}]}}
    session._chat_with_transient_retry = AsyncMock(side_effect=[
        tool_reply, tool_reply, {"message": {"content": "I should keep searching"}},
        {"message": {"content": '{"flags":[]}'}},
    ])
    session._execute_tool_calls = AsyncMock(return_value=False)
    monkeypatch.setattr(mcp_client, "_maybe_summarise", AsyncMock(
        side_effect=lambda client, model, messages, *args: messages))

    await session.chat("Find flags")

    assert session._chat_with_transient_retry.await_count == 4
    assert session._execute_tool_calls.await_count == 2
    calls = session._chat_with_transient_retry.await_args_list
    assert calls[0].kwargs["tools"] and calls[1].kwargs["tools"]
    assert calls[2].kwargs["tools"] is None and calls[3].kwargs["tools"] is None
    assert session.messages[-1] == {"role": "assistant", "content": '{"flags":[]}'}
    assert not any("Reached maximum iterations" in str(message) for message in session.messages)


def test_reserved_final_answer_config_rejects_invalid_values():
    for reserved in (-1, 4, 1.5):
        with pytest.raises(ValueError, match="final_answer_turns"):
            mcp_client.MCPSession(
                ollama_url="http://localhost", model="test", server_command="unused",
                max_turns=4, final_answer_turns=reserved,
            )
