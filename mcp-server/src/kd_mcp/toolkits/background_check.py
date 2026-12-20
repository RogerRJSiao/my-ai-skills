"""Background-check toolkit: expose 80-background-check (講者／合作對象公開資料
背景調查) as one MCP tool (prefix "background_person"). The skill's scripts/bg_check.py runs in its own .venv through core/skill_runner,
looks at what the person's output folder already has, saves what Claude filled
in, runs the next step and prints the result as JSON. Judging matches and
writing summaries is left to the calling Claude; the server never calls an AI
service.

    register(mcp, prefix="background_person", skill_dir=.../skills/80-background-check)
    -> background_person_check
"""
from __future__ import annotations

import json
from pathlib import Path

from ..core import skill_runner
from ..core.logging import AuditLogger
from ..runtime.tooling import audited

SCRIPT = "scripts/bg_check.py"
#--stage2 約 5 分鐘，加上驗證碼每次最多等 5 分鐘
TIMEOUT = 1800
REDO = ("stage1", "stage2", "registry", "init", "render")


def instructions(prefix):
    return f"""\
Tool for 80-background-check: public-information background checks on a
speaker or partner listed in the skill's src/input_people.csv (項次, 中文名,
英文名, 已知線索). Follow that skill's SKILL.md for the rules (only public
professional information; never write health, family, religion or politics;
writing rules for summaries and profile). One person at a time.

{prefix}_check() with no item lists the people and each one's next_step.
{prefix}_check(item, ...) first saves any keywords / records / profile you pass,
then runs the next step and returns `stage` and `materials` (what you need for
the next call). Keep calling it until stage "rendered" or "done":

- confirm_search: the next step opens a visible Chrome window to search Bing.
  Tell the user that if Bing shows a CAPTCHA they must solve it in that window
  within 5 minutes (never try to bypass it), then call again with
  run_search=true. If verification keeps appearing, stop and report; do not
  rerun in a loop.
- need_keywords: from materials (top20, stage1 results, 已知線索) pick 1-3
  words per category that tell this person apart from namesakes (company,
  institution, title) and pass keywords={{"專業領域": [...], "現職": [...],
  "學歷": [...], "經歷": [...]}}.
- stage2_done: call again; it runs the company registry (GCIS open data) and
  patents (TIPO), then builds the records. result.stage "registry_partial"
  means one source failed: report which and why; never suggest applying for
  API authorization.
- need_verdicts: materials.evidence holds each record still without a verdict
  (page_text is the evidence). Pass records=[{{"網址", "判定": 相符|不確定|他人,
  "摘要", "理由"}}]; you may send them in batches.
- need_profile: pass profile={{別名|專業領域|現職|學歷|經歷|專利或著作: [str]}}
  built from materials.matched and the registry data only.
- has_errors: fix every item in errors by passing records / profile again.
- rendered / done: report the counts, profile highlights and report path.
  Data saved after the report exists stays out of it until redo="render".

redo reruns one step on purpose. redo="init" wipes filled verdicts, and
redo="render" adds another entry to output/bg_profiles_fetched.json: ask the
user before either. After redo="stage2" or "registry" on a person who already
has records, the new results only reach the records through redo="init".
"""


def register(mcp, *, prefix, skill_dir, audit: AuditLogger | None = None):
    skill_dir = Path(skill_dir).resolve()
    full = f"{prefix}_check"

    def run(args: list[str], stdin: str | None = None) -> dict:
        #--bg_check.py 成功時把結果以 JSON 印到 stdout；預期中的錯誤只在 stderr 印 [FAIL]
        result = skill_runner.run_script(skill_dir, SCRIPT, args, timeout=TIMEOUT, stdin=stdin)
        try:
            return json.loads(result["stdout"])
        except json.JSONDecodeError:
            tail = (result["stdout"] + result["stderr"])[-2000:]
            raise ValueError(f"{SCRIPT} 沒有回傳 JSON（exit {result['returncode']}）：{tail}")

    @mcp.tool(name=full)
    @audited(full, audit)
    def check(item: str | None = None, keywords: dict | None = None, records: list | None = None,
              profile: dict | None = None, run_search: bool = False, redo: str | None = None,
              fetch_pages: bool = True, max_page_chars: int = 1500) -> dict:
        """Advance one person's background check by one step. No item: list
        the people and their next_step. With item: save keywords / records /
        profile if given, then run the next step (stage1 → keywords → stage2 →
        registry → init → verdicts → profile → render). Steps that open Chrome
        run only with run_search=true. redo = stage1 | stage2 | registry |
        init | render reruns that step. fetch_pages=false makes stage2 skip
        reading pages; max_page_chars caps page_text in need_verdicts.
        Returns stage (confirm_search | need_keywords | stage2_done |
        need_verdicts | need_profile | has_errors | rendered | done),
        next_step, saved, result, materials."""
        if not item:
            return run([])
        if redo not in (None, "", *REDO):
            raise ValueError(f"redo 只能是 {'、'.join(REDO)} 或留空：{redo}")
        data = {k: v for k, v in {"keywords": keywords, "records": records, "profile": profile}.items()
                if v is not None}
        args = ["--item", item, "--max-page-chars", str(max_page_chars)]
        if run_search:
            args.append("--run-search")
        if redo:
            args += ["--redo", redo]
        if not fetch_pages:
            args.append("--no-fetch")
        if data:
            args += ["--data", "-"]
        return run(args, stdin=json.dumps(data, ensure_ascii=False) if data else None)
