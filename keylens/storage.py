"""Macro file persistence with atomic writes."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .models import Macro

MACRO_EXTENSION = ".klmacro"
FILE_FILTER = "KeyLens 宏 (*.klmacro *.json);;所有文件 (*.*)"


def load_macro(path: str | Path) -> Macro:
    file_path = Path(path)
    try:
        data = json.loads(file_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"宏文件不是有效 JSON：第 {exc.lineno} 行第 {exc.colno} 列") from exc
    if isinstance(data, dict) and data.get("format") not in (None, "keylens-macro"):
        raise ValueError("不是 KeyLens 宏文件")
    return Macro.from_dict(data)


def save_macro(macro: Macro, path: str | Path) -> Path:
    file_path = Path(path)
    if not file_path.suffix:
        file_path = file_path.with_suffix(MACRO_EXTENSION)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    import time

    macro.updated_at = time.time()
    payload = json.dumps(macro.to_dict(), ensure_ascii=False, indent=2)
    # On Windows, os.replace fails if the destination is open in some editors.
    # Write beside the target and replace atomically; keep a readable error.
    fd, temp_name = tempfile.mkstemp(prefix=".keylens-", suffix=".tmp", dir=str(file_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, file_path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
    return file_path
