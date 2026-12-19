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

來源驗證見 dx_source_check.py。不呼叫 Outlook；
建草稿用 mail_run_draft(job="generated/dx_copywriter_v1")。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

#--路徑、欄位、範本對應與驗證函式都由 dx_source_check.py 提供（同一個 scripts/ 資料夾）
from dx_source_check import (
    DIR_ROOT, DIR_DX_OUTPUT, DIR_DX_SRC, DIR_WRITE_GENERATED, FILE_DX_PLAN,
    JOB_MAP, FIELDS_SHARED, HTML_TEMPLATES, SourceError,
    check_copy_matches_session, check_copy_matches_speaker, check_copy_style, check_html_template,
    count_chars, style_report,
    ensure_plan_writable, find_session, list_src_files, load_copy, load_plan,
    FILE_DX_SPEAKER, format_speaker, load_speaker, load_template_job, latest_mail_file, run_checks, session_files, update_plan,
)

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


def cmd_context(args) -> None:
    #--讀最新郵件檔，整理歷次放映；有指定場次就先讀那一列（找不到時直接中止）
    row = find_session(load_plan()[0], args.session) if args.session else None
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

    #--印出摘要結果，並列出 src/ 的主題素材
    src_files = list_src_files()
    print(f"最新郵件檔：{mail}")
    print(f"歷次摘要：{out}（{len(eps)} 集）")
    print(f"下一集建議日期：{next_date or '—'}")

    #--有指定場次就印出規劃表那一列，以及逐字稿、講義在不在
    if row:
        print(f"場次 {row['場次']}：")
        for k, v in row.items():
            print(f"  {k}：{v or '—'}")
        for role, path in session_files(row).items():
            print(f"  → {path.name}：{'有' if path.is_file() else '沒有'}")

    #--主講者：speaker.example.json 有問題時只提醒，不擋摘要；印出會寫進文案的 speaker／speaker_bio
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


def cmd_apply(args) -> None:
    #--先驗證所有來源：文案 JSON、主講者、v1/v2 範本 job、v1/v2 HTML 模板都通過才開始寫
    #--任何一個失敗就兩個 job 都不產生
    copy_path = Path(args.copy)
    data = load_copy(copy_path)
    row = find_session(load_plan()[0], args.session)
    check_copy_matches_session(data, row)
    check_copy_matches_speaker(data, load_speaker())
    templates = {name: load_template_job(name) for name, _ in JOB_MAP.values()}
    for name in HTML_TEMPLATES:
        check_html_template(name)

    #--字數／標籤規則只提醒，不擋 apply（使用者確認過的文案可以不照建議）
    for msg in check_copy_style(data):
        print(f"[WARN] 文案規則｜{msg}")

    #--規劃表的文案生成次數 +1（先回寫，Excel 鎖住時就不產生 job）
    count = row["文案生成次數"] or "0"
    if not count.isdigit():
        raise SourceError(f"場次 {row['場次']} 的文案生成次數不是數字：{count}")
    if args.dry_run:
        print(f"場次 {row['場次']} 文案生成次數：{count} → {int(count) + 1}（dry-run，未寫入）")
    else:
        update_plan(args.session, 文案生成次數=str(int(count) + 1))
        print(f"場次 {row['場次']} 文案生成次數：{count} → {int(count) + 1}")

    for intro_key, (template_name, out_name) in JOB_MAP.items():
        #--用 15 的範本 job（只讀不改），改寫 _說明 標明來源
        job = templates[template_name]
        job["_說明"] = (
            f"由 90-dx-copywriter 的 dx_mail_copy.py 依 {copy_path.name} 產生，"
            f"範本是 jobs/{template_name}。"
            "每次 apply 都會覆寫，不要手動改；要改文案請改 copy JSON 再 apply。"
        )

        #--填入文案：共用欄位兩份相同，topic_intro 各用 v1/v2 的版本；subject 有填才覆蓋
        params = job["params"]
        for k in FIELDS_SHARED:
            params[k] = data[k]
        params["topic_intro"] = data[intro_key]
        if data.get("subject"):
            params["subject"] = data["subject"]

        #--寫到 jobs/generated/；dry-run 只印出內容
        text = json.dumps(job, ensure_ascii=False, indent=2) + "\n"
        out_path = DIR_WRITE_GENERATED / f"{out_name}.json"
        if args.dry_run:
            print(f"--- {out_path}（dry-run，未寫入）\n{text}")
        else:
            DIR_WRITE_GENERATED.mkdir(exist_ok=True)
            out_path.write_text(text, encoding="utf-8")
            print(f"已產生：{out_path}")

    #--提示下一步要呼叫的 MCP 指令
    if not args.dry_run:
        print("下一步：先 dry-run 預覽，再建草稿：")
        for _, out_name in JOB_MAP.values():
            print(f'  mail_run_draft(job="generated/{out_name}", dry_run=true)')


def cmd_preview(args) -> None:
    #--把文案 JSON 整理成電郵內文 MD，給使用者確認用；欄位順序照 15 的 HTML 模板
    copy_path = Path(args.copy)
    data = load_copy(copy_path)
    row = find_session(load_plan()[0], args.session) if args.session else None
    if row:
        check_copy_matches_session(data, row)

    lines = [f"# 數位開箱日 Office Hour 電郵內文：{data['date']}", ""]
    lines.append(f"- 文案來源：`{copy_path.name}`（改文案請改 JSON 再重跑 preview）")
    if row:
        online = "，線上同步" if row["線上同步"].upper() == "Y" else ""
        lines += [
            f"- 場次：{row['場次']}｜{row['活動種類']}｜{row['活動全名']}",
            f"- 地點：{row['地點']}{online}；主辦：{row['主辦者']}",
        ]
    if data.get("subject"):
        lines.append(f"- 主旨：{data['subject']}")
    else:
        lines.append("- 主旨：沿用 15-mail-write 範本 job 的主旨")

    #--兩個版本只差活動說明；影片區塊照歷次信件的寫法（【影片】、講者｜）
    lines += [
        "", "## 本次活動說明", "",
        f"- v1 綠色表格版（{count_chars(data['topic_intro_v1'])} 字）：{data['topic_intro_v1']}",
        f"- v2 深藍橫幅版（{count_chars(data['topic_intro_v2'])} 字）：{data['topic_intro_v2']}",
        "", "## 影片", "",
        f"【影片】{data['video_title']}", "",
        f"講者｜{data['speaker']}", "",
        data["speaker_bio"], "",
        data["video_desc"], "",
        f"（影片簡介 {count_chars(data['video_desc'])} 字）", "",
        data["tags"], "",
        "## 字數與標籤檢查", "",
        "| 欄位 | 實際 | 建議 | 結果 |", "|---|---|---|---|",
    ]
    for r in style_report(data):
        lines.append(f"| {r['field']} | {r['value']} | {r['rule']} | {'OK' if r['ok'] else '待調整'} |")

    out = copy_path.with_suffix(".md")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"電郵內文預覽：{out}")
    for msg in check_copy_style(data):
        print(f"[WARN] 文案規則｜{msg}")


def latest_output(pattern: str) -> Path | None:
    #--output/ 第一層符合 pattern 的檔案中，修改時間最新的一份（不看 dx_copy_* 備存資料夾）
    files = sorted(DIR_DX_OUTPUT.glob(pattern), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def cmd_archive(args) -> None:
    #--要備存的檔案：文案（--copy 或最新 copy_*.json）、最新 history_*.md、generated 的兩個 job
    copy_path = Path(args.copy) if args.copy else latest_output("copy_*.json")
    if copy_path is None:
        raise SourceError("找不到文案 JSON（output/copy_*.json）：請先寫好文案再 apply。")
    #--preview 產生的電郵內文 MD（同檔名 .md），有就一起備存
    copy_md = copy_path.with_suffix(".md")
    history = latest_output("history_*.md")
    if history is None:
        raise SourceError("找不到歷次摘要（output/history_*.md）：請先執行 context。")
    jobs = [DIR_WRITE_GENERATED / f"{out_name}.json" for _, out_name in JOB_MAP.values()]
    missing = [p.name for p in jobs if not p.is_file()]
    if missing:
        raise SourceError(f"找不到產生的 job：{', '.join(missing)}；請先執行 apply。")

    #--所有來源檢查都通過才備存；結果一併寫進 metadata.json
    checks = run_checks(copy_path, args.session)
    failed = [r["message"] for r in checks if r["status"] == "fail"]
    if failed:
        raise SourceError("；".join(failed))
    data = load_copy(copy_path)

    #--同一場只備存一次；規劃表要能回寫
    row = find_session(load_plan()[0], args.session)
    if row["文案歸檔位置"]:
        raise SourceError(f"場次 {row['場次']} 已備存到 {row['文案歸檔位置']}；"
                          "要重新備存，請先清空規劃表的「文案歸檔位置」。")
    ensure_plan_writable()

    #--備存資料夾：output/dx_copy_<yyyymmdd_hhMMss>/
    now = datetime.now()
    run_dir = DIR_DX_OUTPUT / f"dx_copy_{now:%Y%m%d_%H%M%S}"
    if run_dir.exists():
        raise SourceError(f"備存資料夾已存在：{run_dir}；請稍等一秒再執行。")
    #--規劃表留在 src/ 跨集使用，其他素材搬走
    src_files = [p for p in list_src_files() if p.resolve() != FILE_DX_PLAN.resolve()]
    #--規劃表的文案歸檔位置只寫資料夾名稱（dx_copy_<時戳>），資料夾固定在 output/ 底下
    run_rel = run_dir.name

    print(f"備存到：{run_dir}")
    print(f"  - src/ 素材 {len(src_files)} 份，（搬移；plan_workshops.csv、{FILE_DX_SPEAKER.name} 留在 src/，各存一份副本）")
    print(f"  - {history.name} → history.md（搬移）")
    print(f"  - {copy_path.name} → copy.json（搬移）")
    if copy_md.is_file():
        print(f"  - {copy_md.name} → copy.md（搬移）")
    print(f"  - {', '.join(p.name for p in jobs)} → jobs/（複製，generated/ 保留）")
    print(f"  - plan_workshops.csv 場次 {row['場次']} 的文案歸檔位置 → {run_rel}，再存一份副本")
    print("  - metadata.json（來源檢查結果與這次的檔案清單）")
    if args.dry_run:
        print("（dry-run，未搬移任何檔案）")
        return

    #--搬移 src/ 素材（規劃表除外），保留子資料夾結構；搬完刪掉 src/ 底下的空資料夾
    for p in src_files:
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
    if copy_md.is_file():
        shutil.move(str(copy_md), run_dir / "copy.md")
    (run_dir / "jobs").mkdir()
    for p in jobs:
        shutil.copy2(p, run_dir / "jobs" / p.name)

    #--回寫規劃表的文案歸檔位置，再把回寫後的規劃表複製一份
    row = update_plan(args.session, 文案歸檔位置=run_rel)
    (run_dir / "src").mkdir(exist_ok=True)
    shutil.copy2(FILE_DX_PLAN, run_dir / "src" / FILE_DX_PLAN.name)
    #--主講者資料留在 src/（下一集直接改），這裡存一份當時的副本
    shutil.copy2(FILE_DX_SPEAKER, run_dir / "src" / FILE_DX_SPEAKER.name)

    #--metadata.json：這一集是什麼、用了哪些檔案、當時的來源檢查結果
    metadata = {
        "archived_at": f"{now:%Y-%m-%d %H:%M:%S}",
        "episode": {k: data[k] for k in ("date", "video_title", "speaker")},
        "session": row,
        "files": {
            "src": [p.relative_to(DIR_DX_SRC).as_posix() for p in src_files],
            "plan": FILE_DX_PLAN.name,
            "speaker": FILE_DX_SPEAKER.name,
            "history": history.name,
            "copy": copy_path.name,
            "copy_md": copy_md.name if (run_dir / "copy.md").is_file() else "",
            "jobs": [p.name for p in jobs],
        },
        "source_checks": checks,
    }
    (run_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"備存完成；src/ 只留 {FILE_DX_PLAN.name}，可以放下一集的素材。")


def main() -> None:
    #--Windows 終端機預設 cp950，改成 UTF-8 才不會印出亂碼或遇到 emoji 報錯
    sys.stdout.reconfigure(encoding="utf-8")

    #--子指令：context（歷次摘要）、apply（產生 15 的 jobs/generated/）、preview（電郵內文 MD）、archive（備存這一集）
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
    args = ap.parse_args()

    #--依子指令分派；資料來源驗證失敗時只印出原因，不印 traceback
    try:
        {"context": cmd_context, "apply": cmd_apply, "preview": cmd_preview,
         "archive": cmd_archive}[args.cmd](args)
    except SourceError as e:
        sys.exit(f"資料來源檢查失敗：{e}\n"
                 "（可先執行 python scripts/dx_source_check.py 看所有來源的狀態）")


if __name__ == "__main__":
    main()
