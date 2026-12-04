"""Fixed, local-only reader bundled with Pi-created evidence tools."""
import json
from pathlib import Path
import sys

MAX_BYTES = 1_000_000
OPERATIONS = {"text_counts", "json_keys"}


def summarize(operation, path):
    source = Path(path)
    if source.is_symlink() or source.suffix.lower() not in {".txt", ".log", ".json", ".jsonl"} or not source.is_file():
        raise ValueError("Choose an existing .txt, .log, .json, or .jsonl evidence file.")
    if source.stat().st_size > MAX_BYTES:
        raise ValueError("Evidence file exceeds the 1 MB limit.")
    data = source.read_bytes()
    if operation == "text_counts":
        lines = data.decode("utf-8").splitlines()
        return {"operation": operation, "size_bytes": len(data), "line_count": len(lines),
                "nonempty_line_count": sum(bool(line.strip()) for line in lines)}
    if operation == "json_keys":
        if source.suffix.lower() != ".json":
            raise ValueError("JSON key summary requires a .json file.")
        document = json.loads(data)
        if not isinstance(document, dict):
            raise ValueError("JSON key summary requires a top-level object.")
        return {"operation": operation, "size_bytes": len(data), "keys": sorted(document)}
    raise ValueError("Unsupported evidence operation.")


def main(args):
    if len(args) != 2:
        raise ValueError("Usage: managed_evidence_tool.py CONFIG.json EVIDENCE_FILE")
    config = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    if not isinstance(config, dict) or config.get("operation") not in OPERATIONS:
        raise ValueError("Invalid tool configuration.")
    print(json.dumps(summarize(config["operation"], args[1]), sort_keys=True))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, UnicodeError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)
