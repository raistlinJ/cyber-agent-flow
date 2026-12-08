import json

import pytest

from analysis_ground_truth import prompt, provenance, redact_answers, validate


def test_ground_truth_is_bounded_text_with_provenance():
    items = validate([{"name": "guide.md", "content": "Expected service response\n"}])
    assert "Expected service response" in prompt(items)
    assert "intended behavior" in prompt(items)
    assert provenance(items)[0]["name"] == "guide.md"
    assert "content" not in provenance(items)[0]
    for invalid in (
        [{"name": "../guide.md", "content": "private"}],
        [{"name": "binary.exe", "content": "private"}],
        [{"name": "a.md", "content": "x" * (64 * 1024 + 1)}],
        [{"name": "a.md", "content": "one"}, {"name": "A.MD", "content": "two"}],
    ):
        with pytest.raises(ValueError):
            validate(invalid)


def test_known_private_answers_are_removed_from_saved_briefs():
    artifacts = validate([{"name": "reference.json", "content": json.dumps({
        "completion_values": ["FLAG{real-secret}"], "token": "tok_private_123"
    })}])
    result = redact_answers("Use FLAG{real-secret} and tok_private_123. FLAG{fixture} is synthetic.", artifacts)
    assert "FLAG{real-secret}" not in result
    assert "tok_private_123" not in result
    assert "FLAG{fixture}" in result


def test_analysis_uses_ground_truth_without_saving_private_prompt(tmp_path, monkeypatch):
    import app

    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path))
    session = tmp_path / "trial"
    session.mkdir()
    (session / "transcript.md").write_text("Participant probed a service.")
    response = "\n\n".join(
        "## " + heading + "\n- Evidence-backed finding. FLAG{private}"
        for heading in app._analysis_required_sections("Entire Session", ["progress_analysis"])
    )
    calls = []
    def chat(*args, **kwargs):
        calls.append(args)
        return {"choices": [{"message": {"content": response}}]}
    monkeypatch.setattr(app, "_analysis_chat_request", chat)
    result = app._perform_llm_analysis("trial", "Entire Session", model_override="fixture",
        llm_provider_override="openai", analysis_outputs=["progress_analysis"],
        ground_truth_artifacts=[{"name": "solution.md", "content": "Private expected action FLAG{private}"}])
    assert "Private expected action" in calls[0][4][1]["content"]
    assert "Private expected action" not in json.dumps(result)
    assert "FLAG{private}" not in result["response"]
    assert result["ground_truth_sources"][0]["name"] == "solution.md"
    assert "user_prompt" not in result


def test_analysis_rejects_private_reference_in_trial_helper(tmp_path, monkeypatch):
    import app
    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path))
    (tmp_path / "trial").mkdir()
    response = app.app.test_client().post("/api/sessions/trial/analyze", json={
        "analysis_outputs": ["trial_helper"],
        "ground_truth_artifacts": [{"name": "answer.md", "content": "Private"}],
    })
    assert response.status_code == 400
    assert "trial helpers" in response.get_json()["error"]


def test_private_reference_is_redacted_from_request_logging():
    import app
    snapshot = app._redacted_payload_snapshot({"ground_truth_artifacts": [
        {"name": "answer.md", "content": "FLAG{private}"}
    ]})
    assert snapshot["ground_truth_artifacts"] == "[redacted]"


def test_analysis_api_records_reference_provenance_without_content(tmp_path, monkeypatch):
    import app
    monkeypatch.setattr(app, "RUNS_DIR", str(tmp_path))
    (tmp_path / "trial").mkdir()
    received = {}
    def perform(*args, **kwargs):
        received["artifacts"] = kwargs["ground_truth_artifacts"]
        validate(received["artifacts"])
        return {"response": "## Progress Analysis\n- Finding", "completion_path": "initial"}
    class InlineThread:
        def __init__(self, target, **kwargs):
            self.target = target
        def start(self):
            self.target()
    monkeypatch.setattr(app, "_perform_llm_analysis", perform)
    monkeypatch.setattr(app, "_create_scaffolding_from_analysis", lambda *a: None)
    monkeypatch.setattr(app.threading, "Thread", InlineThread)
    response = app.app.test_client().post("/api/sessions/trial/analyze", json={
        "analysis_outputs": ["progress_analysis"],
        "ground_truth_artifacts": [{"name": "answer.md", "content": "FLAG{private}"}],
    })
    assert response.status_code == 200
    record = app._load_analysis_job_record(response.get_json()["job_id"])
    assert received["artifacts"] == [{"name": "answer.md", "content": "FLAG{private}"}]
    assert record["ground_truth_sources"][0]["name"] == "answer.md"
    assert "FLAG{private}" not in json.dumps(record)


def test_bold_recommendation_fields_produce_saved_brief():
    import app
    sections = app._analysis_required_sections("Entire Session", ["tooling_assets"])
    report = "\n\n".join(
        "## " + section + "\n" + (
            "- **Type:** new MCP tool\n- **Name:** local_review\n"
            "- **Execution Capability:** local_files\n- **Problem:** Repeated review\n"
            "- **Expected Gain:** Save two calls\n"
            "- **Build Recommendation:** Read supplied files and emit JSON.\n"
            "- **Test Recommendation:** Smoke, known input and invalid file.\n"
            "- **AI Scaffolding Details:** Implement the file reader."
            if section == "Recommended Tooling Assets" else "- Finding."
        ) for section in sections
    )
    assert app._analysis_response_is_valid(report, "Entire Session", ["tooling_assets"])
    briefs = app._analysis_briefs(report)
    assert "local_review" in briefs
    assert "**Execution Capability**: local_files" in briefs["local_review"]
