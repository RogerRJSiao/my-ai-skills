"""Mail-read toolkit: expose 10-mail-read's scheduled jobs as MCP tools
(prefix "mail"). 10-mail-read has no grading-style engine/, so this toolkit
is a thin wrapper around core/skill_runner's generic subprocess runner.

    register(mcp, prefix="mail", skill_dir=.../skills/10-mail-read)
    -> mail_run_daily, mail_run_weekly
"""
from __future__ import annotations

import re
from pathlib import Path

from ..core import skill_runner
from ..core.logging import AuditLogger
from ..runtime.tooling import audited

_LOG_LINE = re.compile(r"log[：:]\s*(\S.*)$")
_TAIL_CHARS = 4000


def instructions(prefix):
    return f"""\
Tools for 10-mail-read's scheduled jobs (the skill's README documents what
each job does; see jobs/daily.json and jobs/weekly.json there).

{prefix}_run_daily / {prefix}_run_weekly run scripts/run_jobs.py against the
skill's own jobs/daily.json / jobs/weekly.json, in that skill's own .venv.
They do not take any read_mail.py arguments — only the jobs already defined
in those config files run. Both are synchronous and wait for every job to
finish, which can take minutes depending on Outlook's responsiveness and the
number of jobs. exit_code / failed_jobs is the number of jobs that failed
(0 = all succeeded); log_path points to the full log written under
output/_logs/.
"""


def _parse_log_path(stdout: str) -> str | None:
    for line in reversed(stdout.splitlines()):
        m = _LOG_LINE.search(line)
        if m:
            return m.group(1).strip()
    return None


def register(mcp, *, prefix, skill_dir, audit: AuditLogger | None = None):
    #--解析絕對路徑
    skill_dir = Path(skill_dir).resolve()

    def tool(name):
        #--把每個函式名稱註冊成{prefix}_{name}的MCP工具
        full = f"{prefix}_{name}"

        def deco(fn):
            #--包上audited()做稽核記錄
            return mcp.tool(name=full)(audited(full, audit)(fn))
        return deco

    def run(config_name: str) -> dict:
        #--呼叫core，在指定skill的venv執行指定腳本
        result = skill_runner.run_script(
            skill_dir, "scripts/run_jobs.py", [f"jobs/{config_name}.json"]
        )
        stdout = result["stdout"] or ""
        return {
            "config": config_name,
            "exit_code": result["returncode"],
            "failed_jobs": result["returncode"],
            "log_path": _parse_log_path(stdout),
            "output_tail": stdout[-_TAIL_CHARS:],
        }

    @tool("run_daily")
    def run_daily() -> dict:
        """Run jobs/daily.json (scripts/run_jobs.py) now, synchronously.
        Returns exit_code/failed_jobs (0 = all jobs succeeded), log_path and
        the tail of the run's output."""
        return run("daily")

    @tool("run_weekly")
    def run_weekly() -> dict:
        """Same as run_daily but for jobs/weekly.json."""
        return run("weekly")
