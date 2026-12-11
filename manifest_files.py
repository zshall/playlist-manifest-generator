import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def loop_manifest(content):
    return {"version": 1, "content": content}


def write_json(output, data, *, before_replace=None):
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=output.parent, delete=False
        ) as file:
            temporary_path = Path(file.name)
            json.dump(data, file, indent=2, allow_nan=False)
            file.write("\n")
        if before_replace is not None:
            before_replace()
        temporary_path.replace(output)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
