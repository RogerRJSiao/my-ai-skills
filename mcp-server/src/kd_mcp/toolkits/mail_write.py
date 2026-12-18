"""Mail-write toolkit: expose 15-mail-write's batch drafting job as an MCP
tool (prefix "mail"). 15-mail-write has no grading-style engine/, so
this toolkit is a thin wrapper around core/skill_runner's generic subprocess
runner, same pattern as toolkits/mail_read.py.

    register(mcp, prefix="mail", skill_dir=.../skills/15-mail-write)
    -> mail_run_draft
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
Tool for 15-mail-write's batch drafting job (the skill's README documents
jobs/*.json; see scripts/run_jobs.py there — it only ever calls
Outlook's `.Save()`, never `.Send()`, so this creates drafts, not sent mail).

{prefix}_run_draft runs scripts/run_jobs.py against one config under the
skill's own jobs/*.json, in that skill's own .venv. Each config's `params`
must already be filled in (edit the json file first) — this tool does not
take any draft_dx_promotion_v*.py arguments directly. A config whose
`required` fields are still empty is skipped (not a failure). `job` is
required — the config's file stem (e.g. "dx_promotion_v1") — so one call
only ever drafts the one mail the caller named; it never runs every
jobs/*.json at once (running every config from the CLI, with no `job`
argument, is still possible directly on the machine, outside this tool).
Pass `dry_run=true` to preview without creating a draft. Every
non-dry-run, non-skipped call creates a new draft — there is no dedup
against previous runs. exit_code / failed_count is the number of configs
that failed (0 = succeeded or skipped); log_path points to the full log
written under output/_logs/.
"""


def register(mcp, *, prefix, skill_dir, audit: AuditLogger | None = None):
    #--解析絕對路徑
    skill_dir = Path(skill_dir).resolve()

    def tool(name):
        #--把函式名稱註冊成{prefix}_{name}的MCP工具
        full = f"{prefix}_{name}"

        def deco(fn):
            #--包上audited()做稽核記錄
            return mcp.tool(name=full)(audited(full, audit)(fn))
        return deco

    @tool("run_draft")
    def run_draft(job: str, dry_run: bool = False) -> dict:
        """Run scripts/run_jobs.py now, synchronously, against exactly one
        jobs/ config — `job` is required (the config's file stem, e.g.
        "dx_promotion_v1"); this tool never runs every jobs/*.json in one
        call. `dry_run=true` only previews (no draft created); every other
        call creates a new draft, with no dedup against previous runs.
        Returns exit_code/failed_count (0 = succeeded or skipped), log_path
        and the tail of the run's output."""
        args = [f"jobs/{job}.json"]
        if dry_run:
            args = args + ["--dry-run"]
        result = skill_runner.run_script(skill_dir, "scripts/run_jobs.py", args)
        stdout = result["stdout"] or ""
        log_match = None
        for line in reversed(stdout.splitlines()):
            m = _LOG_LINE.search(line)
            if m:
                log_match = m.group(1).strip()
                break
        return {
            "job": job,
            "dry_run": dry_run,
            "exit_code": result["returncode"],
            "failed_count": result["returncode"],
            "log_path": log_match,
            "output_tail": stdout[-_TAIL_CHARS:],
        }
