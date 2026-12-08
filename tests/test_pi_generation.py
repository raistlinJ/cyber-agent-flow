from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
from threading import Thread
from urllib.parse import urlsplit

import pytest

import pi_generation


def test_pi_reports_refused_model_connection(tmp_path):
    try:
        pi_generation.pi_command()
    except ValueError:
        pytest.skip("Install the Pi adapter to exercise the Node transport.")
    with socket.socket() as unused_port:
        unused_port.bind(("127.0.0.1", 0))
        host = f"http://127.0.0.1:{unused_port.getsockname()[1]}"
    with pytest.raises(ValueError, match=r"^The model endpoint refused the connection\."):
        pi_generation.generate_artifact("markdown", tmp_path / "report", [], host, None, "fixture")


@pytest.mark.parametrize("provider,path,source_only", [
    ("openai", "/v1/chat/completions", False), ("litellm", "/v1/chat/completions", False),
    ("ollama_direct", "/v1/chat/completions", False), ("claude", "/v1/messages", False),
    ("openai", "/v1/chat/completions", True),
])
def test_pi_stream_uses_selected_provider_and_model(tmp_path, provider, path, source_only):
    try:
        pi_generation.pi_command()
    except ValueError:
        pytest.skip("Install the Pi adapter to exercise the Node transport.")
    requests = []
    bundle = json.dumps({"files": {"document.md": "# Fixture\nChecks passed."}, "summary": "Document saved"})

    if source_only:
        bundle = "```python\nprint('fixture')\n```\n\nThe source is complete."

    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), self.headers.get("x-api-key"), body))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if provider == "claude":
                events = [
                    {"type": "message_start", "message": {"type": "message", "id": "msg", "role": "assistant",
                        "model": "configured-model", "content": [], "stop_reason": None,
                        "usage": {"input_tokens": 1, "output_tokens": 0}}},
                    {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                    {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": bundle}},
                    {"type": "content_block_stop", "index": 0},
                    {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}},
                    {"type": "message_stop"},
                ]
                for event in events:
                    self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())
            else:
                for delta, finish in [({"role": "assistant", "content": bundle}, None), ({}, "stop")]:
                    chunk = {"id": "fixture", "model": "configured-model", "object": "chat.completion.chunk",
                             "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            host = f"http://127.0.0.1:{server.server_port}/v1"
            target = tmp_path / "fixture"
            if source_only:
                files, _ = pi_generation._complete("Write the CLI", provider, host, "fixture-key", "configured-model",
                                                   True, None, lambda _: None, system_prompt=pi_generation.SAVED_CASES_PROMPT)
                assert files == {"tool.py": "print('fixture')"}
            else:
                pi_generation.generate_artifact("markdown", str(target), [{"role": "user", "content": "Summarize fixtures"}],
                                                host, "fixture-key", "configured-model", provider=provider)
        finally:
            server.shutdown()
            worker.join()
    (sent_path, bearer, api_key, body), = requests
    assert urlsplit(sent_path).path == path
    assert (bearer, api_key) == ((None, "fixture-key") if provider == "claude" else ("Bearer fixture-key", None))
    assert body["model"] == "configured-model" and not body.get("tools")
    if source_only:
        assert "response_format" not in body
        assert body["max_tokens"] == 16384
    else:
        assert body["max_tokens"] == 8192
        assert (target / "document.md").read_text() == "# Fixture\nChecks passed."


@pytest.mark.parametrize("second_response,expected_files", [
    ({"files": {"tool.py": "print('ready')"}, "summary": "Tool files returned",
      "fixtures": [{"name": "input.log", "lines": ["one", "two"], "final_newline": True}],
      "valid": [{"name": "read input", "args": ["input.log"], "stdout_json": {"lines": 2}}],
      "invalid": [{"name": "no args", "args": [], "exit_code": 2, "stderr_contains": ["required"]}]},
     {"tool.py": "print('ready')", "tests/fixtures/input.log": "one\ntwo\n"}),
    ({"plan": "Still no files"}, None),
])
def test_mcp_generation_retries_missing_file_bundle_once(second_response, expected_files):
    try:
        pi_generation.pi_command()
    except ValueError:
        pytest.skip("Install the Pi adapter to exercise the Node transport.")
    requests = []

    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(body)
            reply = {"plan": "I will create the tool"} if len(requests) == 1 else second_response
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for delta, finish in [({"role": "assistant", "content": json.dumps(reply)}, None), ({}, "stop")]:
                chunk = {"id": "fixture", "model": "configured-model", "object": "chat.completion.chunk",
                         "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            host = f"http://127.0.0.1:{server.server_port}/v1"
            args = ("Generate the selected MCP tool", "openai", host, "fixture-key", "configured-model", True, None, lambda _: None)
            if expected_files is None:
                with pytest.raises(ValueError, match="No artifact was saved"):
                    pi_generation._complete(*args, system_prompt=pi_generation.LOCAL_TOOL_PROMPT, retry_missing_files=True)
            else:
                files, summary = pi_generation._complete(*args, system_prompt=pi_generation.LOCAL_TOOL_PROMPT,
                                                         retry_missing_files=True)
                suite = files.pop("tests/suite.json")
                assert (files, summary) == (expected_files, "Tool files returned")
                assert suite["cases"][0]["args"] == ["--help"]
                assert suite["cases"][1]["stdout_json"] == {"lines": 2}
        finally:
            server.shutdown()
            worker.join()
    assert len(requests) == 2
    assert all(request["response_format"]["type"] == "json_schema" for request in requests)
    assert all(request["model"] == "configured-model" for request in requests)
    assert "nonempty files object" in requests[1]["messages"][-1]["content"]
