#!/usr/bin/env python3
"""把當月工作日誌（input/<日誌檔名前綴>-YYYYMM.xlsm）附加到上個月的績效草稿，產出 output/kpi_YyyyyMmm_draft.xlsx。

  python src/K1_01_make_draft.py --month 202612 --dry-run   # 只看會新增什麼，不寫任何檔案
  python src/K1_01_make_draft.py --month 202612             # 正式產出

流程：讀上個月 draft → 附加三個活頁的新資料列 → 另存為當月 draft → 把上個月 draft 移進 output/history/。
上個月 draft 的內容不會被改動；重做時若它已不在 output/，就從 output/history/ 讀取。
當月 draft 已存在時會停下來，加 --force 才會（先備份再）重做。

  issue_list         日誌【iss】有、草稿沒有的 issue
  draft_web_issue    日誌【工作紀錄】有 Issue (ee) 的列，依「issue + 工作名稱」加總工時，
                     last_date 取該組最後一筆的日期（規則見 classify_issue）
  draft_web_general  日誌【工作紀錄】沒有 Issue (ee) 的列，依主題合併成「候選列」；
                     件數與措辭無法從日誌推得，件數先填 1（數位開箱日填 2），需人工增刪（來源筆數與工時記在 log）

帳號、日誌檔名前綴與內部系統網址放在 .env（見 .env.example）。
執行紀錄：output/_logs/K1_01_make_draft.log（每次執行接續寫入）。
需要 Python 3.9 以上與 openpyxl。日誌的公式欄位讀的是 Excel 存檔時的計算結果，日誌須先用 Excel 存過檔。
"""
import argparse
import calendar
import hashlib
import logging
import os
import re
import shutil
import sys
import warnings
from collections import OrderedDict
from copy import copy
from datetime import datetime
from pathlib import Path

import openpyxl

SKILL_DIR = Path(__file__).resolve().parent.parent
LEVEL = "中"
MONTH_END_GAP_DAYS = 3  # 日誌最後一筆離月底超過這個天數，就提醒日誌可能還沒寫完

HEADERS = {
    "issue_list": ["gitlab_id", "kpi_ee_str", "gitlab_title", "gitlab_url", "issue_swe", "issue_start",
                   "issue_type", "ticket_id", "ticket_url", "ticket_pm", "gitlabce_id", "created_at"],
    "draft_web_issue": ["gitlab_ee_id", "kpi_ee_str", "year_month", "task_details", "task_hour",
                        "last_date", "level", "snippet", "final_note"],
    "draft_web_general": ["year_month", "task_details", "task_hour", "last_date", "level",
                          "snippet", "final_note"],
}

# 數位開箱日：依類別彙整說明裡的活動日期，例如「12/4開課、12/11報名」→「報名/開課：12/4、12/11」。
# 由上往下先符合先用；類別是 None 的不寫進備註（只留在 log）。
EVENT_TOPIC = "數位轉型：數位開箱日"
EVENT_COUNT = 2  # 數位開箱日（上級交辦事項）的預設件數；其他一般事項預設 1
EVENT_RULES = [
    (r"報名|開課", "報名/開課"),
    (r"放映|課程|問答", "放映/問答"),
    (r"備課", None),
]

# 一般事項：說明文字符合左邊的規則，就併入右邊的主題（由上往下，先符合先用）。
# 沒有符合的，以說明的第一段文字當主題。要調整合併方式，改這張表即可。
TOPIC_RULES = [
    (r"放映|開課|報名|備課|數位開箱", EVENT_TOPIC),
    (r"S06", "數位轉型：AI輔助評閱S06教育訓練Excel實作檔"),
    (r"STD101", "STD101研究報告"),
    (r"組織再造|re-org", "資訊部組織再造的方向與個人職涯"),
    (r"BI", "數位轉型：PBI報表協作與排錯"),
]

log = logging.getLogger("K1_01")


class DraftError(Exception):
    """可預期的錯誤：顯示訊息後結束，不印 traceback。"""


# ── 設定 ──────────────────────────────────────────────────

def read_env(path, key):
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.strip().partition("=")
            if sep and name.strip() == key and value.strip():
                return value.strip().strip("\"'")
    raise DraftError(f"{path} 沒有設定 {key}：請複製 .env.example 成 .env 後填入")


# ── 讀日誌 ────────────────────────────────────────────────

def load_book(path, **kwargs):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # 日誌的資料驗證擴充功能，openpyxl 不支援但不影響讀值
        return openpyxl.load_workbook(path, **kwargs)


def read_table(wb, sheet, required):
    """活頁 → [{欄名: 值}]；欄名去掉換行與空白，例如 '主對口\\n(id)' → '主對口(id)'。"""
    if sheet not in wb.sheetnames:
        raise DraftError(f"日誌缺少活頁【{sheet}】")
    rows = wb[sheet].iter_rows(values_only=True)
    header = [re.sub(r"\s", "", str(h)) if h is not None else None for h in next(rows)]
    missing = [c for c in required if c not in header]
    if missing:
        raise DraftError(f"活頁【{sheet}】缺少欄位：{missing}")
    return [{h: v for h, v in zip(header, row) if h} for row in rows]


def read_daily(path, year, month):
    """回傳 (當月工作紀錄, iss)。"""
    wb = load_book(path, data_only=True)
    try:
        raw = read_table(wb, "工作紀錄", ["工時(hr)", "日", "工作類型", "說明(工作內容/狀態/下一步)", "Issue(ee)"])
        iss = read_table(wb, "iss", ["eeId", "eeTitle", "PMid", "ceId", "MIS020"])
    finally:
        wb.close()

    records, other_month = [], 0
    for n, r in enumerate(raw, start=2):
        day = r["日"]
        if day is None:
            continue
        if not isinstance(day, datetime):
            raise DraftError(f"【工作紀錄】第 {n} 列的日期不是日期格式：{day!r}")
        if (day.year, day.month) != (year, month):
            other_month += 1
            continue
        hours, text = r["工時(hr)"], r["說明(工作內容/狀態/下一步)"]
        if not isinstance(hours, (int, float)) or not isinstance(text, str):
            raise DraftError(f"【工作紀錄】第 {n} 列讀不到工時或說明的計算結果，請用 Excel 開啟日誌並存檔後再執行")
        if text.startswith("Todo"):
            log.warning("工作紀錄第 %d 列尚未填寫說明，略過", n)
            continue
        issue = r["Issue(ee)"]
        # 說明格式是「類型 #id [標題]：內容」或「類型 內容」
        body = text.split("：", 1)[-1] if issue is not None else text.split(" ", 1)[-1]
        records.append({"row": n, "date": day, "hours": hours, "type": (r["工作類型"] or "").strip(),
                        "issue": int(issue) if issue is not None else None,
                        "text": text, "body": body.strip()})
    if other_month:
        log.warning("工作紀錄有 %d 列不是 %d-%02d 的資料，略過", other_month, year, month)
    if not records:
        raise DraftError(f"【工作紀錄】沒有 {year}-{month:02d} 的資料")
    return records, [r for r in iss if r["eeId"] is not None]


# ── 日誌 → 草稿資料列 ─────────────────────────────────────

def classify_issue(rec):
    """有 issue 的紀錄 → 績效工作名稱；None 表示不列入。規則由 2026 年 1–11 月的日誌與草稿比對得來。"""
    kind, body = rec["type"], rec["body"]
    if kind == "可行性評估":
        return "資訊方案評估" if "評估" in body else None
    if kind == "開發審核":
        return "程式審核" if "審" in body else None
    if kind == "程式開發" and "重構" in body:
        return "程式重構"
    if "結案" in body:
        return "資訊維護單"
    return None


def classify_general(rec):
    """沒有 issue 的紀錄 → 績效工作名稱；None 表示不列入。"""
    kind, body = rec["type"], rec["body"]
    if kind in ("例行工作", "工作討論") or re.match(r"5S|檢查訊息電郵|填寫工作日誌", body):
        return None
    if kind == "教育訓練":
        return "教育訓練 (含導師擔任)"
    if kind == "文件製作":
        return "資訊文件"
    if kind == "上級交辦":  # 只看日誌的工作類型；「程式開發」等即使是數位轉型也不算
        return "上級交辦事項"
    if kind == "其它" and body.startswith("臨時"):
        return "臨時異常處理"
    return None


def merge_texts(texts):
    """不重複地串接說明；第二段起去掉相同的開頭（如「評估，」），避免重複。"""
    unique = list(OrderedDict.fromkeys(texts))
    head = re.match(r"[^，]{1,6}，", unique[0])
    prefix = head.group(0) if head else ""
    return "、".join([unique[0]] + [t[len(prefix):] if prefix and t.startswith(prefix) else t for t in unique[1:]])


def build_issue_rows(records, base_rows, ym):
    """base_rows：草稿既有的 (issue, year_month, task_details)。"""
    groups = OrderedDict()
    for rec in records:
        if rec["issue"] is None:
            continue
        task = classify_issue(rec)
        if task:
            groups.setdefault((rec["issue"], task), []).append(rec)
        else:
            log.info("  未列入（issue）：%s %.2f hr %s", rec["date"].strftime("%m-%d"), rec["hours"], rec["text"])

    rows = []
    for (issue, task), recs in groups.items():
        last_date = max(r["date"] for r in recs)
        if task == "資訊維護單":
            # 以件計；同一年已報過的不重複報，跨年的視為另一階段
            before = [m for i, m, t in base_rows if i == issue and t == task]
            if any(m[:5] == ym[:5] for m in before):
                log.warning("  #%s 資訊維護單今年已報過（%s），略過", issue, "、".join(before))
                continue
            if before:
                log.warning("  #%s 資訊維護單曾在 %s 報過，仍列入，請確認", issue, "、".join(before))
            rows.append((issue, task, 1, last_date, "OK"))
        else:
            hours = round(sum(r["hours"] for r in recs), 2)
            rows.append((issue, task, hours, last_date, merge_texts([r["body"] for r in recs])))
    return sorted(rows, key=lambda r: (r[3], r[0], r[1]))


def topic_of(body):
    for pattern, topic in TOPIC_RULES:
        if re.search(pattern, body):
            return topic
    return re.split(r"[，_(（]", body, maxsplit=1)[0].strip()


def event_kind(text):
    """說明片段 → (有沒有符合 EVENT_RULES, 類別)。"""
    for pattern, kind in EVENT_RULES:
        if re.search(pattern, text):
            return True, kind
    return False, None


def split_event_text(body):
    """把一筆說明拆成 [(是否為活動, 類別, 文字)]。

    「、」後面只有日期或數字時，沿用前一段的類別（備課8/7、8/14）；前一段是其他事項時，視為同一件事（會議室1月、2月）。
    """
    parts = []
    for clause in re.split(r"[，。；\n]", re.sub(r"^[^：]{1,12}：", "", body)):
        for n, piece in enumerate(clause.split("、")):
            piece = piece.strip()
            if not piece:
                continue
            is_event, kind = event_kind(piece)
            if n and parts and not is_event:
                if parts[-1][0] and re.fullmatch(r"[\d/]+", piece):
                    parts.append((True, parts[-1][1], piece))
                    continue
                if not parts[-1][0]:
                    parts[-1] = (False, None, f"{parts[-1][2]}、{piece}")
                    continue
            parts.append((is_event, kind, piece))
    return parts


def event_note(recs):
    """數位開箱日的備註：各類別列出當月活動日期，其他事項列在後面（出現超過一次才附日誌日期）。沒有內容時回傳 None。"""
    events = OrderedDict((kind, set()) for _, kind in EVENT_RULES if kind)
    others = OrderedDict()
    for r in recs:
        for is_event, kind, text in split_event_text(r["body"]):
            days = [(int(m), int(d)) for m, d in re.findall(r"(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)", text)]
            this_month = [d for d in days if d[0] == r["date"].month]
            if is_event and kind and this_month:
                events[kind].update(this_month)
            elif is_event and (kind is None or days):  # 備課，或活動日期在其他月份（由該月的績效列出）
                log.info("  未寫入備註（數位開箱日）：%s %s", r["date"].strftime("%m-%d"), text)
            else:
                others.setdefault(text, set()).add((r["date"].month, r["date"].day))

    def join(days):
        return "、".join(f"{m}/{d}" for m, d in sorted(days))

    items = [f"{kind}：{join(days)}" for kind, days in events.items() if days]
    items += [f"{text}：{join(days)}" if len(days) > 1 else text for text, days in others.items()]
    return "\n".join([EVENT_TOPIC] + [f"{n}. {item}" for n, item in enumerate(items, 1)]) if items else None


def build_general_rows(records):
    groups = OrderedDict()
    for rec in records:
        if rec["issue"] is not None:
            continue
        task = classify_general(rec)
        if task:
            groups.setdefault((task, topic_of(rec["body"])), []).append(rec)
        elif rec["type"] != "例行工作":
            log.info("  未列入（一般）：%s %.2f hr %s", rec["date"].strftime("%m-%d"), rec["hours"], rec["text"])

    rows = []
    for (task, topic), recs in groups.items():
        days = OrderedDict()  # 說明 → 日期清單
        for r in recs:
            days.setdefault(r["body"], []).append(f"{r['date'].month}/{r['date'].day}")
        is_event_day = (task, topic) == ("上級交辦事項", EVENT_TOPIC)
        note = event_note(recs) if is_event_day else None
        if note:
            pass
        elif len(days) == 1:
            note = next(iter(days))
        else:
            # 每段都有的開頭（如「數位轉型：」）已寫在主題，清單內不再重複
            heads = {re.match(r"(?:[^：]{1,12}：)?", body).group(0) for body in days}
            cut = len(heads.pop()) if len(heads) == 1 else 0
            note = "\n".join([topic] + [f"{n}. {body[cut:]}：{'、'.join(OrderedDict.fromkeys(d))}"
                                        for n, (body, d) in enumerate(days.items(), 1)])
        log.info("  候選（一般）：%s，來源 %d 筆 %.2f hr", topic, len(recs), sum(r["hours"] for r in recs))
        rows.append((task, EVENT_COUNT if is_event_day else 1, max(r["date"] for r in recs), note))
    return sorted(rows, key=lambda r: r[2])


def build_issue_list_rows(iss, records, base_ids, used_ids):
    """日誌 iss 有、草稿沒有的 issue；另補上 draft_web_issue 用到、但 iss 沒登記的 issue（否則 VLOOKUP 會是 #N/A）。"""
    rows, seen = [], set(base_ids)
    for r in iss:
        if r["eeId"] not in seen:
            seen.add(r["eeId"])
            rows.append((r["eeId"], r["eeTitle"], r["MIS020"], r["PMid"], r["ceId"]))
    for issue in used_ids:
        if issue not in seen:
            seen.add(issue)
            text = next(r["text"] for r in records if r["issue"] == issue)
            title = re.search(r"#\d+ \[.*\](?=：)", text)
            log.warning("  #%s 不在日誌【iss】，標題取自工作紀錄，維護單號與 PM 請補填", issue)
            rows.append((issue, title.group(0) if title else None, None, None, None))
    return rows


# ── 寫草稿 ────────────────────────────────────────────────

def last_data_row(ws):
    """A 欄最後一個有值的列（不用 max_row，避免只有格式的空白列造成跳行）。"""
    return next(n for n in range(ws.max_row, 0, -1) if ws.cell(n, 1).value is not None)


def append_rows(ws, make_values, rows):
    """接在最後一列之後，格式沿用最後一列。make_values(列號, row) 回傳該列各欄的值。"""
    last = last_data_row(ws)
    for n, row in enumerate(rows, start=last + 1):
        for col, value in enumerate(make_values(n, row), start=1):
            cell = ws.cell(n, col, value)
            cell._style = copy(ws.cell(last, col)._style)


def issue_list_values(created_at, swe_id, issue_url, ticket_url):
    return lambda n, r: [
        r[0],
        f'=IF(C{n}<>"",C{n}&" "&H{n}&"：99999。"&D{n},"N/A")',
        r[1],
        f'=IF(A{n}<>"","{issue_url}"&A{n},"N/A")',
        swe_id, None, None,  # issue_start、issue_type 日誌沒有，人工補填
        r[2],
        f'="{ticket_url}"&H{n}',
        r[3], r[4], created_at,
    ]


def web_issue_values(ym):
    return lambda n, r: [
        r[0], f"=VLOOKUP(A{n},issue_list!$A:$B,2,FALSE)", ym, r[1], r[2], r[3], LEVEL, r[4],
        f'=IF(H{n}<>"",SUBSTITUTE(B{n},"99999",H{n}),B{n})',
    ]


def web_general_values(ym):
    return lambda n, r: [ym, r[0], r[1], r[2], LEVEL, None, r[3]]  # snippet 沿用既有草稿的做法，留空


def check_headers(wb, path):
    for sheet, expected in HEADERS.items():
        if sheet not in wb.sheetnames:
            raise DraftError(f"{path.name} 缺少活頁【{sheet}】")
        actual = [c.value for c in wb[sheet][1]][:len(expected)]
        if actual != expected:
            raise DraftError(f"{path.name}【{sheet}】的欄位與預期不同：{actual}")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stamped(path, history):
    """history/ 裡加了時戳、不與現有檔案同名的路徑。"""
    return history / f"{path.stem}_{datetime.now():%Y%m%d-%H%M%S-%f}{path.suffix}"


def backup(path, history):
    """重做前，把當月 draft 複製到 history/（檔名加時戳）。"""
    history.mkdir(parents=True, exist_ok=True)
    dest = stamped(path, history)
    shutil.copy2(path, dest)
    if sha256(dest) != sha256(path):
        raise DraftError(f"備份檔與原檔內容不同：{dest}")
    log.info("已備份：%s → %s", path.name, dest)


def archive(path, history):
    """把上個月 draft 移進 history/，檔名不變；history/ 若有內容不同的同名舊檔，舊檔改名加時戳保留。"""
    history.mkdir(parents=True, exist_ok=True)
    dest = history / path.name
    if dest.exists() and sha256(dest) != sha256(path):
        old = stamped(path, history)
        dest.rename(old)
        log.info("history 的同名舊檔內容不同，改名保留：%s", old.name)
    os.replace(path, dest)
    log.info("已移動：%s → %s", path.name, dest)


def check_not_open(path):
    """Excel 開啟中的檔案無法移動或覆寫；先檢查，避免做到一半才失敗。"""
    try:
        with open(path, "r+b"):
            pass
    except PermissionError:
        raise DraftError(f"{path.name} 正在使用中，請先在 Excel 存檔並關閉")


def save_book(wb, path):
    """先寫暫存檔再換名，中途失敗不會留下壞檔。"""
    tmp = path.with_name(f".{path.stem}.tmp{path.suffix}")
    try:
        wb.save(tmp)
        os.replace(tmp, path)
    except PermissionError:
        raise DraftError(f"無法寫入 {path.name}，請先在 Excel 關閉這個檔案")
    finally:
        tmp.unlink(missing_ok=True)


# ── 主流程 ────────────────────────────────────────────────

def draft_path(out_dir, year, month):
    return out_dir / f"kpi_Y{year}M{month:02d}_draft.xlsx"


def run(args):
    if not re.fullmatch(r"\d{4}(0[1-9]|1[0-2])", args.month):
        raise DraftError(f"--month 格式應為 YYYYMM，例如 202612：{args.month}")
    year, month = int(args.month[:4]), int(args.month[4:])
    ym = f"Y{year}M{month:02d}"
    month_end = datetime(year, month, calendar.monthrange(year, month)[1])
    env = args.root / ".env"
    swe_id, prefix, issue_url, ticket_url = (
        read_env(env, k) for k in ("KPI_USER_ID", "KPI_DAILY_PREFIX", "KPI_ISSUE_URL", "KPI_TICKET_URL"))
    out_dir = args.root / "output"
    history = out_dir / "history"
    daily = args.root / "input" / f"{prefix}-{args.month}.xlsm"
    base = draft_path(out_dir, *((year, month - 1) if month > 1 else (year - 1, 12)))
    if not base.exists() and (history / base.name).exists():
        base = history / base.name  # 先前執行時已移進 history/
    target = draft_path(out_dir, year, month)

    for path, hint in ((daily, "請先把當月日誌放進 input/"), (base, "附加時需要上個月的草稿")):
        if not path.exists():
            raise DraftError(f"找不到 {path}：{hint}")
    if target.exists() and not args.force and not args.dry_run:
        raise DraftError(f"{target.name} 已存在；重做會蓋掉其中的人工修改，確定要重做請加 --force（會先備份）")
    if not args.dry_run:
        for path in (base, target):
            if path.exists():
                check_not_open(path)

    log.info("日誌：%s", daily)
    log.info("基底：%s", base)
    records, iss = read_daily(daily, year, month)
    first, last = min(r["date"] for r in records), max(r["date"] for r in records)
    log.info("工作紀錄 %d 筆，%s ~ %s", len(records), first.strftime("%Y-%m-%d"), last.strftime("%Y-%m-%d"))
    if (month_end - last).days > MONTH_END_GAP_DAYS:
        log.warning("日誌只寫到 %s，離月底還有 %d 天，請確認是不是最新的檔案",
                    last.strftime("%Y-%m-%d"), (month_end - last).days)

    wb = load_book(base)
    check_headers(wb, base)
    ws_list, ws_issue, ws_general = (wb[s] for s in HEADERS)
    base_rows = [(r[0], r[2], r[3]) for r in ws_issue.iter_rows(min_row=2, values_only=True) if r[0] is not None]
    if any(m == ym for _, m, _ in base_rows) or any(
            r[0] == ym for r in ws_general.iter_rows(min_row=2, max_col=1, values_only=True)):
        raise DraftError(f"{base.name} 裡已經有 {ym} 的資料列，繼續會重複")

    issue_rows = build_issue_rows(records, base_rows, ym)
    general_rows = build_general_rows(records)
    base_ids = {r[0] for r in ws_list.iter_rows(min_row=2, max_col=1, values_only=True)}
    list_rows = build_issue_list_rows(iss, records, base_ids, [r[0] for r in issue_rows])

    plan = ((ws_list, issue_list_values(month_end, swe_id, issue_url, ticket_url), list_rows),
            (ws_issue, web_issue_values(ym), issue_rows),
            (ws_general, web_general_values(ym), general_rows))
    counts = []
    for ws, make_values, rows in plan:
        before = last_data_row(ws) - 1
        append_rows(ws, make_values, rows)
        counts.append(f"{ws.title} +{len(rows)}")
        log.info("【%s】新增 %d 筆（%d → %d）", ws.title, len(rows), before, before + len(rows))
        for r in rows:
            log.info("  + %s", " | ".join(
                v.strftime("%Y-%m-%d") if isinstance(v, datetime) else str(v).replace("\n", " / ")
                for v in r if v is not None))

    if args.dry_run:
        log.info("試跑結束，沒有寫入任何活頁簿：%s", "、".join(counts))
        return
    if target.exists():
        backup(target, history)
    save_book(wb, target)
    if base.parent != history:
        archive(base, history)  # 當月 draft 寫好後才移動，中途失敗時上個月 draft 仍在原位
    log.info("完成：%s（%s）", target, "、".join(counts))


def setup_log(log_file):
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    handlers = [logging.StreamHandler(sys.stdout)]
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    for h in handlers:
        h.setFormatter(fmt)
        log.addHandler(h)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--month", required=True, help="要附加的月份 YYYYMM，例如 202612")
    ap.add_argument("--dry-run", action="store_true", help="只列出會新增的資料列，不寫任何檔案（含 log）")
    ap.add_argument("--force", action="store_true", help="當月草稿已存在時，備份後從上個月的草稿重做")
    ap.add_argument("--root", type=Path, default=SKILL_DIR, help="含 input/、output/、.env 的資料夾（預設為本 skill）")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    setup_log(None if args.dry_run else args.root / "output" / "_logs" / "K1_01_make_draft.log")
    log.info("===== 開始 %s%s =====", args.month, "（試跑）" if args.dry_run else "")
    try:
        run(args)
    except DraftError as e:
        log.error("中止：%s", e)
        return 1
    except Exception:
        log.exception("未預期的錯誤")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
