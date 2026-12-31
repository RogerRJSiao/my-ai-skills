#!/usr/bin/env python3
"""把當月績效草稿（kpi_YyyyyMmm_draft.xlsx）整理成可直接填報的 output/kpi_YyyyyMmm_ready.xlsx。

  python src/K1_02_organize_monthly_report.py --month 202612 --dry-run   # 只看會新增什麼，不寫任何檔案
  python src/K1_02_organize_monthly_report.py --month 202612             # 正式產出

先在草稿確認件數、文字與 level（難易度：難／中／易），存檔後再執行本腳本。

流程：讀當月 draft → 接在上個月 ready 之後附加當月資料 → 另存為當月 ready → 把上個月 ready 移進 output/history/。
ready 以年度為單位：1 月從 template/template.xlsx 開新檔；其他月份要從範本重建整年時，加 --from-template。
draft 與上個月 ready 若不在 output/，會從 output/history/ 讀取。當月 ready 已存在時會停下來，加 --force 才會（先備份再）重做。

  web_表單   draft_web_issue 與 draft_web_general 的當月資料列，一列對一列，依完成日期排序；
             登打時只填：部門、工作代號、難易度、完成日期、實際工作工時/件數、備註；
             實際工作工時/件數有小數時，無條件進位到小數第一位（草稿維持原值）；
             廠別、執行人不登打，只供核對；預計績效時數、滿意度、實際績效時數由系統帶出，
             留白並把標題標成藍底（log 會列出預估時數供核對）
  mail_列表  每月一列：「應用IT提升業務效率」放資訊維護單，「系統文件建立」放資訊文件；
             其餘指標在草稿沒有對應資料，留白由人工補填

「可登錄」留白，由人工確認後填 Y（填 Y 的列才會登打）；「登錄時戳」「郵寄時戳」留白，實際登錄與寄信後再填寫。
部門、執行人與內部系統網址放在 .env（見 .env.example）。
執行紀錄：output/_logs/K1_02_organize_monthly_report.log（每次執行接續寫入）。
"""
import argparse
import math
import re
import sys
from copy import copy
from datetime import datetime
from pathlib import Path

from openpyxl.styles import Alignment, Color, Font, PatternFill

sys.path.insert(0, str(Path(__file__).resolve().parent))
from K1_01_make_draft import (  # noqa: E402
    HEADERS as DRAFT_HEADERS, SKILL_DIR, DraftError, archive, backup, check_headers,
    check_not_open, draft_path, load_book, log, read_env, save_book, setup_log,
)

FACTORY = "KD"
SATISFACTION = 1

WEB, MAIL = "web_表單", "mail_列表"
WEB_HEADER = ["功能", "廠別", "部門", "工作代號", "工作名稱", "執行人", "執行人姓名", "完成日期",
              "實際工作工時/件數", "預計績效時數", "滿意度", "實際績效時數", "備註", "難易度", "可登錄", "生成時戳", "登錄時戳"]
MAIL_HEADER = ["項目", 1, 2, 3, 4, 5, 7, "生成時戳", "郵寄時戳"]
ADDED_HEADERS = {"生成時戳", "登錄時戳", "郵寄時戳", "難易度", "可登錄"}  # 範本或舊的 ready 可能沒有，由程式補上
ORANGE = PatternFill("solid", fgColor=Color(theme=5))  # 登打前要確認的欄位
BLUE = PatternFill("solid", fgColor="FF00B0F0")  # 由系統帶出、不填值
YELLOW = PatternFill("solid", fgColor="FFFFFF00")  # 時戳
HEADER_FILLS = {"實際工作工時/件數": ORANGE, "難易度": ORANGE, "可登錄": ORANGE,
                "預計績效時數": BLUE, "滿意度": BLUE, "實際績效時數": BLUE,
                "生成時戳": YELLOW, "登錄時戳": YELLOW, "郵寄時戳": YELLOW}
MAIL_FIRST_ROW = 6  # 第 1–5 列是指標說明
# 版式（取自使用者 2026-12-31 調整的 kpi_Y2026M12_ready.xlsx）。從範本開新檔、或上個月 ready 還是舊欄位時套用；
# 上個月 ready 已是新欄位時沿用該檔的版式，之後在 Excel 調整的欄寬、底色會延續到下個月。
WIDTHS = {
    WEB: {"A": 8, "B": 6.3, "C": 13, "D": 5.1, "E": 23.3, "F": 6.6, "G": 8.4, "H": 9.7, "I": 4.9, "J": 5, "K": 5, "L": 5,
          "M": 128.1, "N": 9, "O": 9, "P": 21, "Q": 21},
    MAIL: {"A": 11.7, "B": 15.3, "C": 64.7, "D": 18.4, "E": 48.1, "F": 64.9, "G": 18.4, "H": 21, "I": 21},
}
ZOOM = 90
STAMP_FORMAT = r"yyyy\-mm\-dd\ hh:mm:ss"

# 草稿 task_details → (工作代號, 系統上的工作名稱, 每單位預計績效時數)
# 時數只用來在 log 預估績效、供登打後核對；取自 2026 年 1–11 月已登錄的資料；標 * 的當年度沒有出現過，是依等差推估。
TASKS = {
    "資訊維護單": ("00", "資訊維護單", {"易": 200, "中": 400, "難": 800}),
    "程式審核": ("01", "程式審核(申報時數)", {"易": 20, "中": 20, "難": 20}),
    "程式重構": ("04", "程式重構(申報時數)", {"易": 40, "中": 40, "難": 40}),
    "資訊文件": ("DA", "資訊文件", {"易": 200, "中": 220, "難": 240}),  # 易*
    "資訊方案評估": ("FA", "資訊方案評估(申報時數)", {"易": 180, "中": 200, "難": 220}),
    "教育訓練 (含導師擔任)": ("MA", "教育訓練 (含導師擔任)", {"易": 100, "中": 120, "難": 140}),
    "上級交辦事項": ("XA", "上級交辦事項", {"易": 160, "中": 180, "難": 200}),
    "臨時異常處理": ("YA", "臨時異常處理", {"易": 160, "中": 200, "難": 240}),  # 2026-12-31 依網頁選單更正
}
ESTIMATED = {("資訊文件", "易")}

# 不是「資訊文件」、但內容像文件的事項：只在 log 提示，由人工決定要不要寫進「系統文件建立」
DOC_HINT = re.compile(r"教材|學習單|文件|手冊|SOP|模板|skill", re.IGNORECASE)


# ── 讀草稿 ────────────────────────────────────────────────

def is_formula(value):
    return isinstance(value, str) and value.startswith("=")


def number(value):
    """去掉浮點誤差；整數就回傳 int。"""
    value = round(value, 2)
    return int(value) if value == int(value) else value


def round_up(value):
    """無條件進位到小數第一位，例如 2.17 → 2.2；整數與剛好一位小數的不變。"""
    return number(math.ceil(round(value * 10, 6)) / 10)  # 先去掉浮點誤差，避免 1.1 變成 1.2


def kpi_strings(ws, issue_url):
    """issue_list → {issue: kpi_ee_str}。與活頁公式同義；自行計算是因為程式產生的草稿沒有公式的計算結果。"""
    result = {}
    for r in ws.iter_rows(min_row=2, values_only=True):
        issue, text, title, ticket = r[0], r[1], r[2], r[7]
        if issue is None or issue in result:  # 重複時取第一筆，同 VLOOKUP
            continue
        if text and not is_formula(text):
            result[issue] = text
        elif title:
            result[issue] = f"{title} {ticket or ''}：99999。{issue_url}{issue}"
    return result


def issue_note(row, kpi):
    issue, snippet, note = row[0], row[7], row[8]
    if note and not is_formula(note):
        return note  # 人工改寫過的備註
    if issue not in kpi:
        raise DraftError(f"#{issue} 在 issue_list 沒有資料或沒有標題，請先在草稿補上")
    text = kpi[issue]
    return text.replace("99999", str(snippet)) if snippet else text.replace("：99999。", " ")


def read_draft(path, issue_url):
    """回傳所有資料列 [{ym, task, hour, date, level, note, issue}]。"""
    wb = load_book(path)
    check_headers(wb, path)
    ws_list, ws_issue, ws_general = (wb[s] for s in DRAFT_HEADERS)
    kpi = kpi_strings(ws_list, issue_url)
    rows = []
    for n, r in enumerate(ws_issue.iter_rows(min_row=2, values_only=True), start=2):
        if r[0] is not None:
            rows.append({"src": f"draft_web_issue 第 {n} 列", "ym": r[2], "task": r[3], "hour": r[4], "date": r[5],
                         "level": r[6], "issue": r[0], "raw": r})
    for n, r in enumerate(ws_general.iter_rows(min_row=2, values_only=True), start=2):
        if r[0] is not None:
            rows.append({"src": f"draft_web_general 第 {n} 列", "ym": r[0], "task": r[1], "hour": r[2], "date": r[3],
                         "level": r[4], "issue": None, "note": r[6]})
    return rows, kpi


def check_rows(rows, kpi):
    """補上備註並檢查必要欄位，一次列出全部問題。"""
    problems = []
    for r in rows:
        if r["issue"] is not None:
            r["note"] = issue_note(r.pop("raw"), kpi)
        if r["task"] not in TASKS:
            problems.append(f"{r['src']}：task_details「{r['task']}」不在 TASKS 對照表")
        elif r["level"] not in TASKS[r["task"]][2]:
            problems.append(f"{r['src']}：level 應為 難／中／易，目前是「{r['level']}」")
        if not isinstance(r["hour"], (int, float)):
            problems.append(f"{r['src']}：task_hour 不是數字：{r['hour']!r}")
        if not isinstance(r["date"], datetime):
            problems.append(f"{r['src']}：last_date 不是日期：{r['date']!r}")
        elif f"Y{r['date']:%Y}M{r['date']:%m}" != r["ym"]:
            log.warning("  %s：last_date %s 不在 %s", r["src"], r["date"].strftime("%Y-%m-%d"), r["ym"])
        if not r["note"] or is_formula(r["note"]):
            problems.append(f"{r['src']}：final_note 是空白或公式")
    if problems:
        raise DraftError("草稿有資料要先修正：\n  " + "\n  ".join(problems))
    return rows


# ── 草稿 → ready 資料列 ───────────────────────────────────

def web_values(r, now, dept, user_id, user_name):
    code, name, _ = TASKS[r["task"]]
    return [None, FACTORY, dept, code, name, user_id, user_name, int(r["date"].strftime("%Y%m%d")),
            round_up(r["hour"]), None, None, None, r["note"], r["level"], None, now, None]


def estimate(r):
    """預估的實際績效時數 = 實際工作工時/件數 × 預計績效時數 × 滿意度。"""
    return number(round_up(r["hour"]) * TASKS[r["task"]][2][r["level"]] * SATISFACTION)


def mail_values(ym, rows, now):
    tickets = sorted((r for r in rows if r["task"] == "資訊維護單"), key=lambda r: r["issue"])
    docs = [r for r in rows if r["task"] == "資訊文件"]

    def join(items):
        return "\n".join(r["note"] for r in items) or None

    return [ym, None, join(tickets), None, join(docs), None, None, now, None]


# ── 寫 ready ──────────────────────────────────────────────

def last_row(ws, col):
    return next(n for n in range(ws.max_row, 0, -1) if ws.cell(n, col).value is not None)


def append_rows(ws, key_col, first_row, rows, wrap_cols, stamp_cols):
    """接在最後一筆之後。已有資料列就沿用其格式；從範本開始時沒有資料列可沿用，改以標題列的框線設定格式。"""
    last = last_row(ws, key_col)
    for n, values in enumerate(rows, start=last + 1):
        for col, value in enumerate(values, start=1):
            cell = ws.cell(n, col, value)
            if last >= first_row:
                cell._style = copy(ws.cell(last, col)._style)
                continue
            head = ws.cell(1, col)
            cell.font = Font(name=head.font.name, size=head.font.size)
            cell.border = copy(head.border)
            cell.alignment = Alignment(vertical="center" if ws.title == WEB else "top", wrap_text=col in wrap_cols)
            if col in stamp_cols:
                cell.number_format = STAMP_FORMAT
        ws.row_dimensions[n].height = None  # 由 Excel 依內容自動調整


def apply_layout(ws):
    """套用 WIDTHS、HEADER_FILLS 與縮放比例。"""
    ws.column_dimensions.clear()  # 來源檔把相鄰欄合併設定寬度，先清掉才能逐欄指定
    for letter, width in WIDTHS[ws.title].items():
        ws.column_dimensions[letter].width = width
    for cell in ws[1]:
        if cell.value in HEADER_FILLS:
            cell.fill = HEADER_FILLS[cell.value]
    ws.sheet_view.zoomScale = ZOOM


def insert_column(ws, col, style_col):
    """在 col 插入空白欄，原本的欄位往右移；資料列的格式沿用 style_col。"""
    ws.insert_cols(col)
    for n in range(2, ws.max_row + 1):
        ws.cell(n, col)._style = copy(ws.cell(n, style_col)._style)


def complete_header(ws, header):
    """補上 ADDED_HEADERS 裡缺少的標題（格式沿用左邊一欄），必要時插入一欄；其餘標題必須與預期相同。

    有補上任何標題時回傳 True。
    """
    actual = [c.value for c in ws[1]]
    changed = False
    for col, name in enumerate(header, start=1):
        value = actual[col - 1] if col <= len(actual) else None
        if value == name:
            continue
        if name not in ADDED_HEADERS or name in actual:
            raise DraftError(f"【{ws.title}】第 {col} 欄的標題應為「{name}」，目前是「{value}」")
        if value is not None:  # 舊的 ready 沒有「難易度」「可登錄」，這個位置是「生成時戳」
            insert_column(ws, col, style_col=4)
            actual.insert(col - 1, name)
        ws.cell(1, col, name)._style = copy(ws.cell(1, col - 1)._style)
        changed = True
    return changed


# ── 主流程 ────────────────────────────────────────────────

def ready_path(out_dir, year, month):
    return out_dir / f"kpi_Y{year}M{month:02d}_ready.xlsx"


def locate(path):
    """output/ 沒有時，改用 output/history/ 裡的同名檔。"""
    moved = path.parent / "history" / path.name
    return moved if not path.exists() and moved.exists() else path


def run(args):
    if not re.fullmatch(r"\d{4}(0[1-9]|1[0-2])", args.month):
        raise DraftError(f"--month 格式應為 YYYYMM，例如 202612：{args.month}")
    year, month = int(args.month[:4]), int(args.month[4:])
    ym = f"Y{year}M{month:02d}"
    env = args.root / ".env"
    dept, user_id, user_name, issue_url = (
        read_env(env, k) for k in ("KPI_DEPT", "KPI_USER_ID", "KPI_USER_NAME", "KPI_ISSUE_URL"))
    out_dir = args.root / "output"
    history = out_dir / "history"
    draft = locate(draft_path(out_dir, year, month))
    target = ready_path(out_dir, year, month)
    from_template = args.from_template or month == 1
    base = args.root / "template" / "template.xlsx" if from_template else locate(ready_path(out_dir, year, month - 1))

    if not draft.exists():
        raise DraftError(f"找不到 {draft}：請先執行 K1_01_make_draft.py 產出當月草稿")
    if not base.exists():
        raise DraftError(f"找不到 {base}" + ("" if from_template else "：要從範本重建整年請加 --from-template"))
    if target.exists() and not args.force and not args.dry_run:
        raise DraftError(f"{target.name} 已存在；重做會蓋掉其中的人工修改，確定要重做請加 --force（會先備份）")
    if (draft.parent / f"~${draft.name}").exists():
        log.warning("%s 正在 Excel 開啟中，讀到的是最後一次存檔的內容", draft.name)
    if not args.dry_run:
        for path in (target,) if from_template else (base, target):
            if path.exists():
                check_not_open(path)

    log.info("草稿：%s", draft)
    log.info("基底：%s", base)
    all_rows, kpi = read_draft(draft, issue_url)
    months = sorted({r["ym"] for r in all_rows if r["ym"][:5] == ym[:5] and r["ym"] <= ym}) if from_template else [ym]
    rows = check_rows([r for r in all_rows if r["ym"] in months], kpi)
    if not any(r["ym"] == ym for r in rows):
        raise DraftError(f"{draft.name} 沒有 {ym} 的資料列")
    rows.sort(key=lambda r: r["date"])  # 同一天維持草稿的順序

    wb = load_book(base)
    for sheet in (WEB, MAIL):
        if sheet not in wb.sheetnames:
            raise DraftError(f"{base.name} 缺少活頁【{sheet}】")
    web, mail = wb[WEB], wb[MAIL]
    for ws, header in ((web, WEB_HEADER), (mail, MAIL_HEADER)):
        if complete_header(ws, header) or from_template:
            apply_layout(ws)
    if any(str(r[0]).startswith(f"{year}{month:02d}") for r in web.iter_rows(min_row=2, min_col=8, max_col=8,
                                                                            values_only=True)) or \
            any(r[0] == ym for r in mail.iter_rows(min_row=MAIL_FIRST_ROW, max_col=1, values_only=True)):
        raise DraftError(f"{base.name} 裡已經有 {ym} 的資料，繼續會重複")

    now = datetime.now().replace(microsecond=0)
    web_rows = [web_values(r, now, dept, user_id, user_name) for r in rows]
    mail_rows = [mail_values(m, [r for r in rows if r["ym"] == m], now) for m in months]
    append_rows(web, 4, 2, web_rows, wrap_cols={13}, stamp_cols={16, 17})
    append_rows(mail, 1, MAIL_FIRST_ROW, mail_rows, wrap_cols=set(range(2, 8)), stamp_cols={8, 9})

    log.info("【%s】新增 %d 筆，預估績效時數合計 %s", WEB, len(web_rows), number(sum(estimate(r) for r in rows)))
    for r, v in zip(rows, web_rows):
        log.info("  + %s | %s %s | %s | %s | 預估 %s | %s", v[7], v[3], v[4], r["level"], v[8], estimate(r),
                 r["note"].replace("\n", " / "))
    log.info("【%s】新增 %d 列", MAIL, len(mail_rows))
    for v in mail_rows:
        log.info("  + %s | 應用IT提升業務效率 %d 件 | 系統文件建立：%s", v[0], sum(
            r["ym"] == v[0] and r["task"] == "資訊維護單" for r in rows), (v[4] or "（空白）").replace("\n", " / "))

    # 需要人工確認的事項
    choices = [r for r in rows if len(set(TASKS[r["task"]][2].values())) > 1]
    if choices and all(r["level"] == "中" for r in choices):
        log.warning("%d 筆會受難易度影響的項目 level 全是「中」，請確認是否已在草稿調整過", len(choices))
    for r in rows:
        if (r["task"], r["level"]) in ESTIMATED:
            log.warning("  %s「%s」的預計績效時數是推估值，登打後請核對：%s", r["task"], r["level"], r["note"].split("\n")[0])
        if r["task"] not in ("資訊維護單", "資訊文件") and r["issue"] is None and DOC_HINT.search(r["note"]):
            log.info("  提示：可能也算「系統文件建立」，需要時請自行補到 %s：%s", MAIL, r["note"].split("\n")[0])

    summary = f"{WEB} +{len(web_rows)}、{MAIL} +{len(mail_rows)}"
    if args.dry_run:
        log.info("試跑結束，沒有寫入任何活頁簿：%s", summary)
        return
    if target.exists():
        backup(target, history)
    save_book(wb, target)
    if not from_template and base.parent != history:
        archive(base, history)  # 當月 ready 寫好後才移動，中途失敗時上個月 ready 仍在原位
    log.info("完成：%s（%s）", target, summary)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--month", required=True, help="要整理的月份 YYYYMM，例如 202612")
    ap.add_argument("--dry-run", action="store_true", help="只列出會新增的資料，不寫任何檔案（含 log）")
    ap.add_argument("--force", action="store_true", help="當月 ready 已存在時，備份後重做")
    ap.add_argument("--from-template", action="store_true", help="不接續上個月 ready，改從範本重建當年 1 月到當月")
    ap.add_argument("--root", type=Path, default=SKILL_DIR, help="含 output/、template/、.env 的資料夾（預設為本 skill）")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    setup_log(None if args.dry_run else args.root / "output" / "_logs" / "K1_02_organize_monthly_report.log")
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
