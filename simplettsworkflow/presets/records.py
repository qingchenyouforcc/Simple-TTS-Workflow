"""Common, versioned UTF-8 storage for local profiles and presets."""
import json
from pathlib import Path


def read_record(path: Path, kind: str, *, legacy=False) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    if legacy and "schema_version" not in data:
        return data
    version = data.pop("schema_version", None)
    if type(version) is not int or version != 1 or data.pop("kind", None) != kind:
        raise ValueError(f"Unsupported {kind} format")
    return data


def write_record(path: Path, kind: str, data: dict):
    """Write to a staging path. Callers publish by renaming a file or directory."""
    record = {"schema_version": 1, "kind": kind}
    record.update({key: value for key, value in data.items() if key not in record})
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")
