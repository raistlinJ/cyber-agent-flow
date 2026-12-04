"""Serve CAF's native tools plus validated declarative tools for an evaluation trial.

The evaluator supplies the selected tool candidates in CAF_EVAL_GENERATED_TOOLS.
An operator-owned launcher may run this process as root for packet tools; the
browser never supplies a command to execute.
"""

from __future__ import annotations

import asyncio
from collections import Counter
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool


INTERACTIVE = frozenset({
    "interactive_session_list", "interactive_session_read",
    "interactive_session_write", "interactive_session_close",
})


def selected_tools_from_env() -> list[dict]:
    raw = os.environ.get("CAF_EVAL_GENERATED_TOOLS", "[]")
    if len(raw.encode("utf-8")) > 131072:
        raise ValueError("Selected generated tools exceed the evaluation size limit")
    try:
        candidates = json.loads(raw)
    except ValueError as exc:
        raise ValueError("Selected generated tools are not valid JSON") from exc
    if not isinstance(candidates, list) or len(candidates) > 3:
        raise ValueError("Expected at most three selected generated tools")
    return candidates


def load_native(engine: Path):
    catalog = engine / "kali_tools.default.json"
    implementation = engine / "mcp_kali.py"
    if not catalog.is_file() or not implementation.is_file():
        raise ValueError("CAF native tool catalog or implementation is missing")
    requested = os.environ.get("CAF_TOOLS_CONFIG_PATH")
    if requested and Path(requested).resolve() != catalog.resolve():
        raise ValueError("Selected native catalog differs from CAF's shipped catalog")
    os.environ["CAF_TOOLS_CONFIG_PATH"] = str(catalog)
    run_id = os.environ.get("MCP_CURRENT_RUN_ID", "evaluation")
    if not run_id.replace("-", "").replace("_", "").isalnum():
        raise ValueError("Invalid evaluation run ID")
    trusted_root = os.environ.get("CAF_ROOT_MCP_RUN_BASE")
    if os.geteuid() == 0:
        if not trusted_root:
            raise ValueError("Root composite MCP requires a trusted run base")
        run_base = Path(trusted_root)
        if not run_base.is_absolute() or run_base.is_symlink() or not run_base.is_dir():
            raise ValueError("Trusted root MCP run base is unavailable")
        info = run_base.stat()
        if info.st_uid != 0 or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise ValueError("Trusted root MCP run base must be root owned and not writable by others")
    else:
        run_base = Path("/tmp") / "caf-native-mcp" / run_id
    os.environ["CAF_RUN_BASE_DIR"] = str(run_base)
    spec = importlib.util.spec_from_file_location("_caf_composite_native_mcp", implementation)
    if spec is None or spec.loader is None:
        raise ValueError("Cannot import CAF native MCP server")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    catalog_data = json.loads(catalog.read_text(encoding="utf-8"))
    shipped = [entry["name"] for entry in catalog_data["tools"]]
    if len(shipped) != len(set(shipped)) or set(shipped) & INTERACTIVE:
        raise ValueError("CAF shipped native catalog has duplicate tool names")
    return module, frozenset(shipped) | INTERACTIVE


async def create_composite(engine: Path, candidate_tools: list[dict]):
    engine = Path(engine).resolve()
    if str(engine) not in sys.path:
        sys.path.insert(0, str(engine))
    from evidence_artifacts import use_tool, validate_candidate
    from evidence_server import tool_name

    if not isinstance(candidate_tools, list) or len(candidate_tools) > 3:
        raise ValueError("Expected at most three selected declarative tools")
    validated = [validate_candidate("tool", item) for item in candidate_tools]
    names = [tool_name(item) for item in validated]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate generated tool names")
    native, expected_native = load_native(engine)
    native_tools = await native.list_tools()
    exposed_native = [tool.name for tool in native_tools]
    if Counter(exposed_native) != Counter(expected_native):
        raise ValueError("Native MCP registration differs from CAF's shipped catalog")
    if set(names) & expected_native:
        raise ValueError("Generated tool name collides with a native tool")
    specs = dict(zip(names, validated, strict=True))
    generated_tools = [
        Tool(
            name=name,
            description=item["description"] + " Operates only on text supplied by the participant.",
            inputSchema={
                "type": "object",
                "properties": {"text": {"type": "string", "description": "Previously collected text to process"}},
                "required": ["text"],
                "additionalProperties": False,
            },
        )
        for name, item in specs.items()
    ]
    server = Server("caf-native-and-generated")

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        return [*native_tools, *generated_tools]

    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict):
        if name in expected_native:
            return await native.call_tool(name, arguments or {})
        if name not in specs:
            raise ValueError("Unknown tool")
        if not isinstance(arguments, dict) or set(arguments) != {"text"}:
            raise ValueError("Generated text tool expects only a text argument")
        return [TextContent(type="text", text=use_tool(specs[name], arguments["text"]))]

    return server, native, [*exposed_native, *names]


async def serve(engine: Path):
    server, native, _ = await create_composite(engine, selected_tools_from_env())
    try:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())
    finally:
        native._logger.finalize()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: mcp_composite.py CAF_ENGINE_DIR")
    asyncio.run(serve(Path(sys.argv[1])))
