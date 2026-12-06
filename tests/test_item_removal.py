"""Individual deletion keeps sibling analyses, library files, and test evidence independent."""
from pathlib import Path

import pytest

import app
from gen_tool_tests import TestRun as FixtureRun, write_report


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(app, "PLUGINS_DIR", str(tmp_path / "plugins"))
    monkeypatch.setattr(app, "_analysis_jobs", {})
    monkeypatch.setattr(app, "_plugin_jobs", {})
    return app.app.test_client()


def analysis(job_id, instruction="Count lines"):
    response = ("- Type: markdown document\n- Name: notes\n- Problem: manual review\n"
                "- Expected Gain: save time\n- AI Scaffolding Details: " + instruction)
    app._write_analysis_job_record("run", job_id, {"job_id": job_id, "run_id": "run", "status": "success", "response": response})
    app._create_scaffolding_from_analysis("run", response)


def test_remove_recommendation_then_analysis(client):
    analysis("one")
    analysis("two")
    url = "/api/sessions/run/scaffolding"
    def briefs(job=None):
        return client.get(url, query_string={"analysis_job_id": job} if job else {}).json["assets"]
    header = {"If-Match": '"' + briefs("one")[0]["brief_sha256"] + '"'}
    delete = url + "/notes?analysis_job_id=one"
    assert client.delete(delete).status_code == 412
    assert client.delete(delete, headers=header).status_code == 200
    assert not briefs("one") and briefs("two") and briefs()
    payload = {"run_id": "run", "asset_name": "notes", "model": "model", "recommendation_analysis_id": "one"}
    assert client.post("/api/scaffolding/generate", json=payload).status_code == 404
    assert client.get("/api/analysis/jobs/one").json["response"]
    assert client.delete("/api/analysis/jobs/two").status_code == 200
    assert not briefs() and client.get("/api/analysis/jobs/two").status_code == 404
    assert not (Path(app.RUNS_DIR) / "run/analysis_jobs/two.md").exists()
    assert client.get("/api/analysis/jobs/one").status_code == 200
    payload.pop("recommendation_analysis_id")
    assert client.post("/api/scaffolding/generate", json=payload).status_code == 404
    analysis("new")
    assert briefs("new") and briefs() and not briefs("one")


def test_remove_session_only_brief_and_cancel_before_deletion(client):
    path = Path(app.RUNS_DIR) / "run/scaffolding/manual/CLAUDE_PROMPT.md"
    path.parent.mkdir(parents=True)
    path.write_text("Write a note.")
    url = "/api/sessions/run/scaffolding"
    digest = client.get(url).json["assets"][0]["brief_sha256"]
    assert client.delete(url + "/manual", headers={"If-Match": f'"{digest}"'}).status_code == 200
    assert client.get(url).json["assets"] == []
    app._analysis_jobs["active"] = {"job_id": "active", "run_id": "run", "status": "running"}
    assert client.delete("/api/analysis/jobs/active").status_code == 409
    assert client.post("/api/analysis/jobs/active/cancel").status_code == 200
    assert client.delete("/api/analysis/jobs/active").status_code == 200
    assert not app._update_analysis_job_state("run", "active", status="success", response="late")
    assert not app._mark_analysis_job_cancelled("run", "active")


def test_remove_test_report_by_id_even_after_tool_removed(client):
    root = Path(app.PLUGINS_DIR)
    tool = root / "mcp_tools/sample"
    tool.mkdir(parents=True)
    first = FixtureRun(root, "sample")
    base = "/api/plugins/mcp-tools/sample/tests"
    def url(run):
        return base + "/" + run.report["test_id"]
    assert client.delete(url(first)).status_code == 409
    first.finish("passed")
    approval = root / "reviews/sample.json"
    write_report(approval, {"test_id": first.report["test_id"]})
    other = FixtureRun(root, "sample")
    other.finish("failed")
    assert client.delete(url(first)).status_code == 200 and not approval.exists()
    assert tool.is_dir()
    tool.rmdir()
    assert client.get("/api/plugins/test-reports").json["reports"] == [{"tool": "sample", "test_id": other.report["test_id"]}]
    assert client.get(base, query_string={"test_id": other.report["test_id"]}).json["outdated"]
    assert client.delete(url(other)).status_code == 200
    assert client.delete(url(other)).status_code == 404
    assert client.delete(base + "/invalid").status_code == 400
    assert client.get("/api/plugins/test-reports").json == {"reports": []}


def test_remove_generation_row_preserves_record(client):
    record = {"job_id": "gen", "run_id": "run", "asset_name": "notes", "safe_name": "notes", "kind": "markdown", "generation_backend": "pi", "status": "failed"}
    app._write_plugin_job_record("run", "gen", record)
    url = "/api/sessions/run/artifact-generation/gen/tracking"
    assert client.get("/api/plugins/generation-summary").json["jobs"]
    assert client.delete(url).status_code == 200
    assert client.get("/api/plugins/generation-summary").json["jobs"] == []
    assert client.get("/api/sessions/run/artifact-generation/gen").json["status"] == "failed"
