"""數位開箱日文案：整理歷次信件摘要、產生 15-mail-write 的草稿 job。

  python scripts/dx_mail_copy.py context [--session 3]
      最新郵件檔 → output/history_<yyyymmdd_hhMMss>.md，列出場次資料與 src/ 素材
  python scripts/dx_mail_copy.py apply output/copy_<yyyymmdd>.json --session 3 [--dry-run]
      文案 + 15 的 dx_promotion_v1/v2.json（只讀）→ 15 的 jobs/generated/dx_copywriter_v1/v2.json
      並把規劃表該場的「文案生成次數」+1
  python scripts/dx_mail_copy.py preview output/copy_<yyyymmdd>.json [--session 3]
      文案 JSON → output/copy_<yyyymmdd>.md：電郵內文預覽（v1／v2 活動說明、影片區塊）與字數檢查表
  python scripts/dx_mail_copy.py archive --session 3 [--copy output/copy_<日期>.json] [--dry-run]
      草稿確認後備存：src/ 素材、history、copy、jobs 副本、metadata.json → output/dx_copy_<時戳>/
      並把備存位置寫進規劃表該場的「文案歸檔位置」
  python scripts/dx_mail_copy.py speaker-from-bg [--name "Sam Altman"]
      80-background-check 的 bg_profiles_fetched.json → 主講者資料草稿（JSON 印到 stdout，不寫檔）
      --name 省略時用 speaker.json 目前的 full_name
  python scripts/dx_mail_copy.py add-session --session Y27_01 --date 2027-01-07 --title 活動全名 --video 影片全名 [--dry-run]
      在 plan_workshops.csv 最後加一列新場次（不存在時照範例欄位建立）；活動種類、地點、線上同步、主辦者沒給時沿用最後一場

給 MCP（kd-dx-copywriter）用的兩個合併指令，結果一律以 JSON 印到 stdout：
  python scripts/dx_mail_copy.py prepare --session 3 [--fields 欄位.json|-] [--overwrite]
      檢查來源、寫入文案欄位、產生電郵內文預覽（= context + 來源檢查 + 寫 copy JSON + preview）
  python scripts/dx_mail_copy.py publish --session 3 [--dry-run] [--only v1|v2]
      擋下不完整或有警告的文案 → apply → 用 15 的 run_jobs.py 建草稿 → 草稿全部建好才 archive

來源驗證見 dx_source_check.py。本檔只有 publish 會（透過 15 的 run_jobs.py）呼叫 Outlook；
其他指令建草稿用 mail_run_draft(job="generated/dx_copywriter_v1")。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import cast

#--路徑、欄位、範本對應與驗證函式都由 dx_source_check.py 提供（同一個 scripts/ 資料夾）
from dx_source_check import (
    DIR_DX, DIR_ROOT, DIR_DX_OUTPUT, DIR_DX_SRC, DIR_WRITE, DIR_WRITE_GENERATED,
    FILE_BG_PROFILES, FILE_DX_PLAN, FILE_DX_SPEAKER, JOB_MAP, FIELDS_SHARED, FIELDS_REQUIRED, HTML_TEMPLATES,
    SourceError,
    add_plan_session, check_copy_matches_session, check_copy_matches_speaker, check_copy_style, check_html_template,
    copy_path_for, count_chars, draft_speaker_from_bg, ensure_plan_writable, find_session, format_speaker, list_src_files,
    load_bg_profile, load_copy, load_plan, load_speaker, load_template_job, latest_mail_file, record_session_check,
    run_checks, session_files, style_report, update_plan,
)

#--prepare 可寫入的文案欄位（其他欄位由規劃表與 speaker.json 帶入）
FIELDS_WRITABLE = ["video_desc", "tags", "topic_intro_v1", "topic_intro_v2"]
#--prepare 回傳素材時附上的最近幾集範例
RECENT_EXAMPLES = 5
FILE_DX_STYLE = DIR_DX / "references" / "copy_style.md"
#--publish 用 15 自己的 .venv 跑 run_jobs.py；每封草稿最多等多久（Outlook 可能跳出程式存取提示）
DRAFT_TIMEOUT = 900
LOG_LINE_RE = re.compile(r"log[：:]\s*(\S.*)$")

#--解析信件用：測試信標記、主旨裡的活動日期（年份可省略）、講者行、時段行、舊版「講者 | 標題」
TEST_MARKS = ("[TEST]", "【測試文件】", "測試電郵")
HEAD_DATE_RE = re.compile(r"\((?:(\d{4})/)?(\d{1,2})/(\d{1,2})\)")
SPEAKER_RE = re.compile(r"^講者\s*[｜|/／]\s*(.+)$")
TIME_SLOT_RE = re.compile(r"^\d{2}:\d{2}")
OLD_TITLE_RE = re.compile(r"^(.{1,20}?)\s*[｜|]\s*(.+)$")


def split_mails(text: str) -> list[tuple[str, str]]:
    """回傳 [(標題列, 該封內容)]；以「## N. 」切開。"""
    #--[1:] 去掉第一封之前的檔頭（條件、範圍、封數等）
    parts = re.split(r"^## \d+\.\s*", text, flags=re.M)[1:]
    out = []
    for part in parts:
        #--第一行是主旨，其餘是寄件資訊與內文
        head, _, body = part.partition("\n")
        out.append((head.strip(), body))
    return out


def parse_mail(head: str, body: str) -> list[dict]:
    """從一封信解析出該集的影片資料；一封信有多部影片時回傳多筆。"""
    #--排除測試信
    if any(m in head or m in body for m in TEST_MARKS):
        return []

    #--活動日期：取主旨括號內的日期；主旨沒寫年份時用寄出時間的年份
    sent = re.search(r"寄出時間：(\d{4})-", body)
    m = HEAD_DATE_RE.search(head)
    if not m:
        return []
    year = int(m.group(1) or (sent.group(1) if sent else date.today().year))
    ep_date = date(year, int(m.group(2)), int(m.group(3)))

    #--去掉空行，後面都以「非空行」的位置往下找
    lines = [ln.strip() for ln in body.splitlines()]
    nonempty = [ln for ln in lines if ln]

    #--活動說明：「一個可以互相解惑的數位共學時光！」的下一行
    intro = ""
    for i, ln in enumerate(nonempty):
        if "共學時光" in ln and i + 1 < len(nonempty):
            intro = nonempty[i + 1]
            break

    episodes = []
    for i, ln in enumerate(nonempty):
        #--每個「【影片】」開頭的行是一部影片
        if not ln.startswith("【影片】"):
            continue
        ep = {
            "date": ep_date.isoformat(),
            "video_title": ln.removeprefix("【影片】").strip(),
            "speaker": "", "speaker_bio": "", "video_desc": "", "tags": "",
            "topic_intro": intro,
        }
        j = i + 1

        #--講者：「講者｜姓名」，下一行（不是標籤時）是講者簡介
        if j < len(nonempty) and (sm := SPEAKER_RE.match(nonempty[j])):
            ep["speaker"] = sm.group(1).strip()
            j += 1
            if j < len(nonempty) and not nonempty[j].startswith("#"):
                ep["speaker_bio"] = nonempty[j]
                j += 1

        #--影片簡介：一直收到標籤行、下一部影片或下一個時段（如 15:00–16:00）為止
        desc = []
        while (j < len(nonempty)
               and not nonempty[j].startswith(("#", "【影片】"))
               and not TIME_SLOT_RE.match(nonempty[j])):
            desc.append(nonempty[j])
            j += 1
        ep["video_desc"] = "\n".join(desc)

        #--舊版信件（約 2026/6 以前）沒有「講者｜」那一行，寫成「【影片】講者 | 標題」
        if not ep["speaker"] and (pm := OLD_TITLE_RE.match(ep["video_title"])):
            ep["speaker"], ep["video_title"] = pm.group(1).strip(), pm.group(2).strip()

        #--標籤：簡介之後「#」開頭的那一行
        if j < len(nonempty) and nonempty[j].startswith("#"):
            ep["tags"] = nonempty[j]
        episodes.append(ep)
    return episodes


def collect_history(path: Path) -> list[dict]:
    #--以 (日期, 影片標題) 當作同一集的 key，合併收件匣、寄件備份與轉寄的重複信
    seen: dict[tuple[str, str], dict] = {}
    for head, body in split_mails(path.read_text(encoding="utf-8")):
        forwarded = head.startswith("轉寄")
        for ep in parse_mail(head, body):
            key = (ep["date"], ep["video_title"])
            #--同一集有原信也有轉寄時，以原信為準；再比欄位較完整者
            old = seen.get(key)
            score = (not forwarded, sum(bool(v) for v in ep.values()))
            if old is None or score > old["_score"]:
                seen[key] = {**ep, "_score": score}

    #--依日期新到舊排序，拿掉比較用的分數
    eps = sorted(seen.values(), key=lambda e: e["date"], reverse=True)
    for e in eps:
        e.pop("_score")
    return eps


def build_history() -> dict:
    #--讀最新郵件檔，整理歷次放映 → output/history_<yyyymmdd_hhMMss>.md
    mail = latest_mail_file()
    eps = collect_history(mail)
    DIR_DX_OUTPUT.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = DIR_DX_OUTPUT / f"history_{stamp}.md"

    #--下一集建議日期：最近一集 +7 天（每週五一場）
    next_date = ""
    if eps:
        next_date = (date.fromisoformat(eps[0]["date"]) + timedelta(days=7)).isoformat()

    #--檔頭：來源、集數、最近一集與建議日期
    latest = eps[0]["date"] if eps else "—"
    lines = [
        "# 數位開箱日 Office Hour：歷次放映摘要", "",
        f"- 來源：`{mail.relative_to(DIR_ROOT)}`",
        f"- 整理時間：{datetime.now():%Y-%m-%d %H:%M:%S}",
        f"- 集數：{len(eps)}（已排除測試信，原信與轉寄合併）",
        f"- 最近一集：{latest}；下一集建議日期（+7 天）：{next_date or '—'}",
        "", "| 日期 | 影片 | 講者 | 標籤 |", "|---|---|---|---|",
    ]

    #--總表：一集一列；欄位內的「|」要跳脫，空值顯示「—」
    def cell(s: str) -> str:
        return s.replace("|", "\\|") or "—"

    for e in eps:
        cells = [e["date"], cell(e["video_title"]), cell(e["speaker"]), cell(e["tags"])]
        lines.append(f"| {' | '.join(cells)} |")

    #--各集詳細：講者、活動說明、標籤、影片簡介全文（寫文案時參考語氣用）
    lines += ["", "## 各集詳細", ""]
    for e in eps:
        lines += [
            f"### {e['date']}｜{e['video_title']}", "",
            f"- 講者：{e['speaker']}（{e['speaker_bio']}）",
            f"- 活動說明：{e['topic_intro']}",
            f"- 標籤：{e['tags']}", "",
            e["video_desc"] or "（無影片簡介）", "",
        ]
    out.write_text("\n".join(lines), encoding="utf-8")
    return {"path": out, "mail": mail, "episodes": eps, "next_date": next_date}


def cmd_context(args) -> None:
    #--有指定場次就先讀那一列（找不到時直接中止），再整理歷次放映
    row = find_session(load_plan()[0], args.session) if args.session else None
    hist = build_history()

    #--印出摘要結果，並列出 src/ 的主題素材
    src_files = list_src_files()
    print(f"最新郵件檔：{hist['mail']}")
    print(f"歷次摘要：{hist['path']}（{len(hist['episodes'])} 集）")
    print(f"下一集建議日期：{hist['next_date'] or '—'}")

    #--有指定場次就印出規劃表那一列，以及逐字稿、講義在不在
    if row:
        print(f"場次 {row['場次']}：")
        for k, v in row.items():
            print(f"  {k}：{v or '—'}")
        for role, path in session_files(row).items():
            print(f"  → {path.name}：{'有' if path.is_file() else '沒有'}")

    #--主講者：speaker.json 有問題時只提醒，不擋摘要；印出會寫進文案的 speaker／speaker_bio
    try:
        sp = load_speaker()
        name, bio = format_speaker(sp)
        print(f"主講者（{FILE_DX_SPEAKER.name}）：{name}｜{bio}")
        for exp in sp["experiences"]:
            print(f"  - {exp}")
    except SourceError as e:
        print(f"主講者：{e}")
    print("src/ 素材：" + ("" if src_files else "（空的，請先放 plan_workshops.csv 與素材）"))
    for p in src_files:
        mtime = datetime.fromtimestamp(p.stat().st_mtime)
        print(f"  - {p}  ({mtime:%Y-%m-%d %H:%M})")


def build_jobs(data: dict, copy_path: Path) -> dict[str, dict]:
    #--用 15 的範本 job（只讀不改）填入文案，回傳 {產生的 job 名稱: job 內容}
    #--共用欄位兩份相同，topic_intro 各用 v1/v2 的版本；subject 有填才覆蓋
    jobs = {}
    for intro_key, (template_name, out_name) in JOB_MAP.items():
        job = load_template_job(template_name)
        job["_說明"] = (
            f"由 90-dx-copywriter 的 dx_mail_copy.py 依 {copy_path.name} 產生，"
            f"範本是 jobs/{template_name}。"
            "每次 apply 都會覆寫，不要手動改；要改文案請改 copy JSON 再 apply。"
        )
        params = job["params"]
        for k in FIELDS_SHARED:
            params[k] = data[k]
        params["topic_intro"] = data[intro_key]
        if data.get("subject"):
            params["subject"] = data["subject"]
        jobs[out_name] = job
    return jobs


def write_jobs(jobs: dict[str, dict], out_dir: Path) -> dict[str, Path]:
    #--把 build_jobs 的結果寫成 <out_dir>/<job 名稱>.json
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, job in jobs.items():
        path = out_dir / f"{name}.json"
        path.write_text(json.dumps(job, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        paths[name] = path
    return paths


def bump_copy_count(session: str, row: dict, dry_run: bool) -> tuple[int, int]:
    #--規劃表的文案生成次數 +1；dry-run 只算不寫
    count = row["文案生成次數"] or "0"
    if not count.isdigit():
        raise SourceError(f"場次 {row['場次']} 的文案生成次數不是數字：{count}")
    if not dry_run:
        update_plan(session, 文案生成次數=str(int(count) + 1))
    return int(count), int(count) + 1


def check_before_apply(copy_path: Path, session: str) -> tuple[dict, dict]:
    #--文案 JSON、該場、主講者、v1/v2 HTML 模板都通過才產生 job；回傳 (文案, 該場)
    data = load_copy(copy_path)
    row = find_session(load_plan()[0], session)
    check_copy_matches_session(data, row)
    check_copy_matches_speaker(data, load_speaker())
    for name in HTML_TEMPLATES:
        check_html_template(name)
    return data, row


def cmd_apply(args) -> None:
    #--先驗證所有來源，任何一個失敗就兩個 job 都不產生
    copy_path = Path(args.copy)
    data, row = check_before_apply(copy_path, args.session)
    jobs = build_jobs(data, copy_path)

    #--字數／標籤規則在這裡只提醒（publish 會擋）
    for msg in check_copy_style(data):
        print(f"[WARN] 文案規則｜{msg}")

    #--規劃表的文案生成次數 +1（先回寫，Excel 鎖住時就不產生 job）
    old, new = bump_copy_count(args.session, row, args.dry_run)
    print(f"場次 {row['場次']} 文案生成次數：{old} → {new}" + ("（dry-run，未寫入）" if args.dry_run else ""))

    if args.dry_run:
        for name, job in jobs.items():
            text = json.dumps(job, ensure_ascii=False, indent=2)
            print(f"--- {DIR_WRITE_GENERATED / f'{name}.json'}（dry-run，未寫入）\n{text}\n")
        return
    for path in write_jobs(jobs, DIR_WRITE_GENERATED).values():
        print(f"已產生：{path}")

    #--提示下一步要呼叫的 MCP 指令
    print("下一步：先 dry-run 預覽，再建草稿：")
    for name in jobs:
        print(f'  mail_run_draft(job="generated/{name}", dry_run=true)')


def render_preview(data: dict, row: dict | None, copy_path: Path) -> str:
    #--把文案整理成電郵內文 MD；欄位順序照 15 的 HTML 模板；欄位可以是空的（prepare 寫到一半時）
    def get(k: str) -> str:
        return str(data.get(k, "") or "").strip()

    lines = [f"# 數位開箱日 Office Hour 電郵內文：{get('date')}", ""]
    lines.append(f"- 文案來源：`{copy_path.name}`（改文案請改 JSON 再重跑 preview）")
    if row:
        online = "，線上同步" if row["線上同步"].upper() == "Y" else ""
        lines += [
            f"- 場次：{row['場次']}｜{row['活動種類']}｜{row['活動全名']}",
            f"- 地點：{row['地點']}{online}；主辦：{row['主辦者']}",
        ]
    lines.append(f"- 主旨：{get('subject')}" if get("subject") else "- 主旨：沿用 15-mail-write 範本 job 的主旨")

    #--兩個版本只差活動說明；影片區塊照歷次信件的寫法（【影片】、講者｜）
    blank = "（待填）"
    lines += [
        "", "## 本次活動說明", "",
        f"- v1 綠色表格版（{count_chars(get('topic_intro_v1'))} 字）：{get('topic_intro_v1') or blank}",
        f"- v2 深藍橫幅版（{count_chars(get('topic_intro_v2'))} 字）：{get('topic_intro_v2') or blank}",
        "", "## 影片", "",
        f"【影片】{get('video_title') or blank}", "",
        f"講者｜{get('speaker') or blank}", "",
        get("speaker_bio") or blank, "",
        get("video_desc") or blank, "",
        f"（影片簡介 {count_chars(get('video_desc'))} 字）", "",
        get("tags") or blank, "",
        "## 字數與標籤檢查", "",
        "| 欄位 | 實際 | 建議 | 結果 |", "|---|---|---|---|",
    ]
    for r in style_report(data):
        lines.append(f"| {r['field']} | {r['value']} | {r['rule']} | {'OK' if r['ok'] else '待調整'} |")
    return "\n".join(lines) + "\n"


def cmd_preview(args) -> None:
    copy_path = Path(args.copy)
    data = load_copy(copy_path)
    row = find_session(load_plan()[0], args.session) if args.session else None
    if row:
        check_copy_matches_session(data, row)
    out = copy_path.with_suffix(".md")
    out.write_text(render_preview(data, row, copy_path), encoding="utf-8")
    print(f"電郵內文預覽：{out}")
    for msg in check_copy_style(data):
        print(f"[WARN] 文案規則｜{msg}")


def latest_output(pattern: str) -> Path | None:
    #--output/ 第一層符合 pattern 的檔案中，修改時間最新的一份（不看 dx_copy_* 備存資料夾）
    files = sorted(DIR_DX_OUTPUT.glob(pattern), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def plan_archive(session: str, copy_path: Path | None = None, require_jobs: bool = True) -> dict:
    #--備存前的檢查，回傳要備存的內容；任何一項不通過就拋 SourceError，不動任何檔案
    #--require_jobs=False 給 publish 在 apply 之前先確認「之後備存得了」
    copy_path = copy_path or latest_output("copy_*.json")
    if copy_path is None:
        raise SourceError("找不到文案 JSON（output/copy_*.json）：請先寫好文案再 apply。")
    history = latest_output("history_*.md")
    if history is None:
        raise SourceError("找不到歷次摘要（output/history_*.md）：請先執行 context。")
    jobs = [DIR_WRITE_GENERATED / f"{out_name}.json" for _, out_name in JOB_MAP.values()]
    missing = [p.name for p in jobs if not p.is_file()]
    if require_jobs and missing:
        raise SourceError(f"找不到產生的 job：{', '.join(missing)}；請先執行 apply。")

    #--所有來源檢查都通過才備存；結果一併寫進 metadata.json
    checks = run_checks(copy_path, session)
    failed = [r["message"] for r in checks if r["status"] == "fail"]
    if failed:
        raise SourceError("；".join(failed))
    data = load_copy(copy_path)

    #--同一場只備存一次；規劃表要能回寫
    row = find_session(load_plan()[0], session)
    if row["文案歸檔位置"]:
        raise SourceError(f"場次 {row['場次']} 已備存到 {row['文案歸檔位置']}；"
                          "要重新備存，請先清空規劃表的「文案歸檔位置」。")
    ensure_plan_writable()

    #--規劃表留在 src/ 跨集使用，其他素材搬走
    src_files = [p for p in list_src_files() if p.resolve() != FILE_DX_PLAN.resolve()]
    return {"session": session, "copy_path": copy_path, "copy_md": copy_path.with_suffix(".md"),
            "history": history, "jobs": jobs, "checks": checks, "data": data, "row": row,
            "src_files": src_files}


def describe_archive(plan: dict) -> list[str]:
    #--要備存哪些東西（給 dry-run 與使用者確認）
    lines = [
        f"src/ 素材 {len(plan['src_files'])} 份（搬移；{FILE_DX_PLAN.name}、{FILE_DX_SPEAKER.name} 留在 src/，各存一份副本）",
        f"{plan['history'].name} → history.md（搬移）",
        f"{plan['copy_path'].name} → copy.json（搬移）",
    ]
    if plan["copy_md"].is_file():
        lines.append(f"{plan['copy_md'].name} → copy.md（搬移）")
    lines += [
        f"{', '.join(p.name for p in plan['jobs'])} → jobs/（複製，generated/ 保留）",
        f"{FILE_DX_PLAN.name} 場次 {plan['row']['場次']} 的文案歸檔位置 → dx_copy_<時戳>，再存一份副本",
        "metadata.json（來源檢查結果與這次的檔案清單）",
    ]
    return lines


def do_archive(plan: dict) -> Path:
    #--依 plan_archive 的結果搬檔，回傳備存資料夾 output/dx_copy_<yyyymmdd_hhMMss>/
    now = datetime.now()
    run_dir = DIR_DX_OUTPUT / f"dx_copy_{now:%Y%m%d_%H%M%S}"
    if run_dir.exists():
        raise SourceError(f"備存資料夾已存在：{run_dir}；請稍等一秒再執行。")
    missing = [p.name for p in plan["jobs"] if not p.is_file()]
    if missing:
        raise SourceError(f"找不到產生的 job：{', '.join(missing)}；請先執行 apply。")
    copy_path, copy_md, history = plan["copy_path"], plan["copy_md"], plan["history"]
    has_md = copy_md.is_file()

    #--搬移 src/ 素材（規劃表除外），保留子資料夾結構；搬完刪掉 src/ 底下的空資料夾
    for p in plan["src_files"]:
        dest = run_dir / "src" / p.relative_to(DIR_DX_SRC)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), dest)
    for d in sorted((d for d in DIR_DX_SRC.rglob("*") if d.is_dir()), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()

    #--搬移 history、copy；複製 generated 的 job（下一集 apply 會覆寫 generated/）
    run_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(history), run_dir / "history.md")
    shutil.move(str(copy_path), run_dir / "copy.json")
    if has_md:
        shutil.move(str(copy_md), run_dir / "copy.md")
    (run_dir / "jobs").mkdir()
    for p in plan["jobs"]:
        shutil.copy2(p, run_dir / "jobs" / p.name)

    #--回寫規劃表的文案歸檔位置（只寫資料夾名稱），再把回寫後的規劃表、主講者資料各複製一份
    row = update_plan(plan["session"], 文案歸檔位置=run_dir.name)
    (run_dir / "src").mkdir(exist_ok=True)
    shutil.copy2(FILE_DX_PLAN, run_dir / "src" / FILE_DX_PLAN.name)
    shutil.copy2(FILE_DX_SPEAKER, run_dir / "src" / FILE_DX_SPEAKER.name)

    #--metadata.json：這一集是什麼、用了哪些檔案、當時的來源檢查結果
    metadata = {
        "archived_at": f"{now:%Y-%m-%d %H:%M:%S}",
        "episode": {k: plan["data"][k] for k in ("date", "video_title", "speaker")},
        "session": row,
        "files": {
            "src": [p.relative_to(DIR_DX_SRC).as_posix() for p in plan["src_files"]],
            "plan": FILE_DX_PLAN.name,
            "speaker": FILE_DX_SPEAKER.name,
            "history": history.name,
            "copy": copy_path.name,
            "copy_md": copy_md.name if has_md else "",
            "jobs": [p.name for p in plan["jobs"]],
        },
        "source_checks": plan["checks"],
    }
    (run_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return run_dir


def cmd_archive(args) -> None:
    plan = plan_archive(args.session, Path(args.copy) if args.copy else None)
    print(f"備存到：{DIR_DX_OUTPUT / 'dx_copy_<時戳>'}")
    for line in describe_archive(plan):
        print(f"  - {line}")
    if args.dry_run:
        print("（dry-run，未搬移任何檔案）")
        return
    run_dir = do_archive(plan)
    print(f"備存完成：{run_dir}；src/ 只留 {FILE_DX_PLAN.name}、{FILE_DX_SPEAKER.name}，可以放下一集的素材。")


#--MCP 用的合併指令：prepare（檢查來源＋寫入文案＋預覽）、publish（建草稿＋備存）

def gather_materials(row: dict) -> dict:
    #--寫文案需要的素材：風格指南、逐字稿、講義、講者、最近幾集範例、src/ 其他素材清單
    def read(path: Path) -> str:
        return path.read_text(encoding="utf-8-sig") if path.is_file() else ""

    files = session_files(row)
    sp = load_speaker()
    eps = collect_history(latest_mail_file())
    examples = [{k: e[k] for k in ("date", "video_title", "topic_intro", "video_desc", "tags")}
                for e in eps if e["video_desc"]][:RECENT_EXAMPLES]
    known = {FILE_DX_PLAN.resolve(), FILE_DX_SPEAKER.resolve(), *(p.resolve() for p in files.values())}
    return {
        "style_guide": read(FILE_DX_STYLE),
        "transcript": read(files["transcript"]),
        "handout": read(files["handout"]),
        "speaker": sp,
        "recent_examples": examples,
        "past_titles": [e["video_title"] for e in eps],
        "other_src_files": [str(p) for p in list_src_files() if p.resolve() not in known],
    }


def prepare(session: str, fields: dict, overwrite: bool = False) -> dict:
    row = find_session(load_plan()[0], session)
    res: dict = {"session": row["場次"], "video_title": row["影片全名"]}

    #--0. 已備存的場次：素材已搬走，不再產生摘要、不加檢查次數、不建文案草稿
    if row["文案歸檔位置"]:
        res.update(stage="archived", errors=[
            f"場次 {row['場次']} 已備存到 {row['文案歸檔位置']}（output/ 底下），素材已搬走；"
            "要重做請把備存資料夾的 src/ 搬回 src/，並清空規劃表的「文案歸檔位置」。"])
        return res

    #--1. 歷次摘要：今天還沒產生過才產生
    latest = latest_output("history_*.md")
    if latest is None or not latest.name.startswith(f"history_{date.today():%Y%m%d}_"):
        latest = build_history()["path"]
        res["history"] = {"path": str(latest), "created": True}
    else:
        res["history"] = {"path": str(latest), "created": False}

    #--2. 來源檢查（原檔檢查次數照實際呼叫次數 +1）；有失敗就停
    checks = run_checks(None, session)
    res["checks"] = checks
    res["plan_update"] = record_session_check(session, checks)
    failed = [r["message"] for r in checks if r["status"] == "fail"]
    if failed:
        res.update(stage="checks_failed", errors=failed)
        return res

    #--3. 寫入文案：已有內容的欄位不覆蓋（overwrite=True 才覆蓋）；講者欄空白時照 speaker.json 補
    copy_path = copy_path_for(row)
    data = json.loads(copy_path.read_text(encoding="utf-8"))
    speaker, speaker_bio = format_speaker(load_speaker())
    for k, v in (("speaker", speaker), ("speaker_bio", speaker_bio)):
        if not str(data.get(k, "")).strip():
            data[k] = v
    unknown = sorted(set(fields) - set(FIELDS_WRITABLE))
    written, kept = [], []
    for k in FIELDS_WRITABLE:
        v = str(fields.get(k) or "").strip()
        if not v:
            continue
        old = str(data.get(k, "") or "").strip()
        if old and old != v and not overwrite:
            kept.append(k)
            continue
        data[k] = v
        written.append(k)
    copy_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    #--4. 檢查：缺欄位、和規劃表／主講者對不上、字數標籤規則
    missing = [k for k in FIELDS_REQUIRED if not str(data.get(k, "")).strip()]
    errors = []
    try:
        check_copy_matches_session(data, row)
        check_copy_matches_speaker(data, load_speaker())
    except SourceError as e:
        errors.append(str(e))
    warnings = [] if missing else check_copy_style(data)

    #--5. 預覽
    md_path = copy_path.with_suffix(".md")
    preview = render_preview(data, row, copy_path)
    md_path.write_text(preview, encoding="utf-8")

    stage = ("need_fields" if missing else "has_errors" if errors
             else "has_warnings" if warnings else "ready")
    res.update(stage=stage, copy_path=str(copy_path), copy=data, written=written,
               kept_existing=kept, unknown_fields=unknown, missing=missing, errors=errors,
               warnings=warnings, preview_path=str(md_path), preview_md=preview)
    #--還有欄位沒寫：附上寫文案需要的素材
    if missing:
        res["materials"] = gather_materials(row)
    return res


def write_venv_python() -> Path:
    #--15-mail-write 自己的 .venv（建草稿要 pywin32，只裝在那裡）
    sub = Path("Scripts/python.exe") if sys.platform == "win32" else Path("bin/python")
    python = DIR_WRITE / ".venv" / sub
    if not python.is_file():
        raise SourceError(f"15-mail-write 尚未建立 .venv：{python}（請在該 skill 執行 poetry install）")
    return python


def run_draft(python: Path, job_path: Path, dry_run: bool) -> dict:
    #--用 15 的 run_jobs.py 跑一個 job；看到「[完成] <檔名>」才算建好草稿（略過、失敗都不算）
    cmd = [str(python), "scripts/run_jobs.py", str(job_path)] + (["--dry-run"] if dry_run else [])
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    try:
        r = subprocess.run(cmd, cwd=DIR_WRITE, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=DRAFT_TIMEOUT)
        code, out = r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        code, out = -1, f"逾時（超過 {DRAFT_TIMEOUT} 秒），可能卡在 Outlook 的程式存取提示"
    mark = (f"[完成（dry-run，未建草稿）] {job_path.name}" if dry_run else f"[完成] {job_path.name}")
    log = next((m.group(1).strip() for line in reversed(out.splitlines())
                if (m := LOG_LINE_RE.search(line))), None)
    return {"job": job_path.stem, "ok": code == 0 and mark in out, "exit_code": code,
            "log_path": log, "output_tail": out[-3000:]}


def publish(session: str, dry_run: bool = True, only: str | None = None) -> dict:
    row = find_session(load_plan()[0], session)
    res: dict = {"session": row["場次"], "dry_run": dry_run, "blocked": [], "drafts": [],
                 "archive": None}

    #--1. 擋下：已備存、來源或文案有失敗、文案有字數／標籤警告、15 沒有 .venv、之後備存不了
    if row["文案歸檔位置"]:
        res["blocked"].append(f"場次 {row['場次']} 已備存到 {row['文案歸檔位置']}，不重複建草稿；"
                              "要重做請先清空規劃表的「文案歸檔位置」。")
    copy_path = copy_path_for(row)
    checks = run_checks(copy_path, session)
    res["checks"] = checks
    res["blocked"] += [r["message"] for r in checks if r["status"] == "fail"]
    res["blocked"] += [f"文案規則｜{r['message']}" for r in checks if r["status"] == "warn"]
    plan = python = data = None
    try:
        python = write_venv_python()
        if not res["blocked"]:
            plan = plan_archive(session, copy_path, require_jobs=False)
            data, _ = check_before_apply(copy_path, session)
    except SourceError as e:
        res["blocked"].append(str(e))
    if res["blocked"]:
        res["stage"] = "blocked"
        return res
    #--沒被擋下代表上面的 try 全部執行成功，三者必有值
    assert plan is not None and python is not None and data is not None

    #--2. apply：產生兩個 job（dry-run 寫到暫存資料夾，不動 generated/ 與規劃表）
    jobs = build_jobs(data, copy_path)
    names = [out for key, (_, out) in JOB_MAP.items() if only is None or key.endswith(f"_{only}")]
    tmp = tempfile.TemporaryDirectory(prefix="dx_publish_") if dry_run else None
    try:
        out_dir = Path(tmp.name) if tmp else DIR_WRITE_GENERATED
        old, new = bump_copy_count(session, row, dry_run)
        res["copy_count"] = {"from": old, "to": new, "written": not dry_run}
        paths = write_jobs(jobs, out_dir)

        #--3. 建草稿：一封失敗就停，不再建下一封
        for i, name in enumerate(names):
            #--run_jobs.py 的 log 檔名精確到秒，間隔超過一秒才不會互相覆蓋
            if i:
                time.sleep(1.1)
            r = run_draft(python, paths[name], dry_run)
            res["drafts"].append(r)
            if not r["ok"]:
                break
    finally:
        if tmp:
            tmp.cleanup()

    #--4. 只有要建的草稿全部成功才備存
    if len(res["drafts"]) != len(names) or not all(d["ok"] for d in res["drafts"]):
        done = [d["job"] for d in res["drafts"] if d["ok"]]
        res["stage"] = "draft_failed"
        res["archive"] = {"done": False, "reason": "草稿沒有全部建好，不備存",
                          "drafts_created": [] if dry_run else done}
        return res
    if dry_run:
        res["stage"] = "dry_run_ok"
        res["archive"] = {"done": False, "plan": describe_archive(plan)}
        return res
    run_dir = do_archive(plan)
    res["stage"] = "published"
    res["archive"] = {"done": True, "path": str(run_dir)}
    return res


def print_json(result: dict) -> None:
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


def cmd_prepare(args) -> int:
    fields = {}
    if args.fields:
        text = sys.stdin.read() if args.fields == "-" else Path(args.fields).read_text(encoding="utf-8-sig")
        fields = json.loads(text) if text.strip() else {}
        if not isinstance(fields, dict):
            raise SourceError("--fields 要是 JSON 物件，例如 {\"video_desc\": \"...\"}")
    result = prepare(args.session, fields, args.overwrite)
    print_json(result)
    return 0 if result["stage"] == "ready" else 1


def cmd_publish(args) -> int:
    result = publish(args.session, args.dry_run, args.only)
    print_json(result)
    return 0 if result["stage"] in ("published", "dry_run_ok") else 1


def cmd_add_session(args) -> None:
    values = {"場次": args.session, "預定日期": args.date, "活動全名": args.title, "影片全名": args.video,
              "活動種類": args.kind, "地點": args.place, "主辦者": args.host,
              "逐字稿檔名": args.transcript, "講義文字檔名": args.handout}
    if args.online is not None:
        values["線上同步"] = "Y" if args.online == "Y" else ""
    row = add_plan_session(values, args.dry_run)
    print(("[DRY-RUN] 會新增" if args.dry_run else "已新增") + f"場次 {row['場次']}：{FILE_DX_PLAN}")
    for k, v in row.items():
        print(f"  {k}：{v}")
    if not args.dry_run:
        print(f"下一步：確認 src/speaker.json 是這一場的講者，放入逐字稿後執行 "
              f"python scripts/dx_source_check.py --session {row['場次']}")


def cmd_speaker_from_bg(args) -> int:
    #--只產生草稿、不寫檔：Claude 依草稿縮短職稱、挑出並排序經歷，使用者確認後才寫入 speaker.json（speaker.example.json 是範本，不改）
    current = None
    try:
        current = load_speaker()
    except SourceError:
        pass
    name = args.name or (current["full_name"] if current else "")
    if not name:
        raise SourceError(f"{FILE_DX_SPEAKER.name} 讀不到 full_name，請用 --name 指定講者姓名")
    profile = load_bg_profile(name)
    print_json({
        "stage": "draft",
        "name": name,
        "source": {"path": str(FILE_BG_PROFILES),
                   **{k: profile.get(k) for k in ("項次", "姓名", "寫入時刻", "查詢日期時刻")}},
        "profile": profile,
        "current": current,
        "draft": draft_speaker_from_bg(profile, name),
        "target": str(FILE_DX_SPEAKER),
    })
    return 0


def main() -> None:
    #--Windows 終端機預設 cp950，改成 UTF-8 才不會印出亂碼或遇到 emoji 報錯
    cast(io.TextIOWrapper, sys.stdout).reconfigure(encoding="utf-8")
    cast(io.TextIOWrapper, sys.stdin).reconfigure(encoding="utf-8")

    #--子指令：context（歷次摘要）、apply（產生 15 的 jobs/generated/）、preview（電郵內文 MD）、archive（備存這一集）
    #--        prepare、publish（MCP 用的合併指令，輸出 JSON）
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    session_help = "plan_workshops.csv 的場次，例如 3"
    ap_context = sub.add_parser(
        "context", help="整理最新郵件檔的歷次摘要，列出場次資料與 src/ 素材")
    ap_context.add_argument("--session", help=session_help)
    ap_apply = sub.add_parser(
        "apply", help="依文案 JSON 產生 15-mail-write 的 jobs/generated/dx_copywriter_v1/v2.json")
    ap_apply.add_argument("copy", help="文案 JSON 路徑，例如 output/copy_20261225.json")
    ap_apply.add_argument("--session", required=True, help=session_help)
    ap_apply.add_argument("--dry-run", action="store_true", help="只印出結果，不寫入檔案")
    ap_preview = sub.add_parser(
        "preview", help="把文案 JSON 整理成電郵內文 MD（output/copy_<yyyymmdd>.md），附字數檢查")
    ap_preview.add_argument("copy", help="文案 JSON 路徑，例如 output/copy_20261225.json")
    ap_preview.add_argument("--session", help=session_help + "；有給才印地點、主辦並核對日期")
    ap_archive = sub.add_parser(
        "archive", help="草稿建好後，把這一集的素材與產出備存到 output/dx_copy_<時戳>/")
    ap_archive.add_argument("--session", required=True, help=session_help)
    ap_archive.add_argument("--copy", help="要備存的文案 JSON；預設是 output/ 最新的 copy_*.json")
    ap_archive.add_argument("--dry-run", action="store_true", help="只印出要備存的內容，不搬移檔案")
    ap_prepare = sub.add_parser(
        "prepare", help="（MCP 用）檢查來源、寫入文案欄位、產生電郵內文預覽，輸出 JSON")
    ap_prepare.add_argument("--session", required=True, help=session_help)
    ap_prepare.add_argument("--fields", help="要寫入的欄位（JSON 物件）檔案路徑；- 代表從 stdin 讀")
    ap_prepare.add_argument("--overwrite", action="store_true", help="覆蓋已有內容的欄位")
    ap_publish = sub.add_parser(
        "publish", help="（MCP 用）文案完整且沒有警告才建兩封草稿，全部建好才備存，輸出 JSON")
    ap_publish.add_argument("--session", required=True, help=session_help)
    ap_publish.add_argument("--dry-run", action="store_true", help="整個流程預覽一遍，不建草稿、不改任何檔案")
    ap_publish.add_argument("--only", choices=["v1", "v2"], help="只建其中一封（另一封已建好時重試用）")
    ap_add = sub.add_parser(
        "add-session", help="在 plan_workshops.csv 最後加一列新場次（不存在時照範例欄位建立）")
    ap_add.add_argument("--session", required=True, help="新場次，例如 Y27_01；已存在就不新增")
    ap_add.add_argument("--date", required=True, help="預定日期，例如 2027-01-07")
    ap_add.add_argument("--title", required=True, help="活動全名")
    ap_add.add_argument("--video", required=True, help="影片全名")
    ap_add.add_argument("--kind", help="活動種類；省略時沿用最後一場")
    ap_add.add_argument("--place", help="地點；省略時沿用最後一場")
    ap_add.add_argument("--online", choices=["Y", "N"], help="有沒有線上同步；省略時沿用最後一場")
    ap_add.add_argument("--host", help="主辦者；省略時沿用最後一場")
    ap_add.add_argument("--transcript", help="逐字稿檔名；省略時用 transcript.md")
    ap_add.add_argument("--handout", help="講義文字檔名；省略時用 handout.md")
    ap_add.add_argument("--dry-run", action="store_true", help="只印出會新增的那一列，不寫入")
    ap_speaker = sub.add_parser(
        "speaker-from-bg", help="從 80-background-check 的查詢結果產生主講者資料草稿，輸出 JSON（不寫檔）")
    ap_speaker.add_argument("--name", help="講者姓名（比對 profile 的姓名與別名）；省略時用 speaker.json 的 full_name")
    args = ap.parse_args()

    #--prepare／publish／speaker-from-bg：輸出 JSON，錯誤也用 JSON 回報
    if args.cmd in ("prepare", "publish", "speaker-from-bg"):
        try:
            code = {"prepare": cmd_prepare, "publish": cmd_publish,
                    "speaker-from-bg": cmd_speaker_from_bg}[args.cmd](args)
        except (SourceError, OSError, json.JSONDecodeError) as e:
            print_json({"session": getattr(args, "session", None), "stage": "error", "error": str(e)})
            code = 1
        sys.exit(code)

    #--其他子指令：資料來源驗證失敗時只印出原因，不印 traceback
    try:
        {"context": cmd_context, "apply": cmd_apply, "preview": cmd_preview,
         "archive": cmd_archive, "add-session": cmd_add_session}[args.cmd](args)
    except SourceError as e:
        sys.exit(f"資料來源檢查失敗：{e}\n"
                 "（可先執行 python scripts/dx_source_check.py 看所有來源的狀態）")


if __name__ == "__main__":
    main()
