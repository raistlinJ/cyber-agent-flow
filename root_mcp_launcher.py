#!/usr/bin/python3
"""Fixed, operator-installed root launcher for CAF's composite MCP server.

This file is copied to /usr/local/sbin/caf-root-mcp by the installer.  The
participant may invoke that one sudo command, but cannot choose root code,
network scope, or a larger tool timeout.  Browser input never becomes argv.
"""

from __future__ import annotations

import json
import ipaddress
import os
from pathlib import Path
import re
import stat
import sys


CONFIG = Path("/etc/caf/root-mcp.json")
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
MAX_CANDIDATE_BYTES = 65_536


def trusted_path(path: Path, *, directory: bool, owner: int = 0) -> Path:
    """Reject user-writable path components, including symlink destinations."""
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Root MCP path must be absolute without parent traversal")
    resolved = path.resolve(strict=True)
    for candidate in (path, resolved):
        for component in (candidate, *candidate.parents):
            info = component.lstat()
            if stat.S_ISLNK(info.st_mode):
                if component != path or info.st_uid != owner:
                    raise ValueError("Root MCP path has an unsafe symlink")
                # Final venv-Python symlinks are normal. Their target and all
                # target parents are checked in the resolved-path pass.
                continue
            if info.st_uid != owner or info.st_mode & 0o022:
                raise ValueError("Root MCP path is not root-owned and write-protected")
    info = resolved.stat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode):
        raise ValueError("Root MCP path has the wrong file type")
    # Preserve a validated venv entry point. Executing the resolved system
    # interpreter would bypass the root-owned venv's installed packages.
    return path


def _policy(value: object) -> dict:
    if not isinstance(value, dict) or set(value) != {"allow", "disallow"}:
        raise ValueError("Root MCP policy must contain allow and disallow lists")
    for key in ("allow", "disallow"):
        rows = value[key]
        if (not isinstance(rows, list) or len(rows) > 64 or
                any(not isinstance(item, str) or not _target(item) for item in rows)
                or len(rows) != len(set(rows))):
            raise ValueError("Root MCP policy contains an invalid target")
    if not value["allow"]:
        raise ValueError("Root MCP policy needs an explicit lab allowlist")
    return value


def _target(value: str) -> bool:
    if not value or len(value) > 253 or value == "*" or any(c.isspace() for c in value):
        return False
    try:
        ipaddress.ip_network(value, strict=False)
        return True
    except ValueError:
        return ("/" not in value and "." in value and
                all(HOST_LABEL.fullmatch(label) for label in value.split(".")))


def settings(path: Path = CONFIG, *, owner: int = 0) -> dict:
    config = trusted_path(path, directory=False, owner=owner)
    if config.stat().st_size > 16_384:
        raise ValueError("Root MCP configuration is too large")
    value = json.loads(config.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {
            "engine", "python", "network_policy", "max_tool_timeout_seconds", "run_base"}:
        raise ValueError("Root MCP configuration has unexpected fields")
    engine = trusted_path(Path(value["engine"]), directory=True, owner=owner)
    python = trusted_path(Path(value["python"]), directory=False, owner=owner)
    run_base = trusted_path(Path(value["run_base"]), directory=True, owner=owner)
    for name in ("mcp_composite.py", "mcp_kali.py", "kali_tools.default.json",
                 "evidence_artifacts.py", "evidence_server.py"):
        trusted_path(engine / name, directory=False, owner=owner)
    if not os.access(python, os.X_OK):
        raise ValueError("Root MCP Python is not executable")
    timeout = value["max_tool_timeout_seconds"]
    if type(timeout) is not int or not 1 <= timeout <= 3_600:
        raise ValueError("Root MCP maximum tool timeout is invalid")
    return {"engine": engine, "python": python, "run_base": run_base,
            "network_policy": _policy(value["network_policy"]),
            "max_tool_timeout_seconds": timeout}


def launch_environment(config: dict, incoming: dict[str, str], *, owner: int = 0) -> tuple[dict, Path]:
    run_id = incoming.get("MCP_CURRENT_RUN_ID", "")
    if not RUN_ID.fullmatch(run_id):
        raise ValueError("Invalid CAF run identifier")
    try:
        requested_policy = _policy(json.loads(incoming["MCP_NETWORK_POLICY"]))
    except (KeyError, ValueError) as exc:
        raise ValueError("Participant network policy is missing or invalid") from exc
    if any(set(requested_policy[key]) != set(config["network_policy"][key])
           for key in ("allow", "disallow")):
        raise ValueError("Participant network policy differs from the operator allowlist")
    try:
        timeout = int(incoming["MCP_TOOL_TIMEOUT"])
    except (KeyError, ValueError) as exc:
        raise ValueError("Participant tool timeout is missing or invalid") from exc
    if not 1 <= timeout <= config["max_tool_timeout_seconds"]:
        raise ValueError("Participant tool timeout exceeds the operator limit")
    raw = incoming.get("CAF_EVAL_GENERATED_TOOLS", "")
    if not raw or len(raw.encode("utf-8")) > MAX_CANDIDATE_BYTES:
        raise ValueError("Generated-tool manifest is missing or oversized")
    try:
        candidates = json.loads(raw)
    except ValueError as exc:
        raise ValueError("Generated-tool manifest is not JSON") from exc
    if (not isinstance(candidates, list) or len(candidates) > 3 or
            any(not isinstance(item, dict) or item.get("kind") != "tool" for item in candidates)):
        raise ValueError("Only validated declarative tool candidates are allowed")
    base = config["run_base"] / run_id
    base.mkdir(mode=0o700, exist_ok=True)
    trusted_path(base, directory=True, owner=owner)
    base.chmod(0o700)
    environment = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "HOME": "/root", "USER": "root", "LOGNAME": "root", "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "CAF_ROOT_MCP_RUN_BASE": str(base),
        "CAF_TOOLS_CONFIG_PATH": str(config["engine"] / "kali_tools.default.json"),
        "CAF_EVAL_GENERATED_TOOLS": raw,
        "MCP_CURRENT_RUN_ID": run_id,
        "MCP_NETWORK_POLICY": json.dumps(config["network_policy"], separators=(",", ":")),
        "MCP_TOOL_TIMEOUT": str(timeout),
    }
    return environment, base


def main(argv: list[str] | None = None) -> None:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments not in ([], ["--preflight"]):
        raise SystemExit("Usage: caf-root-mcp [--preflight]")
    if os.geteuid() != 0:
        raise SystemExit("Root MCP launcher must run through the operator-installed sudo rule")
    try:
        config = settings()
        environment, _ = launch_environment(config, dict(os.environ))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(str(exc)) from None
    if arguments:
        print(json.dumps({"status": "ready", "uid": os.geteuid(),
                          "engine": str(config["engine"]),
                          "selected_generated_tools": len(json.loads(environment["CAF_EVAL_GENERATED_TOOLS"]))}))
        return
    python = str(config["python"])
    os.chdir(config["engine"])
    os.execve(python, [python, str(config["engine"] / "mcp_composite.py"),
                       str(config["engine"])], environment)


if __name__ == "__main__":
    main()
