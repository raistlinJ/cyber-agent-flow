import io
import json
from pathlib import Path
import zipfile

import pytest

import pi_generation as generation
from artifact_catalog import infer_kind, validate_document_files
from artifact_store import document_path, read_document, document_fingerprint, validate_document, validation_report
from generated_artifacts import publish_artifact


def sample_files(kind, name="security-review"):
    return {
        "playbook": {"playbook.md": "# Review\n\n1. Inspect the captured logs.\n"},
        "markdown": {"document.md": "# Analysis notes\n\nThe captured logs lack timestamps.\n"},
        "skill": {"SKILL.md": f"---\nname: {name}\ndescription: Review captured logs when investigating missing timestamps.\n---\n# Review\n\nInspect the logs and record unknowns.\n"},
        "rag_document": {"document.md": "# Log review\n\nThe captured logs lack timestamps.\n\n## Recommendation\nPreserve records with unknown timestamps.\n",
                         "metadata.json": json.dumps({"title": "Log review", "summary": "Timestamp handling from analysis", "tags": ["logs"]})},
        "template": {"TEMPLATE.md": "# Review {{target_name}}\n\nFindings: {{findings}}\n", "README.md": "Fill target_name with the test target and findings with evidence."},
        "structured_data": {"data.json": '{"findings":[{"issue":"missing timestamps","confidence":"observed"}]}', "README.md": "findings contains observed issues from analysis."},
    }[kind]


@pytest.mark.parametrize("kind", sorted(generation.PI_DOCUMENT_KINDS))
def test_generate_documents_without_container_execution(tmp_path, monkeypatch, kind):
    name = "security-review"
    target = document_path(tmp_path, kind, name, must_exist=False)
    def complete(prompt, *args):
        assert name in prompt
        return sample_files(kind), "Created document"
    monkeypatch.setattr(generation, "_complete", complete)
    result = generation.generate_artifact(kind, target, [{"role": "user", "content": "Use the analysis"}], "http://localhost:8080", None, "own-model")
    assert result["backend"] == "pi"
    assert validate_document(tmp_path, kind, name)["status"] == "passed"
    assert not validation_report(tmp_path, kind, name)["outdated"]
    assert set(read_document(target, kind)) >= set(sample_files(kind))


@pytest.mark.parametrize("kind", sorted(generation.PI_DOCUMENT_KINDS))
def test_followup_edits_and_validation_for_each_document_type(tmp_path, monkeypatch, kind):
    name = "security-review"
    target = document_path(tmp_path, kind, name, must_exist=False)
    original = validate_document_files(kind, sample_files(kind), name)
    publish_artifact(str(target), original, single_file=kind == "playbook")
    validate_document(tmp_path, kind, name)
    def complete(prompt, *args):
        assert "Document the unknowns" in prompt
        files = sample_files(kind)
        markdown = next(filename for filename in files if filename.endswith(".md"))
        files[markdown] += "\nAdditional evidence was not available.\n"
        return files, "Added the evidence limitation."
    monkeypatch.setattr(generation, "_complete", complete)
    generation.refine_artifact(target, [{"role": "user", "content": "Document the unknowns"}], {}, document_fingerprint(target, kind),
                               "http://localhost:8080", None, "own-model", kind=kind)
    assert validation_report(tmp_path, kind, name)["outdated"]
    assert validate_document(tmp_path, kind, name)["status"] == "passed"


def test_rag_chunks_are_derived_from_source_and_stale_chunks_fail(tmp_path):
    files = sample_files("rag_document")
    files["document.md"] += "\n" + ("This is recorded evidence. " * 300)
    files["chunks.jsonl"] = '{"text":"invented by the model"}'
    generated = validate_document_files("rag_document", files, "security-review")
    chunks = [json.loads(line) for line in generated["chunks.jsonl"].splitlines()]
    assert len(chunks) > 1
    assert len({chunk["id"] for chunk in chunks}) == len(chunks)
    assert all(chunk["text"] in files["document.md"] and len(chunk["text"]) <= 1800 for chunk in chunks)
    assert generated["chunks.jsonl"] == validate_document_files("rag_document", generated, "security-review")["chunks.jsonl"]
    path = document_path(tmp_path, "rag_document", "security-review", must_exist=False)
    publish_artifact(str(path), generated)
    (path / "document.md").write_text("Changed source")
    assert validate_document(tmp_path, "rag_document", "security-review")["status"] == "failed"


@pytest.mark.parametrize("kind,change", [
    ("markdown", {"outside.py": "pass"}),
    ("markdown", {"../outside.md": "content"}),
    ("skill", {"SKILL.md": "# Missing metadata"}),
    ("skill", {"SKILL.md": "---\nname: wrong-name\ndescription: Review\n---\nInstructions"}),
    ("skill", {"scripts/run.py": "pass"}),
    ("rag_document", {"metadata.json": '{"title":"Review","summary":"Review","tags":"invalid"}'}),
    ("template", {"README.md": "No variables documented"}),
    ("structured_data", {"data.json": "not JSON"}),
    ("structured_data", {"data.json": "[]"}),
])
def test_invalid_document_contracts_are_rejected(kind, change):
    with pytest.raises(ValueError):
        validate_document_files(kind, {**sample_files(kind), **change}, "security-review")


@pytest.fixture
def document_app(tmp_path, monkeypatch):
    import app
    monkeypatch.setattr(app, "PLUGINS_DIR", str(tmp_path / "plugins"))
    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(app, "_plugin_jobs", {})
    monkeypatch.setattr(app, "_plugin_generation_targets", set())
    monkeypatch.setattr(app, "_analysis_jobs", {"analysis_original": {"job_id": "analysis_original", "run_id": "run_test",
        "status": "success", "response": "# Analysis\nThe captured logs lack timestamps."}})
    monkeypatch.setattr(app, "pi_command", lambda: ["node", "generate.mjs"])
    queued = []
    class Thread:
        def __init__(self, target, args=(), **kwargs):
            self.target, self.args = target, args
        def start(self):
            queued.append(lambda: self.target(*self.args))
    monkeypatch.setattr(app.threading, "Thread", Thread)
    return app, queued


@pytest.mark.parametrize("kind", sorted(generation.PI_DOCUMENT_KINDS))
def test_create_from_analysis_preview_export_and_conversation(document_app, monkeypatch, kind):
    app, queued = document_app
    client = app.app.test_client()
    def complete(prompt, *args):
        if "source_material" in prompt:
            assert "captured logs lack timestamps" in prompt
            assert "Include actionable guidance" in prompt
        else:
            assert "Keep the same content" in prompt
        return sample_files(kind), "Document created"
    monkeypatch.setattr(generation, "_complete", complete)
    started = client.post("/api/scaffolding/generate", json={"run_id": "run_test", "analysis_job_id": "analysis_original",
        "asset_name": "security-review", "kind": kind, "model": "own-model", "instructions": "Include actionable guidance"})
    assert started.status_code == 200
    queued.pop(0)()
    job = app._plugin_jobs[started.get_json()["job_id"]]
    assert job["status"] == "success", job
    base = f"/api/artifacts/{kind}/security-review"
    detail = client.get(base)
    assert detail.status_code == 200
    assert detail.get_json()["validation"]["status"] == "passed"
    download = client.get(base + "/download")
    assert download.status_code == 200
    with zipfile.ZipFile(io.BytesIO(download.data)) as archive:
        assert "security-review/PROVENANCE.md" in archive.namelist()
        for filename in sample_files(kind):
            assert f"security-review/{filename}" in archive.namelist()
    listing = client.get("/api/plugins").get_json()["artifacts"]
    assert any(entry["kind"] == kind and entry["name"] == "security-review" for entry in listing)
    conversation = client.get(base + "/conversation").get_json()
    assert conversation["check_label"] == "Validate"
    followup = client.post(base + "/conversation", json={"prompt": "Keep the same content", "revision": conversation["revision"],
        "artifact_sha256": conversation["artifact_sha256"]})
    assert followup.status_code == 202
    assert client.post(base + "/validate").status_code == 409
    queued.pop(0)()
    assert client.get(base + "/conversation").get_json()["can_test"]
    assert client.post(base + "/validate").get_json()["status"] == "passed"


def test_source_job_and_kind_are_validated(document_app):
    app, queued = document_app
    client = app.app.test_client()
    payload = {"run_id": "run_other", "analysis_job_id": "analysis_original", "asset_name": "doc", "kind": "markdown", "model": "own-model"}
    assert client.post("/api/scaffolding/generate", json=payload).status_code == 400
    payload.update(run_id="run_test", kind="unknown")
    assert client.post("/api/scaffolding/generate", json=payload).status_code == 400
    assert not queued
    assert client.get("/api/artifacts/unknown/security-review/download").status_code == 400


@pytest.mark.parametrize("label,expected", [("markdown playbook", "playbook"), ("Markdown document", "markdown"),
    ("Agent skill", "skill"), ("RAG document", "rag_document"), ("Reusable template", "template"), ("Structured JSON", "structured_data")])
def test_recommendation_type_inference(label, expected):
    assert infer_kind(None, f"**Type**: {label}") == expected


def test_generation_dialog_contains_all_artifact_choices(document_app):
    app, _ = document_app
    response = app.app.test_client().get("/")
    assert response.status_code == 200
    options = response.data.split(b'id="asset-kind-select"', 1)[1].split(b'</select>', 1)[0]
    for kind in generation.PI_ARTIFACT_KINDS:
        assert f'value="{kind}"'.encode() in options


def test_generated_mcp_tool_bundle_from_analysis(document_app, monkeypatch, tmp_path):
    app, queued = document_app
    model_files = {
        "manifest.json": json.dumps({"name": "evidence-review", "description": "Summarize supplied local logs", "command": "python3",
                                     "base_args": ["review.py"], "allow_args": True, "capability": "local_files", "requires_commands": []}),
        "review.py": "import json, sys\nfrom pathlib import Path\nprint(json.dumps({'lines': len(Path(sys.argv[1]).read_text().splitlines())}))\n",
        "README.md": "Summarize supplied local logs.",
        "tests/suite.json": json.dumps({"version": 1, "template": "python-files", "cases": [
            {"name": "launch", "args": ["--help"], "exit_code": 1, "stderr_contains": ["FileNotFoundError"]},
            {"name": "known log", "args": ["{artifact}/tests/fixtures/sample.log"], "exit_code": 0, "stdout_json": {"lines": 2}},
            {"name": "invalid", "args": ["missing.log"], "exit_code": 1, "stderr_contains": ["FileNotFoundError"]}]}),
        "tests/fixtures/sample.log": "first\nsecond\n",
    }
    monkeypatch.setattr(generation, "_complete", lambda *args, **kwargs: (model_files, "Created log summarizer"))
    monkeypatch.setattr(app, "PLUGINS_DIR", str(tmp_path / "plugins"))
    monkeypatch.setattr(app, "_plugin_mcp_tools_dir", lambda: str(tmp_path / "plugins" / "mcp_tools"))
    response = app.app.test_client().post("/api/scaffolding/generate", json={
        "run_id": "run_test", "analysis_job_id": "analysis_original", "asset_name": "evidence-review",
        "kind": "mcp_tool", "model": "own-model",
    })
    assert response.status_code == 200, response.get_json()
    queued.pop(0)()
    job = app._plugin_jobs[response.get_json()["job_id"]]
    assert job["status"] == "success", job
    target = tmp_path / "plugins" / "mcp_tools" / "evidence-review"
    manifest = json.loads((target / "manifest.json").read_text())
    assert manifest["base_args"] == ["review.py"]
    assert (target / "review.py").read_text() == model_files["review.py"]
    assert (target / "tests/suite.json").is_file()
    assert "evidence-review" in {entry["folder"] for entry in app.app.test_client().get("/api/plugins").get_json()["mcp_tools"]}


def test_tool_rejects_incomplete_model_bundle():
    with pytest.raises(ValueError):
        from generated_artifacts import validate_tool_files
        validate_tool_files({"config.json": '{"operation":"text_counts"}',
                             "tool.py": "print('untrusted')"}, require_tests=True, expected_name="reader", local_files_only=True)


def test_generation_prompt_supports_multiple_tool_capabilities():
    assert "local_files" in generation.TOOL_PROMPT
    assert "host_commands" in generation.TOOL_PROMPT
    assert "network" in generation.TOOL_PROMPT


@pytest.mark.parametrize("kind", ["markdown", "playbook", "mcp_tool"])
def test_delete_library_artifact_is_scoped_and_revision_checked(document_app, kind):
    import gen_tool_tests
    app, _ = document_app
    client = app.app.test_client()
    name = "temporary_sample"
    target = Path(app._plugin_target_path(kind, name))
    target.parent.mkdir(parents=True, exist_ok=True)
    root = Path(app.PLUGINS_DIR)
    sibling = target.parent / "other"
    sibling.write_text("keep")
    if kind == "mcp_tool":
        target.mkdir()
        (target / "manifest.json").write_text(json.dumps({"name": name}))
        sidecar = root / "reviews" / f"{name}.json"
    elif kind == "playbook":
        target.write_text("# Notes")
        sidecar = target.with_name(f"{name}.PROVENANCE.md")
    else:
        target.mkdir()
        (target / "document.md").write_text("# Sample")
        sidecar = root / "validation_results" / kind / f"{name}.json"
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text("{}")
    api = f"/api/artifacts/{kind}/{name}"
    detail = client.get(f"/api/plugins/mcp-tools/{name}/files" if kind == "mcp_tool" else api)
    headers = {"If-Match": '"' + detail.json["artifact_sha256"] + '"'}
    assert client.delete(api, headers={"If-Match": '"stale"'}).status_code == 412
    app._plugin_generation_targets.add(str(target))
    assert client.delete(api, headers=headers).status_code == 409
    app._plugin_generation_targets.clear()
    if kind == "mcp_tool":
        run = gen_tool_tests.TestRun(root, name)
        assert client.delete(api, headers=headers).status_code == 409
        run.finish("canceled")
    assert target.exists() and sidecar.exists()
    assert client.delete(api, headers=headers).status_code == 200
    assert not target.exists() and not sidecar.exists()
    assert sibling.read_text() == "keep"
    if kind == "mcp_tool":
        assert run.path.exists()
