"""DX-copywriter toolkit: expose 90-dx-copywriter (數位開箱日文案) as two MCP
tools (prefix "dx"). 90-dx-copywriter is stdlib-only and has no .venv, so its
scripts run on this server's own interpreter (sys.executable) through
core/skill_runner; drafting itself still happens in 15-mail-write's .venv
(dx_mail_copy.py publish calls 15's scripts/run_jobs.py).

    register(mcp, prefix="dx", skill_dir=.../skills/90-dx-copywriter)
    -> dx_copywriting_prepare, dx_copywriting_publish
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from ..core import skill_runner
from ..core.logging import AuditLogger
from ..runtime.tooling import audited

SCRIPT = "scripts/dx_mail_copy.py"
#--publish 會等 Outlook 建兩封草稿（每封最多 900 秒）
TIMEOUT = 2400


def instructions(prefix):
    return f"""\
Tools for 90-dx-copywriter, which writes the 數位開箱日 Office Hour promotion
mail (see that skill's SKILL.md and references/copy_style.md). Two tools:

{prefix}_copywriting_prepare(session, video_desc?, tags?, topic_intro_v1?, topic_intro_v2?,
overwrite=false): checks every source (plan_workshops.csv row, transcript,
handout, speaker.example.json, 15-mail-write templates), creates today's
history summary if missing, creates output/copy_<yyyymmdd>.json if missing,
writes the copy fields you pass, and renders the mail preview
(output/copy_<yyyymmdd>.md, returned as preview_md). Fields that already have
content are kept unless overwrite=true (listed in kept_existing). speaker /
speaker_bio always come from speaker.example.json — they are not parameters.
Each call adds 1 to the session's 原檔檢查次數 in the plan.
stage: checks_failed (fix sources first) | need_fields (`materials` then
holds the style guide, transcript, handout, speaker and recent examples:
write the missing fields from them only, in Traditional Chinese, and call
again with those fields) | has_errors | has_warnings (fix the copy and call
again with overwrite=true) | ready.

{prefix}_copywriting_publish(session, dry_run=true, only?): refuses (stage "blocked") when
the copy JSON is incomplete, has any style warning, a source check fails, or
the session is already archived. Otherwise it generates 15-mail-write's
jobs/generated/dx_copywriter_v1/v2.json, creates the two Outlook drafts
(Save only, never Send) one at a time, and archives the episode
(output/dx_copy_<timestamp>/, plan 文案歸檔位置) only if every draft was
created. A failed draft stops the run (stage "draft_failed", no archive);
`archive.drafts_created` says which drafts exist, so a retry should pass
only="v1"/"v2" for the missing one. dry_run=true previews everything
without drafting, writing jobs or moving files. Always dry-run first and
show the user the result; only call with dry_run=false after the user
confirms, since every real call creates new drafts.
"""


def register(mcp, *, prefix, skill_dir, audit: AuditLogger | None = None):
    skill_dir = Path(skill_dir).resolve()

    def tool(name):
        full = f"{prefix}_{name}"

        def deco(fn):
            return mcp.tool(name=full)(audited(full, audit)(fn))
        return deco

    def run(args: list[str], stdin: str | None = None) -> dict:
        #--dx_mail_copy.py 的 prepare／publish 一律把結果以 JSON 印到 stdout
        result = skill_runner.run_script(skill_dir, SCRIPT, args, timeout=TIMEOUT,
                                         python=Path(sys.executable), stdin=stdin)
        try:
            return json.loads(result["stdout"])
        except json.JSONDecodeError:
            tail = (result["stdout"] + result["stderr"])[-2000:]
            raise ValueError(f"{SCRIPT} 沒有回傳 JSON（exit {result['returncode']}）：{tail}")

    @tool("copywriting_prepare")
    def prepare(session: str, video_desc: str = "", tags: str = "",
                topic_intro_v1: str = "", topic_intro_v2: str = "",
                overwrite: bool = False) -> dict:
        """Check sources, write copy fields into output/copy_<yyyymmdd>.json and
        render the mail preview for one plan_workshops.csv session (e.g.
        "Y26_99"). Pass no fields first to get `materials`; pass the four
        fields to save them. Existing content is kept unless overwrite=true.
        Returns stage, checks, copy, missing, warnings, errors, preview_md."""
        fields = {k: v for k, v in {
            "video_desc": video_desc, "tags": tags,
            "topic_intro_v1": topic_intro_v1, "topic_intro_v2": topic_intro_v2,
        }.items() if v.strip()}
        args = ["prepare", "--session", session, "--fields", "-"]
        if overwrite:
            args.append("--overwrite")
        return run(args, stdin=json.dumps(fields, ensure_ascii=False))

    @tool("copywriting_publish")
    def publish(session: str, dry_run: bool = True, only: str | None = None) -> dict:
        """Create the two Outlook drafts (v1, v2) for a session and archive the
        episode only if every draft was created. Blocked when the copy is
        incomplete or has warnings. dry_run=true (default) previews without
        drafting or moving files. only="v1"|"v2" retries a single draft.
        Returns stage (blocked | draft_failed | dry_run_ok | published),
        blocked, drafts[{job, ok, exit_code, log_path, output_tail}], archive."""
        if only not in (None, "", "v1", "v2"):
            raise ValueError(f"only 只能是 v1、v2 或留空：{only}")
        args = ["publish", "--session", session]
        if dry_run:
            args.append("--dry-run")
        if only:
            args += ["--only", only]
        return run(args)
