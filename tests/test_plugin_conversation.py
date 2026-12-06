import json
from pathlib import Path

import pytest

import pi_generation
from artifact_store import document_fingerprint, validate_document


@pytest.fixture
def conversation_app(tmp_path, monkeypatch):
    import app
    root = tmp_path / "plugins"
    target = root / "artifacts/markdown/hello"
    target.mkdir(parents=True)
    (target / "document.md").write_text("# Original notes")
    (target / "PROVENANCE.md").write_text("Original provenance")
    validate_document(root, "markdown", "hello")
    monkeypatch.setattr(app, "PLUGINS_DIR", str(root))
    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(app, "_plugin_jobs", {})
    monkeypatch.setattr(app, "_plugin_generation_targets", set())
    monkeypatch.setattr(app, "pi_command", lambda: ["node", "generate.mjs"])
    root_job = {"job_id": "original", "run_id": "run_test", "asset_name": "hello", "safe_name": "hello", "kind": "markdown",
                "status": "success", "start_time": "2026-01-01T00:00:00", "model": "own-model", "base_url": "http://localhost:8080",
                "generation_messages": [{"role": "user", "content": "Make a document"}]}
    app._write_plugin_job_record("run_test", "original", root_job)
    queued = []
    class DeferredThread:
        def __init__(self, target, args=(), **kwargs):
            self.target, self.args = target, args
        def start(self):
            queued.append(lambda: self.target(*self.args))
    monkeypatch.setattr(app.threading, "Thread", DeferredThread)
    prompts = []
    def complete(prompt, *args):
        prompts.append(prompt)
        return {"document.md": "# Updated notes"}, "Updated the notes."
    monkeypatch.setattr(pi_generation, "_complete", complete)
    return app, target, queued, prompts


def submit(client, **changes):
    context = client.get("/api/artifacts/markdown/hello/conversation").get_json()
    payload = {"prompt": "Print hello instead of wrong", "revision": context["revision"], "artifact_sha256": context["artifact_sha256"], **changes}
    return client.post("/api/artifacts/markdown/hello/conversation", json=payload)


def test_continue_then_manual_test_and_persistent_history(conversation_app, monkeypatch):
    app, target, queued, prompts = conversation_app
    client = app.app.test_client()
    url = "/api/artifacts/markdown/hello/conversation"
    initial = client.get(url).get_json()
    assert initial["original_messages"][0]["content"] == "Make a document"
    assert not initial["can_test"]
    started = submit(client, api_key="ephemeral-key")
    assert started.status_code == 202
    assert client.get(url).get_json()["busy"]
    assert not client.get(url).get_json()["can_test"]
    assert client.post("/api/artifacts/markdown/hello/validate").status_code == 409
    assert submit(client).status_code == 409
    queued.pop(0)()
    completed = client.get(url).get_json()
    assert completed["can_test"] and not completed["busy"]
    assert completed["test_report"]["outdated"]
    assert completed["turns"][0]["response"] == "Updated the notes."
    assert (target / "document.md").read_text() == "# Updated notes"
    assert (target / "PROVENANCE.md").read_text() == "Original provenance"
    assert "Original notes" in prompts[0]
    assert "Print hello instead of wrong" in prompts[0]
    assert "ephemeral-key" not in json.dumps(completed)
    assert "ephemeral-key" not in "".join(path.read_text() for path in Path(app.RUNS_DIR).rglob("*.json"))
    assert client.post("/api/artifacts/markdown/hello/validate").status_code == 200
    assert client.get(url).get_json()["test_report"]["status"] == "passed"
    assert not client.get(url).get_json()["test_report"]["outdated"]
    app._plugin_jobs.clear()  # Simulate reloading saved history after app restart.
    assert client.get(url).get_json()["can_test"]
    assert submit(client, prompt="Keep that greeting and improve the implementation").status_code == 202
    queued.pop(0)()
    assert "Updated notes" in prompts[1]
    assert len(client.get(url).get_json()["turns"]) == 2


@pytest.mark.parametrize("failure", ["invalid", "cancel", "concurrent_edit"])
def test_unsuccessful_prompt_preserves_artifact(conversation_app, monkeypatch, failure):
    app, target, queued, _ = conversation_app
    client = app.app.test_client()
    original_sha = document_fingerprint(target, "markdown")
    def complete(*args):
        if failure == "invalid":
            return {"unexpected.py": "invalid"}, "Done"
        if failure == "cancel":
            client.post(f"/api/plugins/jobs/{job_id}/cancel")
        elif failure == "concurrent_edit":
            (target / "document.md").write_text("# external edit")
        return {"document.md": "# Updated notes"}, "Done"
    monkeypatch.setattr(pi_generation, "_complete", complete)
    started = submit(client)
    job_id = started.get_json()["job_id"]
    queued.pop(0)()
    context = client.get("/api/artifacts/markdown/hello/conversation").get_json()
    assert not context["busy"] and not context["can_test"]
    assert context["turns"][-1]["status"] == ("canceled" if failure == "cancel" else "failed")
    if failure == "concurrent_edit":
        assert (target / "document.md").read_text() == "# external edit"
    else:
        assert document_fingerprint(target, "markdown") == original_sha


def test_stale_conversation_blocks_edits(conversation_app):
    app, target, queued, _ = conversation_app
    client = app.app.test_client()
    assert submit(client, revision="old-tab").status_code == 409
    assert submit(client, artifact_sha256="old-files").status_code == 409
    assert not queued


def test_interrupted_prompt_can_be_retried(conversation_app):
    app, _, _, _ = conversation_app
    client = app.app.test_client()
    assert submit(client).status_code == 202
    app._plugin_jobs.clear()
    app._plugin_generation_targets.clear()
    context = client.get("/api/artifacts/markdown/hello/conversation").get_json()
    assert not context["can_test"]
    assert context["turns"][-1]["status"] == "failed"
    assert submit(client).status_code == 202


@pytest.mark.parametrize("prompt", ["", "   ", 1, "x" * 12001])
def test_invalid_user_prompt_rejected(conversation_app, prompt):
    app, _, queued, _ = conversation_app
    assert submit(app.app.test_client(), prompt=prompt).status_code == 400
    assert not queued


def test_legacy_generation_recovers_scaffold_prompt(conversation_app):
    app, _, _, _ = conversation_app
    path = Path(app.RUNS_DIR) / "run_test/plugin_jobs/original.json"
    record = json.loads(path.read_text())
    del record["generation_messages"]
    path.write_text(json.dumps(record))
    prompt = Path(app.RUNS_DIR) / "run_test/scaffolding/hello/CLAUDE_PROMPT.md"
    prompt.parent.mkdir(parents=True)
    prompt.write_text("Legacy generation instructions")
    context = app.app.test_client().get("/api/artifacts/markdown/hello/conversation").get_json()
    assert context["original_messages"][0]["content"] == "Legacy generation instructions"


def test_question_can_complete_without_modifying_files(conversation_app, monkeypatch):
    app, target, queued, _ = conversation_app
    original_sha = document_fingerprint(target, "markdown")
    monkeypatch.setattr(pi_generation, "_complete", lambda *args: ({}, "The original document needs more evidence."))
    client = app.app.test_client()
    assert submit(client, prompt="Why is the test failing?").status_code == 202
    queued.pop(0)()
    context = client.get("/api/artifacts/markdown/hello/conversation").get_json()
    assert context["can_test"]
    assert "needs more evidence" in context["turns"][-1]["response"]
    assert document_fingerprint(target, "markdown") == original_sha


@pytest.mark.parametrize("status", ["success", "failed"])
def test_continue_saved_mcp_from_library(conversation_app, monkeypatch, status):
    app, _, queued, _ = conversation_app
    target = Path(app.PLUGINS_DIR) / "mcp_tools/hello"
    target.mkdir(parents=True)
    (target / "manifest.json").write_text(json.dumps({"name": "hello", "capability": "local_files"}))
    record = {"job_id": "tool_generation", "run_id": "run_test", "asset_name": "hello", "safe_name": "hello",
              "kind": "mcp_tool", "status": status, "model": "ripple", "generation": {"uses_saved_acceptance": True},
              "generation_messages": [{"role": "user", "content": "Count records in a supplied file."}]}
    app._write_plugin_job_record("run_test", record["job_id"], record)
    monkeypatch.setattr(pi_generation, "_complete", lambda *args, **kwargs: ({}, "It counts local records."))
    client = app.app.test_client()
    url = "/api/plugins/mcp-tools/hello/conversation"
    initial = client.get(url)
    assert initial.status_code == 200
    context = initial.get_json()
    assert context["check_label"] == "Test" and context["root_job_id"] == record["job_id"]
    assert client.post(url, json={"prompt": "What does this tool do?", "revision": context["revision"],
                                  "artifact_sha256": context["artifact_sha256"]}).status_code == 202
    queued.pop()()
    completed = client.get(url).get_json()
    assert completed["can_test"] and completed["turns"][-1]["response"] == "It counts local records."
    assert completed["artifact_sha256"] == context["artifact_sha256"]
