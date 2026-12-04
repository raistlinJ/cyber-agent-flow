#!/usr/bin/env python3
"""Install the fixed CAF root MCP command for an isolated participant VM.

Run as root only after placing a matching, root-owned CAF checkout and Python
environment on the participant.  The sudo rule grants one fixed launcher to one
participant account; it never accepts a browser-supplied command or policy.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from root_mcp_launcher import _policy, trusted_path  # noqa: E402


LAUNCHER = Path("/usr/local/sbin/caf-root-mcp")
CONFIG = Path("/etc/caf/root-mcp.json")
SUDOERS = Path("/etc/sudoers.d/caf-root-mcp")
RUN_BASE = Path("/var/lib/caf-root-mcp/runs")
USER = re.compile(r"[a-z_][a-z0-9_-]{0,31}\Z")


def _atomic(path: Path, content: bytes, mode: int) -> None:
    path.parent.mkdir(mode=0o700 if path.parent == CONFIG.parent else 0o755, parents=True, exist_ok=True)
    trusted_path(path.parent, directory=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".caf-root-mcp-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chown(temporary, 0, 0)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def sudoers_text(participant: str) -> str:
    if not USER.fullmatch(participant):
        raise ValueError("Participant account has an unsafe sudoers name")
    pwd.getpwnam(participant)
    return (
        'Defaults!/usr/local/sbin/caf-root-mcp env_keep += '
        '"CAF_EVAL_GENERATED_TOOLS MCP_CURRENT_RUN_ID MCP_NETWORK_POLICY MCP_TOOL_TIMEOUT"\n'
        'Defaults!/usr/local/sbin/caf-root-mcp !use_pty\n'
        f'{participant} ALL=(root) NOPASSWD: /usr/local/sbin/caf-root-mcp\n'
    )


def install(args) -> dict:
    if os.geteuid() != 0:
        raise ValueError("Run the installer as root on the participant VM")
    # The installer and copied launcher must themselves come from the trusted,
    # root-owned CAF tree. Never install bytes from a participant-writable tree.
    trusted_path(Path(__file__), directory=False)
    launcher_source = trusted_path(ROOT / "root_mcp_launcher.py", directory=False)
    engine = trusted_path(Path(args.engine), directory=True)
    python = trusted_path(Path(args.python), directory=False)
    if not os.access(python, os.X_OK):
        raise ValueError("Root-owned CAF Python is not executable")
    for name in ("root_mcp_launcher.py", "mcp_composite.py", "mcp_kali.py",
                 "kali_tools.default.json", "evidence_artifacts.py", "evidence_server.py"):
        if name != "root_mcp_launcher.py":
            trusted_path(engine / name, directory=False)
    policy_source = trusted_path(Path(args.policy), directory=False)
    policy = _policy(json.loads(policy_source.read_text(encoding="utf-8")))
    if type(args.max_tool_timeout) is not int or not 1 <= args.max_tool_timeout <= 3_600:
        raise ValueError("Maximum root tool timeout must be between 1 and 3600 seconds")
    rule = sudoers_text(args.participant)
    visudo = shutil.which("visudo") or "/usr/sbin/visudo"
    if not Path(visudo).is_file():
        raise ValueError("visudo is required to validate the sudo rule")
    with tempfile.NamedTemporaryFile(mode="w", prefix="caf-sudoers-", dir="/tmp", delete=True) as preview:
        preview.write(rule)
        preview.flush()
        checked = subprocess.run([visudo, "-cf", preview.name], capture_output=True, text=True)
        if checked.returncode:
            raise ValueError("visudo rejected the fixed CAF launcher rule")
    RUN_BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    RUN_BASE.chmod(0o700)
    trusted_path(RUN_BASE, directory=True)
    CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    CONFIG.parent.chmod(0o700)
    trusted_path(CONFIG.parent, directory=True)
    trusted_path(LAUNCHER.parent, directory=True)
    trusted_path(SUDOERS.parent, directory=True)
    config = {"engine": str(engine), "python": str(python),
              "network_policy": policy, "max_tool_timeout_seconds": args.max_tool_timeout,
              "run_base": str(RUN_BASE)}
    _atomic(CONFIG, (json.dumps(config, sort_keys=True) + "\n").encode(), 0o600)
    _atomic(LAUNCHER, launcher_source.read_bytes(), 0o755)
    _atomic(SUDOERS, rule.encode(), 0o440)
    return {"status": "installed", "launcher": str(LAUNCHER),
            "config": str(CONFIG), "sudoers": str(SUDOERS),
            "participant": args.participant,
            "policy_sha256": sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--participant", required=True, help="Unprivileged CAF guest account")
    parser.add_argument("--engine", required=True, help="Matching root-owned CAF checkout")
    parser.add_argument("--python", required=True, help="Matching root-owned CAF venv Python")
    parser.add_argument("--policy", required=True, help="JSON file with exact allow/disallow lab targets")
    parser.add_argument("--max-tool-timeout", type=int, default=600)
    args = parser.parse_args()
    try:
        print(json.dumps(install(args), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
