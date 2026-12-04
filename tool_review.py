"""Explicit, fingerprint-bound approval for generated MCP commands."""
import json
from pathlib import Path
import shutil

from gen_tool_tests import fingerprint, latest_report, tool_path, write_report
from generated_artifacts import validate_tool_files


def _requirements(artifact):
    manifest = json.loads((artifact / "manifest.json").read_text(encoding="utf-8"))
    return [command for command in manifest.get("requires_commands", []) if shutil.which(command) is None]


def review_status(plugins_dir, name):
    artifact = tool_path(plugins_dir, name)
    path = Path(plugins_dir) / "reviews" / f"{name}.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {"status": "pending", "missing_commands": _requirements(artifact)}
    current = fingerprint(artifact)
    report = latest_report(plugins_dir, name)
    if record.get("artifact_sha256") != current or report.get("status") != "passed" or report.get("outdated"):
        return {"status": "outdated", "missing_commands": _requirements(artifact)}
    missing = _requirements(artifact)
    if missing:
        return {"status": "missing_dependencies", "missing_commands": missing}
    return {"status": "approved", "artifact_sha256": current, "test_id": record.get("test_id")}


def approve_tool(plugins_dir, name, expected_sha256):
    artifact = tool_path(plugins_dir, name)
    current = fingerprint(artifact)
    if expected_sha256 != current:
        raise ValueError("Tool files changed. Review the current files and test results again.")
    files = {file.relative_to(artifact).as_posix(): file.read_text(encoding="utf-8")
             for file in artifact.rglob("*") if file.is_file() and file.name != "PROVENANCE.md"}
    manifest = json.loads(files["manifest.json"])
    validate_tool_files(files, require_tests=True, expected_name=name,
                        tool_runtime="capability" in manifest, local_files_only="capability" not in manifest)
    report = latest_report(plugins_dir, name)
    if report.get("status") != "passed" or report.get("outdated") or report.get("artifact_sha256") != current:
        raise ValueError("The current tool files must pass Docker fixture tests before approval.")
    missing = _requirements(artifact)
    if missing:
        raise ValueError("Required commands are unavailable: " + ", ".join(missing))
    path = Path(plugins_dir) / "reviews" / f"{name}.json"
    write_report(path, {"artifact_sha256": current, "test_id": report["test_id"]})
    return review_status(plugins_dir, name)


def validate_selected_tools(plugins_dir, config):
    """Reject unapproved generated entries and altered copies of their manifests."""
    tools = config.get("tools", [])
    names = [tool.get("name") for tool in tools]
    if len(names) != len(set(names)):
        raise ValueError("Tool names must be unique.")
    root = (Path(plugins_dir) / "mcp_tools").resolve()
    app_root = Path(__file__).resolve().parent
    for tool in tools:
        name = tool["name"]
        for value in [tool.get("command", ""), *(tool.get("base_args", []) or [])]:
            if not isinstance(value, str):
                continue
            path = Path(value)
            resolved = (path if path.is_absolute() else app_root / path).resolve()
            if resolved.is_relative_to(root) and not resolved.is_relative_to((root / name).resolve()):
                raise ValueError("Generated tool files cannot be used under another tool name.")
        if not (root / name / "manifest.json").is_file():
            continue
        if review_status(plugins_dir, name)["status"] != "approved":
            raise ValueError(f"Generated tool {name} needs a current passing test and review approval.")
        saved = json.loads((root / name / "manifest.json").read_text(encoding="utf-8"))
        base = saved.get("base_args", saved.get("args", []))
        def resolve(value):
            if value == "python3":
                return value
            candidate = root / name / value
            return str(candidate.resolve()) if candidate.is_file() and candidate.resolve().is_relative_to((root / name).resolve()) else value
        saved["command"] = resolve(saved["command"])
        saved["base_args"] = [resolve(arg) for arg in base]
        saved.pop("args", None)
        if tool != saved:
            raise ValueError(f"Generated tool {name} differs from the reviewed manifest.")
