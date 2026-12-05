"""Validate model-generated files before publishing any artifact."""

import ast
import json
import os
from pathlib import PurePosixPath
import re
import tempfile
from gen_tool_test_env.suite import validate_suite


def parse_tool_files(response_text, *, require_tests=False):
    blocks = re.findall(
        r"^###\s+FILE:[ \t]*(.+?)\s*\n```[^\n]*\n(.*?)^```[ \t]*(?=\n|$)",
        response_text.replace("\r\n", "\n"), re.MULTILINE | re.DOTALL,
    )
    if not blocks:
        raise ValueError("Model response did not contain any ### FILE: blocks.")
    files = {}
    for raw_name, content in blocks:
        name = raw_name.strip()
        path = PurePosixPath(name)
        if (not name or path.is_absolute() or "\\" in name or ":" in name
                or any(part in {"", ".", ".."} for part in name.split("/"))
                or any(ord(char) < 32 for char in name)):
            raise ValueError("Generated file path must be a safe relative path.")
        if name in files or name == "PROVENANCE.md":
            raise ValueError("Duplicate or reserved generated filename.")
        files[name] = content

    return validate_tool_files(files, require_tests=require_tests)


def validate_file_paths(files):
    for name in files:
        path = PurePosixPath(name)
        if (not name or path.is_absolute() or "\\" in name or ":" in name
                or any(part in {"", ".", ".."} for part in name.split("/"))
                or any(ord(char) < 32 for char in name)
                or name in {"PROVENANCE.md", "CLAUDE.md"} or ".claude" in path.parts):
            raise ValueError("Generated file path must be a safe, non-reserved relative path.")
    for name in files:
        if any(str(parent) in files for parent in PurePosixPath(name).parents):
            raise ValueError("Generated file paths conflict with a directory.")


def validate_tool_files(files, *, require_tests=False, expected_name=None, local_files_only=False, tool_runtime=False):
    files = dict(files)
    validate_file_paths(files)
    if not files:
        raise ValueError("Generated file bundle is empty.")
    for path, content in files.items():
        if not isinstance(content, str):
            raise ValueError(f"Generated file must contain UTF-8 text: {path}")
        if not content and not path.startswith("tests/fixtures/"):
            raise ValueError(f"Generated file must contain nonempty UTF-8 text: {path}")
    if sum(len(content.encode("utf-8")) for content in files.values()) > 2_000_000:
        raise ValueError("Generated file bundle exceeds 2 MB.")
    if "manifest.json" not in files:
        raise ValueError("Model response did not include a manifest.json file.")
    try:
        manifest = json.loads(files["manifest.json"])
    except json.JSONDecodeError as exc:
        raise ValueError("Generated manifest.json is not valid JSON.") from exc
    if not isinstance(manifest, dict) or any(
        not isinstance(manifest.get(key), str) or not manifest[key].strip()
        for key in ("name", "description", "command")
    ):
        raise ValueError("Generated manifest requires a name, description, and command.")
    base_args = manifest.get("base_args", manifest.get("args", []))
    if not isinstance(base_args, list) or any(
        not isinstance(arg, str) for arg in base_args
    ):
        raise ValueError("Generated manifest base_args must be a list of strings.")
    manifest["base_args"] = base_args
    manifest.pop("args", None)
    if expected_name is not None and manifest["name"] != expected_name:
        raise ValueError("Generated manifest name must match the requested tool name.")
    if "allow_args" in manifest and not isinstance(manifest["allow_args"], bool):
        raise ValueError("Generated manifest allow_args must be a boolean.")
    if require_tests and "tests/suite.json" not in files:
        raise ValueError("Generated tool must include tests/suite.json and test fixtures.")
    if local_files_only or tool_runtime:
        capability = manifest.get("capability", "local_files")
        if tool_runtime and "capability" not in manifest:
            raise ValueError("Generated tool manifest must declare its runtime capability.")
        if capability not in {"local_files", "host_commands", "network"} or (local_files_only and capability != "local_files"):
            raise ValueError("Tool capability must match local_files, host_commands, or network.")
        required = manifest.get("requires_commands", [])
        if not isinstance(required, list) or len(required) > 8 or any(
            not isinstance(command, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", command) for command in required
        ) or len(required) != len(set(required)):
            raise ValueError("requires_commands must list up to eight distinct command names.")
        if tool_runtime and "requires_commands" not in manifest:
            raise ValueError("Generated tool manifest must declare requires_commands.")
        if capability == "host_commands" and not required:
            raise ValueError("Host-command tools must declare their required commands.")
        if any(f"tests/mocks/{command}" not in files for command in required):
            raise ValueError("Every required command needs a Docker mock under tests/mocks/.")
        if manifest["command"] != "python3" or not base_args or base_args[0] not in files or not base_args[0].endswith(".py"):
            raise ValueError("Generated tools require python3 and a bundled Python entrypoint.")
        if manifest.get("allow_args") is not True or any("{" in arg or "}" in arg for arg in base_args):
            raise ValueError("Generated tools must accept invocation arguments without placeholders.")
        if "README.md" not in files:
            raise ValueError("Generated tools require a README.")
        if capability == "local_files" and not any(name.startswith("tests/fixtures/") for name in files):
            raise ValueError("Local file tools require fixture files.")
    if "tests/suite.json" in files:
        suite = validate_suite(json.loads(files["tests/suite.json"]))
        if local_files_only or tool_runtime:
            if capability == "local_files" and suite["template"] != "python-files":
                raise ValueError("Local file tools must use the python-files fixture template.")
            if capability == "network" and not required and suite["template"] != "python-http":
                raise ValueError("Direct network tools require a loopback HTTP fixture.")
            cases = suite["cases"]
            known_input = any(case["exit_code"] == 0 and any(
                "{artifact}/tests/fixtures/" in arg or "{target_url}" in arg
                or (suite.get("stage_fixtures") and f"tests/fixtures/{arg}" in files) for arg in case["args"]
            ) for case in cases)
            if required:
                known_input = known_input or any(case["exit_code"] == 0 and case["args"] for case in cases)
            if len(cases) < 3 or not known_input or not any(case["exit_code"] != 0 for case in cases):
                raise ValueError("Fixture suite requires launch, known-result, and invalid-input cases.")
    for name, content in files.items():
        if name.endswith(".py"):
            try:
                compile(content, name, "exec")
            except (SyntaxError, ValueError) as exc:
                raise ValueError(f"Generated Python file has invalid syntax: {name}") from exc
            if local_files_only or tool_runtime:
                _validate_local_python(content, name, capability="local_files" if local_files_only else capability)
    files["manifest.json"] = json.dumps(manifest, indent=2) + "\n"
    return files


def _validate_local_python(content, name, *, capability="local_files"):
    """Catch direct capability violations; review remains required for dynamic code."""
    forbidden = {"socket", "requests", "http.client", "urllib.request", "ftplib", "telnetlib",
                 "paramiko", "scapy"} if capability != "network" else set()
    if capability == "local_files":
        forbidden |= {"subprocess", "asyncio.subprocess"}
    tree = ast.parse(content, filename=name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imports = [node.module or ""]
        else:
            imports = []
        if any(module in forbidden or any(module.startswith(prefix + ".") for prefix in forbidden) for module in imports):
            raise ValueError(f"Local file tool imports network or process APIs: {name}")
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec", "__import__", "compile"}:
                raise ValueError(f"Local file tool uses dynamic execution: {name}")
            if (isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "os" and node.func.attr in {"system", "popen", "spawn", "exec", "fork"}):
                raise ValueError(f"Local file tool starts a process: {name}")
            if any(keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True
                   for keyword in node.keywords):
                raise ValueError(f"Generated tool cannot use shell=True: {name}")


def publish_artifact(target_path, files, *, single_file=False, before_publish=None):
    """Stage complete output; preserve the previous artifact if publishing fails."""
    parent = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".generation-", dir=parent) as work:
        staged = os.path.join(work, "artifact")
        os.mkdir(staged)
        for name, content in files.items():
            destination = os.path.join(staged, name)
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            with open(destination, "w", encoding="utf-8") as handle:
                handle.write(content)
        if before_publish:
            before_publish()
        if single_file:
            os.replace(os.path.join(staged, next(iter(files))), target_path)
            return
        backup = os.path.join(work, "previous")
        exists = os.path.lexists(target_path)
        if exists:
            os.replace(target_path, backup)
        try:
            os.replace(staged, target_path)
        except Exception:
            if exists:
                os.replace(backup, target_path)
            raise
