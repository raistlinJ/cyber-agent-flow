import json
import os
from pathlib import Path

import pytest

import root_mcp_launcher as launcher
from scripts.install_root_mcp_launcher import sudoers_text


def test_root_policy_accepts_pinned_lab_names_and_networks():
    policy = {"allow": ["10.12.206.0/24", "10.254.200.10/32", "vault.internal.example.test"],
              "disallow": []}
    assert launcher._policy(policy) == policy
    for invalid in ("*", "example.com/other", "bad..example", "foo bar.example", "../etc"):
        with pytest.raises(ValueError):
            launcher._policy({"allow": [invalid], "disallow": []})


def test_requested_policy_and_timeout_cannot_expand_root_scope(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "trusted_path", lambda path, **_: Path(path))
    config = {"run_base": tmp_path, "engine": Path("/opt/caf"),
              "network_policy": {"allow": ["10.12.206.0/24", "vault.internal.example.test"],
                                 "disallow": []},
              "max_tool_timeout_seconds": 600}
    request = {"MCP_CURRENT_RUN_ID": "trial-001", "MCP_TOOL_TIMEOUT": "600",
               "MCP_NETWORK_POLICY": json.dumps(config["network_policy"]),
               "CAF_EVAL_GENERATED_TOOLS": "[]"}
    environment, directory = launcher.launch_environment(config, request)
    assert directory == tmp_path / "trial-001"
    assert environment["MCP_NETWORK_POLICY"] == json.dumps(config["network_policy"], separators=(",", ":"))
    assert environment["CAF_ROOT_MCP_RUN_BASE"] == str(directory)
    assert "PYTHONPATH" not in environment
    with pytest.raises(ValueError, match="policy is missing or invalid"):
        launcher.launch_environment(config, dict(request, MCP_NETWORK_POLICY=json.dumps({"allow": ["*"], "disallow": []})))
    with pytest.raises(ValueError, match="policy differs"):
        launcher.launch_environment(config, dict(request, MCP_NETWORK_POLICY=json.dumps({"allow": ["10.12.206.0/24"], "disallow": []})))
    with pytest.raises(ValueError, match="timeout exceeds"):
        launcher.launch_environment(config, dict(request, MCP_TOOL_TIMEOUT="601"))
    with pytest.raises(ValueError, match="run identifier"):
        launcher.launch_environment(config, dict(request, MCP_CURRENT_RUN_ID="../escape"))


def test_root_path_rejects_world_writable_parent():
    with pytest.raises(ValueError, match="root-owned and write-protected"):
        launcher.trusted_path(Path("/tmp"), directory=True)


def test_generated_tool_manifest_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "trusted_path", lambda path, **_: Path(path))
    config = {"run_base": tmp_path, "engine": Path("/opt/caf"),
              "network_policy": {"allow": ["10.12.206.0/24"], "disallow": []},
              "max_tool_timeout_seconds": 600}
    request = {"MCP_CURRENT_RUN_ID": "trial-001", "MCP_TOOL_TIMEOUT": "600",
               "MCP_NETWORK_POLICY": json.dumps(config["network_policy"]),
               "CAF_EVAL_GENERATED_TOOLS": json.dumps([{"kind": "tool"}] * 4)}
    with pytest.raises(ValueError, match="Only validated"):
        launcher.launch_environment(config, request)
    request["CAF_EVAL_GENERATED_TOOLS"] = "x" * (launcher.MAX_CANDIDATE_BYTES + 1)
    with pytest.raises(ValueError, match="oversized"):
        launcher.launch_environment(config, request)


def test_sudo_rule_names_only_fixed_launcher(monkeypatch):
    monkeypatch.setattr("scripts.install_root_mcp_launcher.pwd.getpwnam", lambda _: object())
    text = sudoers_text("participant")
    assert "NOPASSWD: /usr/local/sbin/caf-root-mcp" in text
    assert "env_keep" in text
    assert "!use_pty" in text
    assert "/bin/sh" not in text
    with pytest.raises(ValueError, match="unsafe"):
        sudoers_text("participant ALL=(ALL)")
