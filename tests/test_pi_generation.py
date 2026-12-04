from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from urllib.parse import urlsplit

import pytest

import pi_generation


@pytest.mark.parametrize("provider,path", [
    ("openai", "/v1/chat/completions"), ("litellm", "/v1/chat/completions"),
    ("ollama_direct", "/v1/chat/completions"), ("claude", "/v1/messages"),
])
def test_pi_stream_uses_selected_provider_and_model(tmp_path, provider, path):
    try:
        pi_generation.pi_command()
    except ValueError:
        pytest.skip("Install the Pi adapter to exercise the Node transport.")
    requests = []
    bundle = json.dumps({"files": {"document.md": "# Fixture\nChecks passed."}, "summary": "Document saved"})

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
            pi_generation.generate_artifact("markdown", str(target), [{"role": "user", "content": "Summarize fixtures"}],
                                            host, "fixture-key", "configured-model", provider=provider)
        finally:
            server.shutdown()
            worker.join()
    (sent_path, bearer, api_key, body), = requests
    assert urlsplit(sent_path).path == path
    assert (bearer, api_key) == ((None, "fixture-key") if provider == "claude" else ("Bearer fixture-key", None))
    assert body["model"] == "configured-model" and not body.get("tools")
    assert (target / "document.md").read_text() == "# Fixture\nChecks passed."
