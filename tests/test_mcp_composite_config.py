import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import mcp_composite
from mcp_composite import selected_tools_from_env


def test_selected_generated_tools_env_is_bounded(monkeypatch):
    monkeypatch.delenv("CAF_EVAL_GENERATED_TOOLS", raising=False)
    assert selected_tools_from_env() == []
    monkeypatch.setenv("CAF_EVAL_GENERATED_TOOLS", json.dumps([{"kind": "tool"}]))
    assert selected_tools_from_env() == [{"kind": "tool"}]
    monkeypatch.setenv("CAF_EVAL_GENERATED_TOOLS", "not-json")
    with pytest.raises(ValueError, match="valid JSON"):
        selected_tools_from_env()
    monkeypatch.setenv("CAF_EVAL_GENERATED_TOOLS", "[{}, {}, {}, {}]")
    with pytest.raises(ValueError, match="at most three"):
        selected_tools_from_env()


def test_root_composite_requires_trusted_run_base(monkeypatch):
    monkeypatch.setattr(mcp_composite.os, "geteuid", lambda: 0)
    monkeypatch.delenv("CAF_ROOT_MCP_RUN_BASE", raising=False)
    with pytest.raises(ValueError, match="trusted run base"):
        mcp_composite.load_native(Path(__file__).resolve().parents[1])


def test_root_composite_uses_trusted_run_base(monkeypatch, tmp_path):
    trusted = tmp_path / "root-owned-run"
    trusted.mkdir(mode=0o700)
    original_stat = Path.stat

    def root_owned_stat(path, *args, **kwargs):
        result = original_stat(path, *args, **kwargs)
        if path == trusted:
            return SimpleNamespace(st_uid=0, st_mode=result.st_mode)
        return result

    monkeypatch.setattr(Path, "stat", root_owned_stat)
    monkeypatch.setattr(mcp_composite.os, "geteuid", lambda: 0)
    monkeypatch.setenv("CAF_ROOT_MCP_RUN_BASE", str(trusted))
    monkeypatch.delenv("CAF_TOOLS_CONFIG_PATH", raising=False)
    mcp_composite.load_native(Path(__file__).resolve().parents[1])
    assert mcp_composite.os.environ["CAF_RUN_BASE_DIR"] == str(trusted)
