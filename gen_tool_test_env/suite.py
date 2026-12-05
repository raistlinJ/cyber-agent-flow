"""Declarative test contracts shared by generation and the container runner."""
import json
from pathlib import PurePosixPath
import re

TEMPLATES = {"python-files", "python-http"}


def validate_suite(suite):
    if not isinstance(suite, dict) or suite.get("version") != 1:
        raise ValueError("tests/suite.json must use version 1.")
    if suite.get("template") not in TEMPLATES:
        raise ValueError("Test template must be python-files or python-http.")
    if type(suite.get("stage_fixtures", False)) is not bool or (suite.get("stage_fixtures") and suite["template"] != "python-files"):
        raise ValueError("stage_fixtures requires a boolean and the python-files template.")
    cases = suite.get("cases")
    if not isinstance(cases, list) or not 1 <= len(cases) <= 12:
        raise ValueError("Test suite must contain 1–12 cases.")
    names = set()
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("name"), str) or not case["name"].strip() or case["name"] in names:
            raise ValueError("Each test needs a unique, nonempty name.")
        names.add(case["name"])
        if not isinstance(case.get("args"), list) or not all(isinstance(arg, str) for arg in case["args"]):
            raise ValueError("Test args must be a list of strings.")
        if type(case.get("exit_code")) is not int:
            raise ValueError("Each test must specify an integer exit_code.")
        timeout = case.get("timeout_seconds", 10)
        if type(timeout) is not int or not 1 <= timeout <= 20:
            raise ValueError("Test timeout_seconds must be between 1 and 20.")
        assertions = 0
        for key in ("stdout_contains", "stderr_contains"):
            if key in case:
                values = case[key]
                if not isinstance(values, list) or not values or not all(isinstance(value, str) and value for value in values):
                    raise ValueError(f"{key} must contain nonempty strings.")
                assertions += 1
        if "stdout_json" in case:
            assertions += 1
        if "output_files" in case:
            outputs = case["output_files"]
            if not isinstance(outputs, list) or not outputs or len(outputs) > 12:
                raise ValueError("output_files must contain 1–12 file assertions.")
            for output in outputs:
                if not isinstance(output, dict) or not isinstance(output.get("path"), str):
                    raise ValueError("Each output file needs a relative path.")
                path = PurePosixPath(output["path"])
                if (path.is_absolute() or "\\" in output["path"] or ":" in output["path"]
                        or any(part in {"", ".", ".."} for part in output["path"].split("/"))):
                    raise ValueError("Output file path must stay in the case workspace.")
                if "sha256" not in output and "size_bytes" not in output:
                    raise ValueError("Output file assertion needs sha256 or size_bytes.")
                if "sha256" in output and not re.fullmatch(r"[0-9a-f]{64}", str(output["sha256"])):
                    raise ValueError("Output file sha256 must be a lowercase SHA-256 digest.")
                if "size_bytes" in output and (type(output["size_bytes"]) is not int or output["size_bytes"] < 0):
                    raise ValueError("Output file size_bytes must be nonnegative.")
            assertions += 1
        if not assertions:
            raise ValueError("Each test needs an output assertion, not only an exit code.")
    routes = suite.get("http_routes", {})
    if not isinstance(routes, dict) or len(routes) > 30:
        raise ValueError("http_routes must be an object with at most 30 routes.")
    for path, route in routes.items():
        if not path.startswith("/") or not isinstance(route, dict) or not isinstance(route.get("body", ""), str):
            raise ValueError("Each HTTP route needs a path and a text body.")
        if type(route.get("status", 200)) is not int or not 100 <= route.get("status", 200) <= 599:
            raise ValueError("Invalid HTTP route status.")
    if suite["template"] == "python-http" and not routes:
        raise ValueError("python-http requires http_routes.")
    return suite


def load_suite(path):
    with open(path, encoding="utf-8") as handle:
        return validate_suite(json.load(handle))
