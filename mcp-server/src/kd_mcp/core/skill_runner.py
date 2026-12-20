"""Run a script-only skill's own scripts in its own virtualenv."""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path


def venv_python(skill_dir: Path) -> Path:
    """The python executable of `skill_dir`'s own `.venv` (poetry/venv layout)."""
    sub = Path("Scripts/python.exe") if sys.platform == "win32" else Path("bin/python")
    python = skill_dir / ".venv" / sub
    if not python.exists():
        raise FileNotFoundError(
            f"{skill_dir} 尚未建立 .venv，請先在該 skill 目錄執行 poetry install"
        )
    return python


def run_script(
    skill_dir: Path,
    script: str,
    args: Sequence[str] = (),
    *,
    timeout: int = 3600,
    stdin: str | None = None,
) -> dict:
    """Run `script` (relative to `skill_dir`) with `args` under that skill's own
    .venv, cwd set to `skill_dir`. Returns {"returncode", "stdout", "stderr"}.

    `stdin`: text fed to the script's standard input (UTF-8).
    The child always runs in UTF-8 mode so its output decodes correctly."""
    cmd = [str(venv_python(skill_dir)), script, *args]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    try:
        r = subprocess.run(
            cmd,
            cwd=skill_dir,
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        raise ValueError(f"執行逾時（超過 {timeout} 秒）：{script}")
    return {"returncode": r.returncode, "stdout": r.stdout, "stderr": r.stderr}
