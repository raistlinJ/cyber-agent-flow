"""Generated tool files must implement and pass the requested local workflow."""
import json
import hashlib

import pytest

import pi_generation
from gen_tool_tests import TestRun as ToolTestRun, fingerprint
from tool_review import approve_tool, review_status, validate_selected_tools


def tool_bundle():
    source = '''import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser(description="Summarize local Nmap XML host states")
parser.add_argument("xml_file")
args = parser.parse_args()
try:
    import xml.etree.ElementTree as ET
    root = ET.fromstring(Path(args.xml_file).read_text())
    if root.tag != "nmaprun":
        raise ValueError("Expected nmaprun root")
    print(json.dumps({"up_hosts": sum(host.find("status").get("state") == "up" for host in root.findall("host"))}))
except (OSError, ValueError, ET.ParseError) as exc:
    parser.exit(2, f"Invalid Nmap XML: {exc}\\n")
'''
    suite = {"version": 1, "template": "python-files", "cases": [
        {"name": "launch", "args": ["--help"], "exit_code": 0, "stdout_contains": ["Nmap XML"]},
        {"name": "known states", "args": ["{artifact}/tests/fixtures/scan.xml"], "exit_code": 0,
         "stdout_json": {"up_hosts": 1}},
        {"name": "bad input", "args": ["{artifact}/tests/fixtures/bad.xml"], "exit_code": 2,
         "stderr_contains": ["Invalid Nmap XML"]},
    ]}
    return {
        "manifest.json": json.dumps({"name": "nmap_xml_summary", "description": "Summarize supplied Nmap XML files", "command": "python3",
                                     "base_args": ["summary.py"], "allow_args": True, "capability": "local_files", "requires_commands": []}),
        "summary.py": source,
        "README.md": "Summarize saved Nmap XML files; this does not run Nmap or scan a network.",
        "tests/suite.json": json.dumps(suite),
        "tests/fixtures/scan.xml": '<nmaprun><host><status state="up"/></host><host><status state="down"/></host></nmaprun>',
        "tests/fixtures/bad.xml": "bad XML",
    }


@pytest.mark.parametrize("omit_entrypoint", [False, True])
def test_explicit_local_tool_uses_caf_manifest(tmp_path, monkeypatch, omit_entrypoint):
    files = tool_bundle()
    del files["manifest.json"]
    files["tests/suite.json"] = json.loads(files["tests/suite.json"])
    files["tests/suite.json"]["cases"][1]["args"] = ["tool.py", "scan.xml"]
    files["tests/fixtures/empty.xml"] = ""
    source = files.pop("summary.py")
    if not omit_entrypoint:
        files["tool.py"] = source
    monkeypatch.setattr(pi_generation, "_complete", lambda *a, **kw: (files, "Count host states in supplied XML"))
    target = tmp_path / "host_state_count"
    args = ("mcp_tool", target, [{"role": "user", "content": "**Execution Capability**: local_files\nCount XML host states"}],
            "http://model.test", None, "model")
    if omit_entrypoint:
        with pytest.raises(ValueError, match="bundled Python entrypoint"):
            pi_generation.generate_artifact(*args)
        assert not target.exists()
    else:
        pi_generation.generate_artifact(*args)
        assert json.loads((target / "manifest.json").read_text()) == {
            "name": target.name, "description": "Count host states in supplied XML", "command": "python3",
            "base_args": ["tool.py"], "allow_args": True, "capability": "local_files", "requires_commands": [],
        }
        assert (target / "tool.py").read_text() == source
        suite = json.loads((target / "tests/suite.json").read_text())
        assert suite["cases"][1]["args"] == ["{artifact}/tests/fixtures/scan.xml"]


def test_local_generator_reports_validation_failure_to_model(tmp_path, monkeypatch):
    files = tool_bundle()
    files["tool.py"] = files.pop("summary.py")
    del files["manifest.json"]
    prompts = []

    def complete(prompt, *args, **kwargs):
        prompts.append(prompt)
        if len(prompts) == 1:
            return {**files, "tests/suite.json": "{}"}, "Read local XML"
        return files, "Read local XML"

    monkeypatch.setattr(pi_generation, "_complete", complete)
    target = tmp_path / "xml_summary"
    pi_generation.generate_artifact("mcp_tool", target, [{"role": "user", "content": "**Execution Capability**: local_files"}],
                                    "http://model.test", None, "model")
    assert len(prompts) == 2 and "must use version 1" in prompts[1]
    assert (target / "tool.py").read_text() == files["tool.py"]


def test_generated_file_tool_requires_matching_files_and_review(monkeypatch, tmp_path):
    root = tmp_path / "plugins"
    target = root / "mcp_tools" / "nmap_xml_summary"
    monkeypatch.setattr(pi_generation, "_complete", lambda *args, **kwargs: (tool_bundle(), "Summarizes saved XML"))
    pi_generation.generate_artifact("mcp_tool", target, [{"role": "user", "content": "Summarize supplied Nmap XML evidence files"}],
                                    "http://model.test", None, "model")
    assert (target / "summary.py").is_file()
    assert not (target / "managed_evidence_tool.py").exists()
    assert review_status(root, "nmap_xml_summary")["status"] == "pending"
    with pytest.raises(ValueError, match="needs a current passing test"):
        validate_selected_tools(root, {"tools": [json.loads((target / "manifest.json").read_text())]})
    assert fingerprint(target)
    report = ToolTestRun(root, "nmap_xml_summary").execute()
    assert report["status"] == "passed", report
    assert [case["status"] for case in report["cases"]] == ["passed"] * 3
    approved = approve_tool(root, "nmap_xml_summary", fingerprint(target))
    assert approved["status"] == "approved"
    manifest = json.loads((target / "manifest.json").read_text())
    manifest["base_args"] = [str(target / "summary.py")]
    validate_selected_tools(root, {"tools": [manifest]})
    (target / "summary.py").write_text((target / "summary.py").read_text() + "\n# edited\n")
    assert review_status(root, "nmap_xml_summary")["status"] == "outdated"
    with pytest.raises(ValueError, match="needs a current passing test"):
        validate_selected_tools(root, {"tools": [manifest]})


def test_review_api_requires_current_pass_and_explicit_file_review(monkeypatch, tmp_path):
    import app
    root = tmp_path / "plugins"
    target = root / "mcp_tools" / "nmap_xml_summary"
    monkeypatch.setattr(pi_generation, "_complete", lambda *args, **kwargs: (tool_bundle(), "Saved"))
    pi_generation.generate_artifact("mcp_tool", target, [{"role": "user", "content": "Summarize saved Nmap XML"}],
                                    "http://model.test", None, "model")
    monkeypatch.setattr(app, "PLUGINS_DIR", str(root))
    client = app.app.test_client()
    listing = client.get("/api/plugins").get_json()["mcp_tools"]
    assert listing[0]["review"]["status"] == "pending"
    files = client.get("/api/plugins/mcp-tools/nmap_xml_summary/files").get_json()
    assert "summary.py" in files["files"]
    payload = {"artifact_sha256": files["artifact_sha256"], "reviewed_files": True, "matches_recommendation": True}
    assert client.post("/api/plugins/mcp-tools/nmap_xml_summary/review", json=payload).status_code == 400
    assert ToolTestRun(root, "nmap_xml_summary").execute()["status"] == "passed"
    assert client.post("/api/plugins/mcp-tools/nmap_xml_summary/review", json={"artifact_sha256": files["artifact_sha256"]}).status_code == 400
    assert client.post("/api/plugins/mcp-tools/nmap_xml_summary/review", json=payload).get_json()["status"] == "approved"
    assert client.get("/api/plugins").get_json()["mcp_tools"][0]["review"]["status"] == "approved"


def test_live_recommendation_rejects_local_substitute(monkeypatch, tmp_path):
    seen = []
    def complete(prompt, *args, **kwargs):
        seen.append((json.loads(prompt), kwargs["system_prompt"]))
        files = tool_bundle()
        files["manifest.json"] = json.dumps({**json.loads(files["manifest.json"]), "name": "nmap_timeout_aware_batch"})
        return files, "Generated"
    monkeypatch.setattr(pi_generation, "_complete", complete)
    with pytest.raises(ValueError, match="does not match this recommendation"):
        pi_generation.generate_artifact("mcp_tool", tmp_path / "nmap_timeout_aware_batch",
                                        [{"role": "user", "content": "nmap_timeout_aware_batch: run chunks of authorized targets"}],
                                        "http://model.test", None, "model")
    assert seen[0][0]["tool_name"] == "nmap_timeout_aware_batch"
    assert seen[0][0]["expected_capability"] == "network"
    assert "network" in seen[0][1]
    assert not (tmp_path / "nmap_timeout_aware_batch").exists()


def test_batch_http_tool_runs_against_loopback_fixture(monkeypatch, tmp_path):
    source = '''import argparse, json, urllib.request
parser = argparse.ArgumentParser()
parser.add_argument("urls", nargs="+")
args = parser.parse_args()
pages = []
for url in args.urls:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            pages.append({"status": response.status, "body": response.read().decode()})
    except Exception as exc:
        parser.exit(2, f"Fetch failed: {exc}\\n")
print(json.dumps({"pages": pages}))
'''
    files = {
        "manifest.json": json.dumps({"name": "batch_page_info", "description": "Fetch information for authorized pages in one call",
                                     "command": "python3", "base_args": ["batch.py"], "allow_args": True,
                                     "capability": "network", "requires_commands": []}),
        "batch.py": source,
        "README.md": "Pass explicit authorized HTTP URLs as arguments; returns information for each page.",
        "tests/suite.json": json.dumps({"version": 1, "template": "python-http", "http_routes": {
            "/one": {"body": "first"}, "/two": {"body": "second"}}, "cases": [
            {"name": "launch", "args": ["--help"], "exit_code": 0, "stdout_contains": ["urls"]},
            {"name": "two pages", "args": ["{target_url}/one", "{target_url}/two"], "exit_code": 0,
             "stdout_json": {"pages": [{"status": 200, "body": "first"}, {"status": 200, "body": "second"}]}},
            {"name": "invalid URL", "args": ["bad-url"], "exit_code": 2, "stderr_contains": ["Fetch failed"]},
        ]}),
    }
    root = tmp_path / "plugins"
    target = root / "mcp_tools" / "batch_page_info"
    monkeypatch.setattr(pi_generation, "_complete", lambda *args, **kwargs: (files, "Batch pages"))
    pi_generation.generate_artifact("mcp_tool", target, [{"role": "user", "content": "Fetch several HTTP pages and return their information in one call"}],
                                    "http://model.test", None, "model")
    report = ToolTestRun(root, "batch_page_info").execute()
    assert report["status"] == "passed", report
    assert approve_tool(root, "batch_page_info", fingerprint(target))["status"] == "approved"


def test_batch_screenshot_tool_uses_mocked_command_and_checks_file(monkeypatch, tmp_path):
    png = b"PNGfixture"
    script = '''import argparse, json, subprocess
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument("urls", nargs="+")
args = parser.parse_args()
Path("screens").mkdir(exist_ok=True)
captures = []
for index, url in enumerate(args.urls):
    output = f"screens/page-{index}.png"
    result = subprocess.run(["cutycapt", "--url=" + url, "--out=" + output], capture_output=True, text=True)
    if result.returncode:
        parser.exit(2, result.stderr or "Capture failed\\n")
    captures.append({"url": url, "screenshot": output})
print(json.dumps({"captures": captures}))
'''
    mock = '''#!/usr/bin/env python3
import pathlib, sys
if not any(arg.startswith("--url=http://127.0.0.1:") for arg in sys.argv[1:]):
    print("invalid URL", file=sys.stderr)
    sys.exit(2)
output = next(arg.split("=", 1)[1] for arg in sys.argv[1:] if arg.startswith("--out="))
pathlib.Path(output).write_bytes(b"PNGfixture")
'''
    files = {
        "manifest.json": json.dumps({"name": "batch_screenshot", "description": "Capture authorized page screenshots",
                                     "command": "python3", "base_args": ["capture.py"], "allow_args": True,
                                     "capability": "network", "requires_commands": ["cutycapt"]}),
        "capture.py": script, "README.md": "Requires Cutycapt. Pass explicit authorized URLs; saves screenshots.",
        "tests/mocks/cutycapt": mock,
        "tests/suite.json": json.dumps({"version": 1, "template": "python-http", "http_routes": {"/one": {"body": "one"}, "/two": {"body": "two"}},
            "cases": [
                {"name": "launch", "args": ["--help"], "exit_code": 0, "stdout_contains": ["urls"]},
                {"name": "capture two pages", "args": ["{target_url}/one", "{target_url}/two"], "exit_code": 0,
                 "stdout_contains": ["screens/page-0.png", "screens/page-1.png"], "output_files": [
                     {"path": "screens/page-0.png", "sha256": hashlib.sha256(png).hexdigest()},
                     {"path": "screens/page-1.png", "sha256": hashlib.sha256(png).hexdigest()}]},
                {"name": "bad URL", "args": ["bad-url"], "exit_code": 2, "stderr_contains": ["invalid URL"]},
            ]}),
    }
    root = tmp_path / "plugins"
    target = root / "mcp_tools" / "batch_screenshot"
    monkeypatch.setattr(pi_generation, "_complete", lambda *args, **kwargs: (files, "Capture pages"))
    pi_generation.generate_artifact("mcp_tool", target, [{"role": "user", "content": "Capture HTTP page screenshots with Cutycapt"}],
                                    "http://model.test", None, "model")
    report = ToolTestRun(root, "batch_screenshot").execute()
    assert report["status"] == "passed", report
    import tool_review
    monkeypatch.setattr(tool_review.shutil, "which", lambda command: None if command == "cutycapt" else "/usr/bin/" + command)
    with pytest.raises(ValueError, match="Required commands are unavailable"):
        approve_tool(root, "batch_screenshot", fingerprint(target))


def test_host_command_tool_uses_mocked_local_interface_output(monkeypatch, tmp_path):
    source = '''import argparse, json, subprocess
parser = argparse.ArgumentParser()
parser.add_argument("--discover", action="store_true")
args = parser.parse_args()
if not args.discover:
    parser.exit(2, "discovery unavailable: use --discover\\n")
result = subprocess.run(["ip", "-j", "addr"], capture_output=True, text=True)
if result.returncode:
    parser.exit(2, "discovery unavailable\\n")
interfaces = json.loads(result.stdout)
print(json.dumps({"interfaces": [item["ifname"] for item in interfaces]}))
'''
    files = {
        "manifest.json": json.dumps({"name": "fixture_interface_probe", "description": "Discover local interface names",
                                     "command": "python3", "base_args": ["discover.py"], "allow_args": True,
                                     "capability": "host_commands", "requires_commands": ["ip"]}),
        "discover.py": source, "README.md": "Uses the local ip command to inspect interfaces; no network traffic.",
        "tests/mocks/ip": '#!/usr/bin/env python3\nprint(\'[{"ifname":"eth0"},{"ifname":"eth1"}]\')\n',
        "tests/suite.json": json.dumps({"version": 1, "template": "python-files", "cases": [
            {"name": "launch", "args": ["--help"], "exit_code": 0, "stdout_contains": ["--discover"]},
            {"name": "interfaces", "args": ["--discover"], "exit_code": 0,
             "stdout_json": {"interfaces": ["eth0", "eth1"]}},
            {"name": "unavailable", "args": [], "exit_code": 2, "stderr_contains": ["discovery unavailable"]},
        ]}),
    }
    root = tmp_path / "plugins"
    target = root / "mcp_tools" / "fixture_interface_probe"
    monkeypatch.setattr(pi_generation, "_complete", lambda *args, **kwargs: (files, "Local interface discovery"))
    pi_generation.generate_artifact("mcp_tool", target,
                                    [{"role": "user", "content": "**Execution Capability**: host_commands\nInspect local interface names"}],
                                    "http://model.test", None, "model")
    report = ToolTestRun(root, "fixture_interface_probe").execute()
    assert report["status"] == "passed", report


@pytest.mark.parametrize("source", ["import socket\n", "import subprocess\n", "import urllib.request\n",
                                    "import os\nos.system('id')\n", "exec('pass')\n"])
def test_local_tool_rejects_direct_network_and_process_code(source):
    from generated_artifacts import validate_tool_files
    files = tool_bundle()
    files["summary.py"] = source
    with pytest.raises(ValueError, match="network or process|starts a process|dynamic execution"):
        validate_tool_files(files, require_tests=True, expected_name="nmap_xml_summary", local_files_only=True)


def test_local_tool_followup_preserves_acceptance(tmp_path, monkeypatch):
    target = tmp_path / "mcp_tools/nmap_xml_summary"
    bundle = tool_bundle()
    for name, content in bundle.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    messages = [{"role": "user", "content": "Summarize local XML."},
                {"role": "assistant", "content": "Reads a supplied file."},
                {"role": "user", "content": "Explain the file input in the README."}]
    def refine(changes):
        def complete(prompt, *args, **kwargs):
            assert json.loads(prompt)["conversation"] == messages
            return changes, "Updated."
        monkeypatch.setattr(pi_generation, "_complete", complete)
        return pi_generation.refine_artifact(target, messages, {}, fingerprint(target), "http://model.test",
                                             None, "ripple", kind="mcp_tool")
    refine({"README.md": "Supply a local XML file."})
    assert (target / "README.md").read_text() == "Supply a local XML file."
    for name in bundle.keys() - {"README.md"}:
        assert (target / name).read_text() == bundle[name]
    current = fingerprint(target)
    for path in ("manifest.json", "tests/suite.json", "tests/fixtures/scan.xml"):
        with pytest.raises(ValueError, match="fixed"):
            refine({path: "changed contract"})
        assert fingerprint(target) == current
