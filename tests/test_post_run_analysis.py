import pytest

from post_run_analysis import extract_trial_helper


def test_extract_trial_helper_from_structured_analysis():
    text = """## Progress Analysis
- Finding

## Generated Trial Helper
Start with the narrowest probe.

1. Confirm reachability.
2. Record evidence from successful commands.

## Recommended Next Changes
- Keep iterating.
"""
    helper = extract_trial_helper(text)
    assert helper.startswith("Start with")
    assert "Recommended Next Changes" not in helper


@pytest.mark.parametrize("secret", [
    "Use FLAG{not-for-a-helper} as the answer.",
    "password: hunter2 is required for access.",
    "access_token=private-token should be sent.",
])
def test_generated_helper_rejects_answer_like_secrets(secret):
    with pytest.raises(ValueError, match="secret material"):
        extract_trial_helper("## Generated Trial Helper\n" + secret)


def test_standalone_brief_does_not_depend_on_trial_helper(tmp_path, monkeypatch):
    import json
    import sys
    from pathlib import Path
    from types import SimpleNamespace
    from post_run_analysis import run

    def analyze(*args, analysis_outputs, draft_callback, **kwargs):
        assert analysis_outputs == ["progress_analysis", "tooling_assets"]
        draft_callback("Original model draft")
        return {"response": "Recommendations from the model"}
    monkeypatch.setitem(sys.modules, "app", SimpleNamespace(
        _perform_llm_analysis=analyze, _atomic_write_text=lambda path, text: Path(path).write_text(text)))
    source, output = tmp_path / "input.json", tmp_path / "analysis.json"
    source.write_text(json.dumps({
        "run_id": "test", "transcript": "Evidence", "annotations": "", "tool_calls": [],
        "metadata": {}, "model": {"provider": "openai", "name": "fixture", "url": "https://example.invalid",
                                  "ssl_verify": True, "api_key_env": ""},
    }))
    draft = tmp_path / "draft.md"
    run(source, output, include_trial_helper=False, draft_path=draft)
    assert draft.read_text() == "Original model draft"
    saved = json.loads(output.read_text())
    assert saved["analysis"] == "Recommendations from the model"
    assert "helper" not in saved


def test_private_artifact_reaches_brief_only_analysis(tmp_path, monkeypatch):
    import json
    import sys
    from pathlib import Path
    from types import SimpleNamespace
    from post_run_analysis import run

    def analyze(*args, ground_truth_artifacts, analysis_outputs, **kwargs):
        assert ground_truth_artifacts == [{"name": "solution.md", "content": "Expected proof"}]
        assert "trial_helper" not in analysis_outputs
        return {"response": "Development finding"}
    monkeypatch.setitem(sys.modules, "app", SimpleNamespace(_perform_llm_analysis=analyze))
    source = tmp_path / "input.json"
    source.write_text(json.dumps({
        "run_id": "test", "transcript": "Observed proof", "annotations": "", "tool_calls": [],
        "metadata": {}, "model": {"provider": "openai", "name": "fixture", "url": "https://example.invalid",
                                  "ssl_verify": True, "api_key_env": ""},
        "ground_truth_artifacts": [{"name": "solution.md", "content": "Expected proof"}],
    }))
    output = tmp_path / "output.json"
    run(source, output, include_trial_helper=False)
    result = json.loads(output.read_text())
    assert result["ground_truth_sources"][0]["name"] == "solution.md"
    assert "Expected proof" not in output.read_text()
