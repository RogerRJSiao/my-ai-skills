#!/usr/bin/env python3
r"""
run_jobs.py — 依設定檔依序執行多個 read_mail.py 指令，給排程或手動使用。

    python scripts/run_jobs.py jobs/daily.json
    python scripts/run_daily.py          # 等同上一行
    python scripts/run_weekly.py         # jobs/weekly.json

設定檔格式：
    {
      "schedule": {"frequency": "daily", "time": "09:00"},   # 只是記錄預定時間，本腳本不判斷時間
      "jobs": [
        {"name": "數位開箱日", "enabled": true, "args": ["--subject", "...", "--folder", "all", "--save"]}
      ]
    }

- args 就是 read_mail.py 的參數；建議用 --save，依主旨類別／資料夾自動歸檔。
  用 --save 時自動加上 --period <daily|weekly>，檔名例如 mail_outlook_e01_daily_error_platform_7d_200l_….md。
- 每個 job 各自執行，一個失敗不影響其他；exit code = 失敗的 job 數。
- log 寫到 output/_logs/<frequency>_yyyymmdd_hhMMss.log（只記 read_mail.py 的摘要輸出與結果）。
- 設定檔相對路徑以 skill 資料夾為準，從哪個資料夾啟動都可以。
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import cast

SKILL_DIR = Path(__file__).resolve().parents[1]
READ_MAIL = Path("scripts") / "read_mail.py"   # 相對 SKILL_DIR，讓檔頭記錄的指令可直接重跑
LOG_DIR = SKILL_DIR / "output" / "_logs"
TIMEOUT = 600  # 秒／job


def load(config: Path) -> dict:
    data = json.loads(config.read_text(encoding="utf-8"))
    jobs = data.get("jobs")
    if not isinstance(jobs, list) or not jobs:
        raise ValueError(f"{config}：沒有 jobs")
    for i, j in enumerate(jobs, 1):
        if not isinstance(j.get("args"), list) or not all(isinstance(x, str) for x in j["args"]):
            raise ValueError(f"{config}：第 {i} 個 job 的 args 必須是字串清單")
    return data


def run(config: str | Path) -> int:
    config = Path(config)
    if not config.is_absolute():
        config = SKILL_DIR / config
    data = load(config)
    freq = data.get("schedule", {}).get("frequency") or config.stem
    started = dt.datetime.now()
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{freq}_{started:%Y%m%d_%H%M%S}.log"
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}

    failures = 0
    with log_path.open("w", encoding="utf-8") as log:
        def say(msg: str = "") -> None:
            log.write(msg + "\n")
            log.flush()
            print(msg)

        say(f"# {config.name}｜{freq}｜開始 {started:%Y-%m-%d %H:%M:%S}")
        for j in data["jobs"]:
            name = j.get("name", "(未命名)")
            if not j.get("enabled", True):
                say(f"\n[略過] {name}（enabled=false）")
                continue
            args = list(j["args"])
            if "--save" in args and "--period" not in args and freq in ("daily", "weekly"):
                args += ["--period", freq]  # 檔名標上 daily／weekly
            cmd = [sys.executable, str(READ_MAIL), *args]
            t0 = dt.datetime.now()
            say(f"\n[開始] {name}  {t0:%H:%M:%S}")
            say("  指令：" + subprocess.list2cmdline(["python", READ_MAIL.as_posix(), *args]))
            try:
                r = subprocess.run(cmd, cwd=SKILL_DIR, env=env, capture_output=True,
                                   text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT)
                code, out = r.returncode, (r.stdout + r.stderr).strip()
            except subprocess.TimeoutExpired:
                code, out = -1, f"逾時（超過 {TIMEOUT} 秒），可能卡在 Outlook 的程式存取提示"
            except OSError as e:
                code, out = -1, f"無法執行：{e}"
            for line in out.splitlines():
                say("  " + line)
            status = "成功" if code == 0 else f"失敗（exit {code}）"
            failures += code != 0
            say(f"[{status}] {name}  {(dt.datetime.now() - t0).total_seconds():.1f} 秒")

        say(f"\n# 結束 {dt.datetime.now():%Y-%m-%d %H:%M:%S}｜失敗 {failures} 個｜log：{log_path}")
    return failures


def main(argv: list[str] | None = None) -> int:
    # 主旨有 emoji；cp950 主控台印不出來時用 ? 代替，不要讓排程因印字失敗（log 檔仍是完整 UTF-8）
    if hasattr(sys.stdout, "reconfigure"):
        cast(io.TextIOWrapper, sys.stdout).reconfigure(errors="replace")
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("用法：python scripts/run_jobs.py <jobs 設定檔，例如 jobs/daily.json>")
        return 2
    return run(args[0])


if __name__ == "__main__":
    sys.exit(main())
