"""Compile an analysis-authored local-file test brief into Docker inputs."""
import json
import re

from gen_tool_test_env.suite import validate_suite
from generated_artifacts import validate_file_paths


GUIDANCE = (
    "For each MCP recommendation marked local_files, put one JSON object directly after "
    "'- Test Recommendation:'. Author fixtures, valid and invalid arrays for that specific operation. "
    "Use small invented local inputs, never real secrets. Each fixture has name, lines (one string per "
    "line) and final_newline (boolean). Each valid case has name, args (CLI arguments using the fixture "
    "name) and stdout_json (the exact JSON value computed from that input). Each invalid case has name, "
    "args, a nonzero integer exit_code and stderr_contains (literal nonempty substrings). "
    "CAF tests --help automatically. Align the build brief's arguments, output keys and errors with "
    "these cases. Include an edge case where relevant. Example structure for a tool that reads a "
    "setting from a configuration file (adapt every value to the recommendation): "
    '{"fixtures":[{"name":"settings.ini","lines":["enabled=yes"],"final_newline":true}],'
    '"valid":[{"name":"enabled setting","args":["settings.ini"],"stdout_json":{"enabled":true}}],'
    '"invalid":[{"name":"missing filename","args":[],"exit_code":2,"stderr_contains":["required"]}]}.'
)


def parse_brief(text):
    if len(text.encode("utf-8")) > 64000:
        raise ValueError("Local acceptance cases exceed 64 KB.")
    fence = re.fullmatch(r"`{3}(?:json)?\s*(.*?)\s*`{3}", text.strip(), re.S | re.I)
    return json.loads(fence.group(1) if fence else text)


def compile_brief(text):
    """Validate the analysis output and bind fixture names to the Docker mount."""
    contract = parse_brief(text)
    if not isinstance(contract, dict) or any(not isinstance(contract.get(k), list) or not contract[k]
                                             for k in ("fixtures", "valid", "invalid")):
        raise ValueError("Local acceptance cases need fixtures, valid and invalid arrays.")
    files = {}
    names = set()
    for fixture in contract["fixtures"]:
        if not isinstance(fixture, dict) or not isinstance(fixture.get("name"), str):
            raise ValueError("Local fixtures require a filename.")
        name = fixture["name"]
        path = "tests/fixtures/" + name
        if name in names or not isinstance(fixture.get("lines"), list) or not all(
            isinstance(line, str) and "\n" not in line and "\r" not in line for line in fixture["lines"]
        ) or type(fixture.get("final_newline")) is not bool:
            raise ValueError("Invalid fixture name, lines or final_newline.")
        names.add(name)
        files[path] = "\n".join(fixture["lines"]) + ("\n" if fixture["final_newline"] else "")
    validate_file_paths(files)
    cases = [{"name": "CAF --help", "args": ["--help"], "exit_code": 0, "stdout_contains": ["usage:"]}]
    for group in ("valid", "invalid"):
        for case in contract[group]:
            if not isinstance(case, dict) or not isinstance(case.get("args"), list) or not all(
                isinstance(arg, str) for arg in case["args"]
            ):
                raise ValueError("Acceptance case arguments must be strings.")
            if set(case) - {"name", "args", "exit_code", "stdout_contains", "stderr_contains",
                            "stdout_json", "output_files", "timeout_seconds"}:
                raise ValueError("Unknown field in a local acceptance case.")
            row = dict(case)
            if group == "valid":
                if case.get("exit_code", 0) != 0 or "stdout_json" not in case or not any(arg in names for arg in case["args"]):
                    raise ValueError("A valid case must read a declared fixture and specify expected JSON.")
                row["exit_code"] = 0
            else:
                code = case.get("exit_code")
                if type(code) is not int or not 1 <= code <= 255:
                    raise ValueError("Invalid-input cases require a nonzero process exit code.")
                row.update(exit_code=code, stderr_contains=case.get("stderr_contains"))
            cases.append(row)
    suite = validate_suite({"version": 1, "template": "python-files", "stage_fixtures": True, "cases": cases})
    files["tests/suite.json"] = json.dumps(suite)
    return files


TEST_FIELD = re.compile(r"(?ims)^- Test Recommendation:[ \t]*(.*?)(?=^- AI Scaffolding Details:)")


def complete_local_briefs(report, draft):
    """Repair just the selected local brief with the analysis provider, at most twice."""
    def complete(match):
        block = match.group()
        field = TEST_FIELD.search(block)
        if not field or not re.search(r"(?im)^- Execution Capability:[ \t]*local_files[ \t]*$", block):
            return block
        candidate = field.group(1).strip()
        for _ in range(2):
            try:
                compile_brief(candidate)
                break
            except ValueError as exc:
                rejected = block[:field.start(1)] + candidate + "\n" + block[field.end():]
                candidate = draft(rejected, str(exc))
        compile_brief(candidate)
        formatted = json.dumps(parse_brief(candidate), ensure_ascii=False)
        return block[:field.start()] + "- Test Recommendation: " + formatted + "\n" + block[field.end():]

    return re.sub(r"(?ims)^- Type:.*?(?=^- Type:|^## |\Z)", complete, report)
