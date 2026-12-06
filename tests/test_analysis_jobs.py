import json
import sys
import types

import pytest


def test_analysis_markdown_bundle_is_local_and_loaded_before_consumers():
    from html.parser import HTMLParser
    from urllib.parse import urlsplit
    import app

    scripts = []

    class Scripts(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag == "script" and dict(attrs).get("src"):
                scripts.append(dict(attrs)["src"])

    client = app.app.test_client()
    page = client.get("/")
    assert page.status_code == 200
    Scripts().feed(page.get_data(as_text=True))
    paths = [urlsplit(src).path for src in scripts]
    dependencies = ["/static/vendor/marked/marked.umd.js", "/static/js/analysis-markdown.js",
                    "/static/js/main.js", "/static/js/recommendations.js"]
    positions = [paths.index(path) for path in dependencies]
    assert positions == sorted(positions)
    assert not any(urlsplit(src).netloc for src in scripts if "marked" in src)
    for position in positions:
        assert "v=" in scripts[position]
        assert client.get(scripts[position]).status_code == 200


@pytest.mark.parametrize("span", ["Entire Session", "Last 10 Minutes"])
@pytest.mark.parametrize("prefix", ["", "# ", "## ", "###### "])
def test_analysis_accepts_required_markdown_headings(span, prefix):
    import app

    response = "\n\n".join(
        prefix + section + "\n- Evidence-backed finding."
        for section in app._analysis_required_sections(span, ["tooling_assets"])
    )
    assert app._analysis_response_is_valid(response, span, ["tooling_assets"])


def test_analysis_trial_helper_is_requested_and_templated():
    import app

    outputs = app._normalize_analysis_outputs(["trial_helper", "trial_helper", "unknown"])
    assert outputs == ["trial_helper"]
    sections = app._analysis_required_sections("Entire Session", outputs)
    assert "Generated Trial Helper" in sections
    prompt = app._build_system_prompt_for_analysis(
        "Entire Session", app._format_analysis_sections(sections), True, outputs
    )
    assert "fresh agent" in prompt
    assert "Never include recovered flags" in prompt


@pytest.mark.parametrize("span", ["Entire Session", "Last 5 Minutes"])
def test_tooling_recommendations_request_build_and_test_guidance(span):
    import app

    outputs = ["tooling_assets"]
    template = app._build_analysis_output_template(span, outputs)
    prompt = app._build_system_prompt_for_analysis(
        span, app._format_analysis_sections(app._analysis_required_sections(span, outputs)), True, outputs
    )
    assert "- Build Recommendation:" in template
    assert "- Test Recommendation:" in template
    assert "Build Recommendation, Test Recommendation" in prompt or "- Build Recommendation:" in prompt
    assert "known-input" in prompt


def test_tooling_analysis_rejects_asset_without_build_or_test_guidance():
    import app

    sections = app._analysis_required_sections("Entire Session", ["tooling_assets"])
    response = "\n\n".join("## " + section + "\n- Finding." for section in sections)
    response = response.replace(
        "## Recommended Tooling Assets\n- Finding.",
        "## Recommended Tooling Assets\n"
        "- Type: new MCP tool\n"
        "- Name: Log Review\n"
        "- Problem: Repeated manual review\n"
        "- Expected Gain: Save two steps\n"
        "- AI Scaffolding Details: Summarize logs.",
    )
    assert not app._analysis_response_is_valid(response, "Entire Session", ["tooling_assets"])
    response = response.replace(
        "- AI Scaffolding Details:",
        "- Build Recommendation: Accept log paths and emit JSON.\n"
        "- Test Recommendation: Check help, known input, and missing paths.\n"
        "- AI Scaffolding Details:",
    )
    assert app._analysis_response_is_valid(response, "Entire Session", ["tooling_assets"])


@pytest.mark.parametrize("invalid_passes", [0, 1, 2, 3])
def test_analysis_retry_validation(monkeypatch, tmp_path, invalid_passes):
    import app

    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path))
    run_dir = tmp_path / "run_review"
    run_dir.mkdir()
    (run_dir / "transcript.md").write_text("Operator requested a review of collected logs.")
    valid = "\n\n".join(
        "## " + section + "\n- Review finding."
        for section in app._analysis_required_sections("Entire Session")
    )
    responses = iter(["Off-format response"] * invalid_passes + [valid])
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(args)
        return {"choices": [{"message": {"content": next(responses)}}]}

    monkeypatch.setattr(app, "_analysis_chat_request", fake_chat)
    kwargs = dict(model_override="test-model", llm_provider_override="openai")
    if invalid_passes == 3:
        with pytest.raises(ValueError, match="required format"):
            app._perform_llm_analysis("run_review", "Entire Session", **kwargs)
        assert len(calls) == 3
    else:
        result = app._perform_llm_analysis("run_review", "Entire Session", **kwargs)
        assert result["response"] == valid
        assert result["completion_path"] == ["initial", "rewrite", "fallback"][invalid_passes]
        assert "api_key" not in result
        assert len(calls) == invalid_passes + 1


@pytest.mark.parametrize("kind", ["playbook", "mcp_tool"])
def test_analysis_scaffold_to_generated_artifact(monkeypatch, tmp_path, kind):
    import app

    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path / "runs"))
    recommendation = (
        "## Recommended Tooling Assets\n"
        f"- Type: {'markdown playbook' if kind == 'playbook' else 'new MCP tool'}\n"
        "- Name: Log Review\n"
        "- Problem: Repeated manual log review\n"
        "- Expected Gain: Save two manual steps\n"
        "- Build Recommendation: Accept log paths and emit a concise JSON summary.\n"
        "- Test Recommendation: Verify help, a known log summary, and a missing path error.\n"
        "- AI Scaffolding Details: Summarize local log files.\n"
        "## Recommended Next Changes\n- Review the result.\n"
    )
    app._create_scaffolding_from_analysis("run_review", recommendation)
    response = app.app.test_client().get("/api/sessions/run_review/scaffolding")
    asset, = response.get_json()["assets"]
    assert asset["name"] == "Log_Review"
    assert "Summarize local log files." in asset["prompt_content"]
    assert "**Build Recommendation**: Accept log paths and emit a concise JSON summary." in asset["prompt_content"]
    assert "**Test Recommendation**: Verify help, a known log summary, and a missing path error." in asset["prompt_content"]
    assert "Recommended Next Changes" not in asset["prompt_content"]
    assert app._infer_plugin_kind(None, asset["prompt_content"]) == kind

    import pi_generation

    generated = "# Log Review\n\nRead the supplied logs."
    bundle = ({
        "manifest.json": json.dumps({"name": "review-tool", "description": "Summarize supplied log files", "command": "python3", "base_args": ["review.py"], "allow_args": True,
                                     "capability": "local_files", "requires_commands": []}),
        "review.py": "import json, sys\nfrom pathlib import Path\nprint(json.dumps({'lines': len(Path(sys.argv[1]).read_text().splitlines())}))\n",
        "README.md": "Summarize a supplied local log file.",
        "tests/suite.json": json.dumps({"version": 1, "template": "python-files", "cases": [
            {"name": "launch", "args": ["--help"], "exit_code": 1, "stderr_contains": ["FileNotFoundError"]},
            {"name": "known log", "args": ["{artifact}/tests/fixtures/sample.log"], "exit_code": 0, "stdout_json": {"lines": 2}},
            {"name": "missing log", "args": ["missing.log"], "exit_code": 1, "stderr_contains": ["FileNotFoundError"]}]}),
        "tests/fixtures/sample.log": "one\ntwo\n",
    } if kind == "mcp_tool" else {"playbook.md": generated})
    monkeypatch.setattr(pi_generation, "_complete", lambda *args, **kwargs: (bundle, "Saved"))
    target = tmp_path / ("review-tool" if kind == "mcp_tool" else "review.md")
    args = (kind, str(target), [{"role": "user", "content": asset["prompt_content"]}],
            "openai", "http://provider.test/v1", None, "test-model", True)
    if kind == "mcp_tool":
        app._perform_plugin_generation(*args)
        assert (target / "manifest.json").is_file()
        assert (target / "tests/suite.json").is_file()
    else:
        app._perform_plugin_generation(*args)
        assert target.read_text() == generated


def test_legacy_tooling_recommendations_still_create_scaffolding(monkeypatch, tmp_path):
    import app

    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path))
    app._create_scaffolding_from_analysis(
        "run_legacy",
        "## Recommended Tooling Assets\n"
        "- Type: new MCP tool\n"
        "- Name: Legacy Tool\n"
        "- Problem: Repeated steps\n"
        "- Expected Gain: Save two steps\n"
        "- AI Scaffolding Details: Automate the repeated steps.\n",
    )
    response = app.app.test_client().get("/api/sessions/run_legacy/scaffolding")
    asset, = response.get_json()["assets"]
    assert asset["name"] == "Legacy_Tool"
    assert "Automate the repeated steps." in asset["prompt_content"]


def test_analysis_scaffold_preserves_execution_capability(monkeypatch, tmp_path):
    import app
    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path))
    app._create_scaffolding_from_analysis("run_capability", (
        "- Type: new MCP tool\n- Name: batch_page_capture\n- Execution Capability: network\n"
        "- Problem: Inspecting pages one by one\n- Expected Gain: One batch call\n"
        "- Build Recommendation: Capture screenshots for explicit URLs.\n"
        "- Test Recommendation: Verify two pages and an invalid URL.\n"
        "- AI Scaffolding Details: Use Cutycapt for each authorized URL.\n"
    ))
    asset, = app.app.test_client().get("/api/sessions/run_capability/scaffolding").get_json()["assets"]
    assert "**Execution Capability**: network" in asset["prompt_content"]


@pytest.fixture(autouse=True)
def clear_analysis_jobs():
    import app

    with app._analysis_lock:
        app._analysis_jobs.clear()
    yield
    with app._analysis_lock:
        app._analysis_jobs.clear()


def test_analysis_chat_request_keeps_read_open_for_openai_compatible_provider(monkeypatch):
    import app

    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "ok"}}]}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured["timeout"] = kwargs.get("timeout")
        return FakeResponse()

    monkeypatch.setattr(app.requests, "post", fake_post)

    app._analysis_chat_request(
        "openai",
        "http://provider.test/v1",
        "token",
        "model-a",
        [{"role": "user", "content": "Analyze this."}],
    )

    assert captured["url"] == "http://provider.test/v1/chat/completions"
    assert captured["timeout"] == (app._ANALYSIS_CONNECT_TIMEOUT_SECONDS, None)


def test_analysis_chat_request_keeps_read_open_for_ollama(monkeypatch):
    import app

    captured = {}

    class FakeOllamaClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def chat(self, **kwargs):
            return {"message": {"content": "ok"}}

    fake_ollama = types.SimpleNamespace(Client=FakeOllamaClient)
    monkeypatch.setitem(sys.modules, "ollama", fake_ollama)

    app._analysis_chat_request(
        "ollama_direct",
        "http://localhost:11434",
        None,
        "model-a",
        [{"role": "user", "content": "Analyze this."}],
        ssl_verify=False,
    )

    assert captured["host"] == "http://localhost:11434"
    assert captured["timeout"].connect == app._ANALYSIS_CONNECT_TIMEOUT_SECONDS
    assert captured["timeout"].read is None
    assert captured["verify"] is False


def test_cancel_running_analysis_job_marks_record_canceled(monkeypatch, tmp_path):
    import app

    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path))
    run_id = "run_cancel_test"
    job_id = "job_cancel_test"
    run_dir = tmp_path / run_id
    run_dir.mkdir()

    record = {
        "job_id": job_id,
        "run_id": run_id,
        "status": "running",
        "status_detail": "Initial analysis pass sent to model-a; model is generating",
        "completion_path": None,
        "start_time": "2026-01-01T00:00:00",
        "last_update_time": "2026-01-01T00:00:00",
        "end_time": None,
        "model": "model-a",
    }

    with app._analysis_lock:
        app._analysis_jobs.clear()
        app._analysis_jobs[job_id] = dict(record)
    app._write_analysis_job_record(run_id, job_id, record)

    client = app.app.test_client()
    response = client.post(f"/api/analysis/jobs/{job_id}/cancel")
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["success"] is True

    with app._analysis_lock:
        live_record = app._analysis_jobs[job_id]
    assert live_record["status"] == "canceled"
    assert live_record["completion_path"] == "canceled"
    assert live_record["cancel_requested"] is True

    with open(tmp_path / run_id / app.ANALYSIS_JOBS_DIRNAME / f"{job_id}.json", "r") as f:
        stored_record = json.load(f)
    assert stored_record["status"] == "canceled"
    assert stored_record["status_detail"] == "Canceled by user; ignoring any late model response"


def test_cancel_completed_analysis_job_is_rejected(monkeypatch, tmp_path):
    import app

    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path))
    run_id = "run_complete_test"
    job_id = "job_complete_test"
    (tmp_path / run_id).mkdir()

    record = {
        "job_id": job_id,
        "run_id": run_id,
        "status": "success",
        "status_detail": "Completed via initial pass",
        "completion_path": "initial",
        "start_time": "2026-01-01T00:00:00",
        "last_update_time": "2026-01-01T00:00:01",
        "end_time": "2026-01-01T00:00:01",
    }

    with app._analysis_lock:
        app._analysis_jobs.clear()
        app._analysis_jobs[job_id] = dict(record)
    app._write_analysis_job_record(run_id, job_id, record)

    client = app.app.test_client()
    response = client.post(f"/api/analysis/jobs/{job_id}/cancel")
    payload = response.get_json()

    assert response.status_code == 409
    assert payload["success"] is False


def test_local_analysis_cases_survive_scaffolding_and_generation(monkeypatch, tmp_path):
    import app
    import pi_generation

    contract = {
        "fixtures": [{"name": "events.txt", "lines": ["ok", "", "warn"], "final_newline": False}],
        "valid": [{"name": "nonblank records", "args": ["events.txt"], "stdout_json": {"count": 2}}],
        "invalid": [{"name": "missing argument", "args": [], "exit_code": 2, "stderr_contains": ["required"]}],
    }
    block = ("- Type: new MCP tool\n- Name: count_records\n- Execution Capability: local_files\n"
             "- Problem: manual counting\n- Expected Gain: one call\n- Build Recommendation: count nonblank lines\n"
             "- Test Recommendation: " + json.dumps(contract, indent=2) +
             "\n- AI Scaffolding Details: accept one file path and output count as JSON")
    sections = app._analysis_required_sections("Entire Session", ["tooling_assets"])
    report = "\n\n".join("## " + s + "\n" + (block if s == "Recommended Tooling Assets" else "- Finding.") for s in sections)
    assert app._analysis_response_is_valid(report, "Entire Session", ["tooling_assets"])
    bad = report.replace(json.dumps(contract, indent=2), "Check some files.")
    attempts = []
    def draft(block, error):
        if attempts:
            assert '../events.txt' in block
        attempts.append(error)
        assert "Name: count_records" in block
        return json.dumps(contract).replace("events.txt", "../events.txt") if len(attempts) == 1 else json.dumps(contract)

    report = app.complete_local_briefs(bad, draft)
    assert len(attempts) == 2
    assert "safe" in attempts[1]
    assert "Check some files." not in report
    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path))
    app._create_scaffolding_from_analysis("analysis_run", report)
    brief = app.app.test_client().get("/api/sessions/analysis_run/scaffolding").get_json()["assets"][0]["prompt_content"]
    calls = []
    def generate(prompt, *args, **kwargs):
        calls.append(prompt)
        files = {"tool.py": "print('test')"}
        if len(calls) == 1:
            files["tests/suite.json"] = "{}"  # A model cannot replace the oracle.
        return files, "Count nonblank records"

    monkeypatch.setattr(pi_generation, "_complete", generate)
    target = tmp_path / "count_records"
    pi_generation.generate_artifact("mcp_tool", target, [{"role": "user", "content": brief}], "http://test", None, "fixture")
    assert len(calls) == 2
    assert (target / "tests/fixtures/events.txt").read_bytes() == b"ok\n\nwarn"
    cases = json.loads((target / "tests/suite.json").read_text())["cases"]
    assert [case["args"] for case in cases] == [["--help"], ["events.txt"], []]
    assert cases[1]["stdout_json"] == {"count": 2}
    assert cases[2]["exit_code"] == 2 and cases[2]["stderr_contains"] == ["required"]


@pytest.mark.parametrize('supported', [True, False])
def test_acceptance_json_mode_and_compatible_server_fallback(monkeypatch, supported):
    import app

    requests = []
    def post(url, **kwargs):
        body = dict(kwargs['json'])
        requests.append(body)
        rejected = not supported and 'response_format' in body
        return types.SimpleNamespace(status_code=400 if rejected else 200, text='unsupported response_format',
                                     raise_for_status=lambda: None, json=lambda: {'choices': []})
    monkeypatch.setattr(app.requests, 'post', post)
    app._analysis_chat_request('openai', 'https://provider.test/v1', None, 'test', [],
                               options={'json_object': True})
    assert requests[0]['response_format'] == {'type': 'json_object'}
    assert len(requests) == (1 if supported else 2)
    if not supported:
        assert 'response_format' not in requests[1]
