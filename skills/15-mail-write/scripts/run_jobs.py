#!/usr/bin/env python3
r"""
run_jobs.py — 依 jobs/*.json 設定檔，呼叫對應的 draft_dx_promotion_v1.py /
v2.py 建草稿。

用法（在 skill 資料夾執行）：
    python scripts/run_jobs.py                        # 跑 jobs/ 下所有設定檔
    python scripts/run_jobs.py jobs/dx_promotion_v1.json   # 只跑指定的
    python scripts/run_jobs.py --dry-run              # 只預覽，不建草稿

設定檔格式（見 jobs/dx_promotion_v1.json／v2.json）：
    {
      "enabled": true,
      "script": "draft_dx_promotion_v1.py",
      "required": ["date", "topic_intro", ...],   # 這些欄位沒填（空字串）就略過
      "params": {"date": "2026-12-25", "topic_intro": "...", ...}
    }
    params 的 key 會轉成 --key-with-dash 參數傳給 script；留空的欄位不會傳，讓該腳本自己套用預設值。
    值可以是陣列，會轉成多個 --key value（例如多個收件者）；"vars" 這個 key 是物件，轉成多個
    --var 名稱=值（給 draft_default_mail.py 的範本佔位符用，見 jobs/default_mail.json）。
    params.subject 裡可以寫 {{date}}，會被換成 params.date（yyyy-mm-dd）格式化成 yyyy/mm/dd 後的值，
    這樣 subject 不用跟著 date 手動同步；subject 整個留空則沿用該腳本自己算的預設主旨格式。

- 每個設定檔各自執行，一個失敗不影響其他；exit code = 失敗的設定檔數（略過不算失敗）。
- log 寫到 output/_logs/promotion_jobs_yyyymmdd_hhMMss.log。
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
JOBS_DIR = SKILL_DIR / "jobs"
LOG_DIR = SKILL_DIR / "output" / "_logs"
TIMEOUT = 600  # 秒／設定檔


def load(config: Path) -> dict:
    data = json.loads(config.read_text(encoding="utf-8"))
    if not data.get("script"):
        raise ValueError(f"{config}：缺少 script")
    if not isinstance(data.get("params"), dict):
        raise ValueError(f"{config}：params 必須是物件")
    return data


def resolve_subject(params: dict, say) -> dict:
    """params.subject 裡的 {{date}} 換成 params.date 格式化成 yyyy/mm/dd 的值，讓 subject 不用手動跟 date 同步。"""
    subject = params.get("subject")
    if not subject or "{{date}}" not in subject:
        return params
    date_str = str(params.get("date", "")).strip()
    try:
        date_obj = dt.date.fromisoformat(date_str)
    except ValueError:
        say(f"  [警告] subject 裡有 {{{{date}}}}，但 date「{date_str}」不是 yyyy-mm-dd 格式，{{{{date}}}} 未代換")
        return params
    params = {**params, "subject": subject.replace("{{date}}", f"{date_obj:%Y/%m/%d}")}
    return params


def to_args(params: dict) -> list[str]:
    """params 轉成 CLI 參數：純量值轉成單一 --key value；陣列轉成多個 --key value（例如多個收件者／附件）；
    "vars" 這個 key 比較特別，是物件（{範本佔位符名稱: 值}），轉成多個 --var 名稱=值（給 draft_default_mail.py 用）。
    空字串／None 一律跳過，不傳給底層腳本，讓它自己套用預設值。"""
    args = []
    for key, val in params.items():
        if val is None:
            continue
        if key == "vars" and isinstance(val, dict):
            for var_key, var_val in val.items():
                if str(var_val).strip() != "":
                    args += ["--var", f"{var_key}={var_val}"]
            continue
        values = val if isinstance(val, list) else [val]
        flag = f"--{key.replace('_', '-')}"
        for v in values:
            if str(v).strip() != "":
                args += [flag, str(v)]
    return args


def run_one(config: Path, say, dry_run: bool) -> str:
    """回傳 'ok'｜'skip'｜'fail'。"""
    data = load(config)

    if not data.get("enabled", True):
        say(f"[略過] {config.name}（enabled=false）")
        return "skip"

    params = data["params"]
    required = data.get("required", [])
    missing = [k for k in required if not str(params.get(k, "")).strip()]
    if missing:
        say(f"[略過] {config.name}：欄位未填 {', '.join(missing)}（編輯 {config} 的 params 填入這一集的內容）")
        return "skip"

    params = resolve_subject(params, say)
    script = SKILL_DIR / "scripts" / data["script"]
    args = to_args(params)
    if dry_run:
        args = args + ["--dry-run"]
    cmd = [sys.executable, str(script), *args]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}

    say(f"[開始] {config.name}  {dt.datetime.now():%H:%M:%S}")
    say("  指令：" + subprocess.list2cmdline(["python", script.name, *args]))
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

    if code != 0:
        say(f"[失敗] {config.name}（exit {code}）")
        return "fail"

    if dry_run:
        say(f"[完成（dry-run，未建草稿）] {config.name}")
        return "ok"

    say(f"[完成] {config.name}")
    return "ok"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        cast(io.TextIOWrapper, sys.stdout).reconfigure(errors="replace")
    args = sys.argv[1:] if argv is None else argv
    dry_run = "--dry-run" in args
    configs = [Path(a) for a in args if a != "--dry-run"]
    if not configs:
        # 自動掃描 jobs/*.json 時，跳過沒有 "script" 欄位的檔案（例如 dx_promotion_basic.json 這種
        # 共用資料檔，不是 job）；明確指定路徑執行時不做這層篩選，打錯檔名或格式不對照樣會報錯。
        for p in sorted(JOBS_DIR.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                configs.append(p)
                continue
            if isinstance(data, dict) and "script" in data:
                configs.append(p)
    if not configs:
        print(f"{JOBS_DIR} 底下沒有設定檔")
        return 2

    started = dt.datetime.now()
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"promotion_jobs_{started:%Y%m%d_%H%M%S}.log"

    failures = 0
    with log_path.open("w", encoding="utf-8") as log:
        def say(msg: str = "") -> None:
            log.write(msg + "\n")
            log.flush()
            print(msg)

        say(f"# run_jobs｜開始 {started:%Y-%m-%d %H:%M:%S}" + ("（dry-run）" if dry_run else ""))
        for config in configs:
            say()
            try:
                result = run_one(config, say, dry_run)
            except (ValueError, OSError, json.JSONDecodeError) as e:
                say(f"[失敗] {config}：{e}")
                result = "fail"
            failures += result == "fail"
        say(f"\n# 結束 {dt.datetime.now():%Y-%m-%d %H:%M:%S}｜失敗 {failures} 個｜log：{log_path}")
    return failures


if __name__ == "__main__":
    sys.exit(main())
