#!/usr/bin/env python3
r"""
read_mail.py — 從本機 Outlook（桌面版）讀取主旨符合條件的郵件。只讀，不寄信、不改信件狀態。

需求：Windows、已安裝並設定好帳號的 Outlook 桌面版、pywin32（在 skill 資料夾執行 poetry install，裝進 .venv）。
Outlook 沒開時會在背景啟動；若跳出「程式存取」安全性提示，請在 Outlook 視窗中允許。

用法（在 skill 資料夾執行）：
    python scripts/read_mail.py --subject "系統維護"                 # 收件匣、近 30 天、主旨包含
    python scripts/read_mail.py --subject "【系統維護】ERP" --exact  # 主旨完全相同
    python scripts/read_mail.py --subject "週報" --days 90 --limit 5 --body
    python scripts/read_mail.py --subject "週報" --folder sent       # 寄件備份
    python scripts/read_mail.py --subject "週報" --folder all        # 整個信箱（含封存子資料夾），預設跳過草稿、已刪除等
    python scripts/read_mail.py --subject "週報" --folder all --include-all   # 連草稿、已刪除的項目等也搜
    python scripts/read_mail.py --subject "週報" --exclude 自動回覆 --exclude RE:   # 排除主旨含這些字的信
    python scripts/read_mail.py --subject "程式錯誤通知" --subject "程式錯誤訊息" --folder all --days 7 --limit 200 --body --save
        # → output/kd60_error_erp_platform/all/mail_outlook_kd60_error_erp_platform_7d_200l_yyyymmdd_hhMMss.md（兩個主旨合併一份）
    python scripts/read_mail.py --subject "週報" --out "weekly_{date}_{time}.md"   # 存到 output/weekly_yyyymmdd_hhMMss.md

--out 的相對路徑一律放在 skill 資料夾的 output/（read_mail.py 的 ..\..\output），
{date} 換成讀取日期 yyyymmdd、{time} 換成讀取時間 hhMMss（24 小時制）；副檔名決定格式：.md → Markdown、.json → JSON、其他 → 純文字。
已存在的檔案不覆寫。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

FOLDERS = {"inbox": 6, "sent": 5, "drafts": 16, "deleted": 3}  # OlDefaultFolders
MAIL_CLASS = 43  # olMail
OL_MAIL_ITEM = 0  # Folder.DefaultItemType of mail folders (1 行事曆、2 連絡人、3 工作、4 日誌、5 記事)
# --folder all 預設跳過的系統資料夾（OlDefaultFolders 代號，不靠顯示名稱；子資料夾一併跳過）
SKIP_DEFAULT_FOLDERS = {
    16: "Drafts",          # 草稿
    3: "DeletedItems",     # 已刪除的項目
    23: "Junk",            # 垃圾郵件
    4: "Outbox",           # 寄件匣（還沒寄出）
    20: "SyncIssues",      # 同步問題
    19: "Conflicts",       # 同步問題/衝突
    21: "LocalFailures",   # 同步問題/本機失敗
    22: "ServerFailures",  # 同步問題/伺服器失敗
    25: "RssFeeds",        # RSS 摘要
}
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "output"  # read_mail.py\..\..\output
CATEGORIES_FILE = Path(__file__).resolve().parents[1] / "categories.json"
SOURCE = "outlook"  # 來源信箱，寫進 --save 的檔名（之後若有 Gmail 版就是 gmail）


def _dasl_escape(s: str) -> str:
    return s.replace("'", "''")


def _norm(s: str) -> str:
    """Collapse every kind of whitespace (incl. \xa0) into single spaces."""
    return " ".join(str(s).split())


def clean_body(text: str) -> str:
    """Outlook's HTML-to-text Body puts a blank line after every paragraph and turns empty
    paragraphs (&nbsp;) into space-only lines. Strip trailing whitespace, treat
    whitespace-only lines as blank, and collapse each run of blank lines into one."""
    out, blank = [], False
    for line in str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.rstrip()
        if not line.strip():
            blank = bool(out)  # drop leading blanks
            continue
        if blank:
            out.append("")
        out.append(line)
        blank = False
    return "\n".join(out)


def _get(item, attr, default: Any = "") -> Any:
    """Non-mail items (auto-replies, reports) lack some properties; never fail on them."""
    try:
        v = getattr(item, attr)
        return default if v is None else v
    except Exception:
        return default


def _when(item):
    """Time the mail was sent. SentOn first: in Sent Items, ReceivedTime is stored only to
    the minute (seconds always :00). Unsent drafts have SentOn = 4501-01-01, so skip that."""
    for attr in ("SentOn", "ReceivedTime", "CreationTime"):
        t = _get(item, attr, None)
        if t is not None:
            try:
                if t.year >= 4500:
                    continue
                return dt.datetime(t.year, t.month, t.day, t.hour, t.minute, t.second)
            except Exception:
                continue
    return None


def _skip_ids(store) -> list[tuple[str, str]]:
    """(EntryID, display name) of the store's system folders to skip. A store without some
    of them (e.g. a PST file) just yields fewer."""
    out = []
    for fid in SKIP_DEFAULT_FOLDERS:
        try:
            f = store.GetDefaultFolder(fid)
            out.append((f.EntryID, f.Name))
        except Exception:
            continue
    return out


def _walk(folder, path, ns=None, skip=None, skipped=None):
    """Yield (folder, path) for folder and every subfolder.
    skip: None = no filtering; otherwise (EntryID, name) pairs (may be empty) whose
    folder and whole subtree are left out.
    Non-mail folders (calendar, contacts, tasks...) are not yielded, but their
    subfolders are still checked one by one. Left-out names go into `skipped`."""
    if skip is not None:
        try:
            eid = folder.EntryID
            #-- 有 skip 時呼叫端一定會帶 ns；放在 try 內，萬一為 None 仍落到 except（hit=None），行為不變
            assert ns is not None
            hit = next((name for sid, name in skip if eid == sid or ns.CompareEntryIDs(eid, sid)), None)
        except Exception:
            hit = None
        if hit is not None:
            if skipped is not None:
                skipped["system"].append(hit)
            return
        if _get(folder, "DefaultItemType", OL_MAIL_ITEM) != OL_MAIL_ITEM:
            if skipped is not None:
                skipped["non_mail"].append(_get(folder, "Name"))
        else:
            yield folder, path
    else:
        yield folder, path
    try:
        subs = list(folder.Folders)
    except Exception:
        subs = []
    for sub in subs:
        yield from _walk(sub, f"{path}/{sub.Name}", ns, skip, skipped)


def _record(item, path, with_body, body_chars):
    try:
        att = item.Attachments
        attachments = [att.Item(i).FileName for i in range(1, att.Count + 1)]
    except Exception:
        attachments = []
    when = _when(item)
    rec = {
        "subject": _get(item, "Subject"),
        "sender": _get(item, "SenderName"),
        "received": when.strftime("%Y-%m-%d %H:%M:%S") if when else "",
        "to": _get(item, "To"),
        "cc": _get(item, "CC"),
        "attachments": attachments,
        "folder": path,
        "is_mail": _get(item, "Class", None) == MAIL_CLASS,
    }
    if with_body:
        body = clean_body(_get(item, "Body"))
        rec["body"] = body[:body_chars]
        rec["body_truncated"] = len(body) > body_chars
    return rec


def search(subject: str | list[str], folder: str = "inbox", days: int = 30, limit: int = 20,
           exact: bool = False, with_body: bool = False, body_chars: int = 4000,
           exclude: list[str] | None = None, include_all: bool = False,
           info: dict | None = None) -> list[dict]:
    """folder: inbox / sent / drafts / deleted, or "all" = every mail folder of every mailbox,
    skipping drafts, deleted items, junk, outbox, sync issues and non-mail folders unless
    include_all. info (optional dict) receives {"system": [...], "non_mail": [...]} skipped names."""
    try:
        import win32com.client  # type: ignore
    except ImportError:
        sys.exit("需要 pywin32：在 skill 資料夾執行 poetry install，再用 poetry run python 執行")

    import pywintypes  # type: ignore  # 隨 pywin32 安裝
    try:
        ns = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
    except pywintypes.com_error as e:
        # CO_E_CLASSSTRING／REGDB_E_CLASSNOTREG：沒有註冊 Outlook.Application，
        # 通常是沒裝傳統版 Outlook，或只有新版 Outlook（olk.exe，不支援 COM）
        #-- com_error 的 hresult 即 args[0]；pywin32 型別 stub 沒宣告 hresult
        if e.args[0] in (-2147221005, -2147221164):
            sys.exit("找不到傳統版 Outlook 桌面版（COM 元件 Outlook.Application 未註冊）。\n"
                     "新版 Outlook（Outlook for Windows）不支援 COM，本腳本無法使用；"
                     "請在有傳統版 Outlook 的電腦執行，或改用 Microsoft 365 連接器。")
        raise
    skipped = {"system": [], "non_mail": []}
    if folder == "all":
        targets = []
        for store in ns.Stores:
            skip = None if include_all else _skip_ids(store)
            targets += _walk(store.GetRootFolder(), store.DisplayName, ns, skip, skipped)
        if include_all:
            skipped = {"system": [], "non_mail": []}
    else:
        box = ns.GetDefaultFolder(FOLDERS[folder])
        targets = [(box, box.Name)]

    subjects = [subject] if isinstance(subject, str) else list(subject)  # 多個主旨＝任一符合（OR）
    col = "\"urn:schemas:httpmail:subject\""
    if exact:
        conds = [f"{col} = '{_dasl_escape(x)}'" for x in subjects]
    else:
        # 主旨裡的空白可能是不換行空白（\xa0）：Outlook 端只用各段文字篩選，再在這裡以正規化空白比對
        conds = ["(" + " AND ".join(f"{col} LIKE '%{_dasl_escape(w)}%'" for w in (_norm(x).split(" ") or [x])) + ")"
                 for x in subjects]
    query = "@SQL=" + " OR ".join(conds)
    keys = [_norm(x) for x in subjects]
    since = dt.datetime.now() - dt.timedelta(days=days)
    excl = [x for x in (exclude or []) if x.strip()]

    out = []
    for box, path in targets:
        try:
            found = box.Items.Restrict(query)
        except Exception:
            continue  # folders that cannot be filtered (e.g. some system folders)
        item = found.GetFirst()
        while item is not None:
            when = _when(item)
            subj = _norm(_get(item, "Subject"))
            ok_text = (exact or any(k in subj for k in keys)) and not any(_norm(x) in subj for x in excl)
            if ok_text and (when is None or when >= since):
                out.append(_record(item, path, with_body, body_chars))
            item = found.GetNext()
    out.sort(key=lambda r: r["received"], reverse=True)  # 新到舊
    if info is not None:
        info.update({k: list(dict.fromkeys(v)) for k, v in skipped.items()})  # 去重、保留順序
    return out[:limit]


def scope_note(folder: str, include_all: bool, info: dict) -> str:
    """e.g. 'all（已排除：草稿、已刪除的項目…；非郵件資料夾 6 個）'."""
    if folder != "all":
        return folder
    if include_all:
        return "all（--include-all：含草稿、已刪除的項目等所有資料夾）"
    parts = []
    if info.get("system"):
        parts.append("、".join(info["system"]))
    if info.get("non_mail"):
        names = [n for n in info["non_mail"] if n and not n.startswith("{")]  # 隱藏系統資料夾名稱是 GUID
        shown = "、".join(names[:5]) + ("等" if len(names) > 5 or len(names) < len(info["non_mail"]) else "")
        parts.append(f"非郵件資料夾 {len(info['non_mail'])} 個（{shown}）")
    return f"all（已排除：{'；'.join(parts)}）" if parts else "all"


def render_text(mails: list[dict], header: str, with_body: bool) -> str:
    lines = [header]
    for i, m in enumerate(mails, 1):
        lines.append(f"\n[{i}] {m['received']}｜{m['sender']}｜{m['subject']}｜{m['folder']}")
        if m["attachments"]:
            lines.append(f"    附件：{', '.join(m['attachments'])}")
        if with_body:
            lines.append(m["body"].strip())
    return "\n".join(lines)


def render_md(mails: list[dict], a, read_at: dt.datetime, command: str = "", scope: str = "") -> str:
    match = "完全相同" if a.exact else "包含"
    lines = [
        f"# 郵件讀取結果：{'、'.join(a.subject)}",
        "",
        f"- 條件：主旨{match}{subjects_text(a.subject)}" + (f"；排除主旨含「{'、'.join(a.exclude)}」" if a.exclude else ""),
        f"- 範圍：{scope or a.folder}、近 {a.days} 天、最多 {a.limit} 封",
        f"- 讀取時間：{read_at:%Y-%m-%d %H:%M:%S}",
        f"- 來源：本機 Outlook",
        f"- 封數：{len(mails)}",
        f"- 執行指令：`{command}`",
    ]
    for i, m in enumerate(mails, 1):
        lines += [
            "",
            "---",
            "",
            f"## {i}. {m['subject']}",
            "",
            f"- 寄件者：{m['sender']}",
            f"- 寄出時間：{m['received']}",
            f"- 資料夾：{m['folder']}",
            f"- 收件者：{m['to'] or '—'}",
            f"- 副本：{m['cc'] or '—'}",
            f"- 附件：{', '.join(m['attachments']) or '—'}",
        ]
        if "body" in m:
            body = m["body"].strip().replace("\r\n", "\n")
            lines += ["", "### 內文", "", body]
            if m.get("body_truncated"):
                lines += ["", "_（內文過長，已截斷）_"]
    return "\n".join(lines) + "\n"


def subjects_text(subjects: list[str]) -> str:
    """「A」 or 「A」或「B」."""
    return "或".join(f"「{x}」" for x in subjects)


def category_of(subjects: list[str]) -> str:
    """Category for one or more --subject values; all of them must belong to the same category."""
    cats = {subject_category(x) for x in subjects}
    if len(cats) > 1:
        raise ValueError(f"--subject 分屬不同類別（{'、'.join(sorted(cats))}），--save 無法決定存到哪個資料夾；請分開執行")
    return cats.pop()


def subject_category(subject: str) -> str:
    """Category folder for a --subject value, from categories.json (whitespace-normalized equality)."""
    data = json.loads(CATEGORIES_FILE.read_text(encoding="utf-8"))
    key = _norm(subject)
    for cat, subjects in data.get("categories", {}).items():
        if any(_norm(x) == key for x in subjects):
            return cat
    return data.get("default", "z99_others")


def save_path(subject: str | list[str], folder: str, days: int, limit: int, read_at: dt.datetime,
              period: str | None = None) -> Path:
    """output/<類別>/<folder>/mail_<來源>_<類別>_<days>d_<limit>l_yyyymmdd_hhMMss.md;
    with period, it goes after the category code: kd60_error_erp_platform → kd60_daily_error_erp_platform.
    Also creates the five folder dirs (inbox/sent/drafts/deleted/all) under the category."""
    cat = category_of([subject] if isinstance(subject, str) else subject)
    for f in [*FOLDERS, "all"]:
        (OUTPUT_DIR / cat / f).mkdir(parents=True, exist_ok=True)
    name = cat
    if period:  # 排程執行（每天／每週）時標在類別代碼後面，手動執行不加
        code, _, rest = cat.partition("_")
        name = f"{code}_{period}_{rest}" if rest else f"{cat}_{period}"
    return OUTPUT_DIR / cat / folder / f"mail_{SOURCE}_{name}_{days}d_{limit}l_{read_at:%Y%m%d_%H%M%S}.md"


def resolve_out(raw: str, read_at: dt.datetime) -> Path:
    p = Path(raw.replace("{date}", f"{read_at:%Y%m%d}").replace("{time}", f"{read_at:%H%M%S}"))
    return p if p.is_absolute() else OUTPUT_DIR / p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="read_mail", description="讀取本機 Outlook 中主旨符合的郵件（唯讀）")
    ap.add_argument("--subject", required=True, action="append",
                    help="主旨關鍵字（預設為『包含』）；可重複，任一符合即算（例如同一類別的兩種主旨）")
    ap.add_argument("--exact", action="store_true", help="主旨必須完全相同")
    ap.add_argument("--folder", choices=[*FOLDERS, "all"], default="inbox", help="all = 整個信箱所有資料夾")
    ap.add_argument("--include-all", action="store_true",
                    help="搭配 --folder all：連草稿、已刪除的項目、垃圾郵件、寄件匣、同步問題、非郵件資料夾也搜")
    ap.add_argument("--days", type=int, default=30, help="只找最近 N 天（預設 30）")
    ap.add_argument("--limit", type=int, default=20, help="最多幾封（預設 20）")
    ap.add_argument("--exclude", action="append", default=[], metavar="TEXT",
                    help="主旨含此文字的信排除（可重複，例如 --exclude 自動回覆）")
    ap.add_argument("--body", action="store_true", help="一併輸出內文（純文字）")
    ap.add_argument("--json", action="store_true", help="終端機輸出 JSON")
    ap.add_argument("--save", action="store_true",
                    help="存成 Markdown，路徑自動決定：output/<主旨類別>/<folder>/mail_outlook_<類別>_<days>d_<limit>l_yyyymmdd_hhMMss.md"
                         "（類別見 categories.json）")
    ap.add_argument("--period", choices=["daily", "weekly"],
                    help="搭配 --save：檔名標上執行週期，例如 mail_outlook_kd60_daily_error_erp_platform_…（run_jobs.py 會自動加）")
    ap.add_argument("--out", help="寫到檔案；相對路徑放在 output/，{date} = 讀取日期 yyyymmdd、{time} = 讀取時間 hhMMss；不覆寫")
    a = ap.parse_args(argv)
    raw_args = sys.argv[1:] if argv is None else list(argv)
    command = subprocess.list2cmdline(["python", sys.argv[0].replace("\\", "/"), *raw_args])

    if a.save and a.out:
        ap.error("--save 與 --out 只能擇一")
    if a.period and not a.save:
        ap.error("--period 只能搭配 --save")
    if a.save:
        try:
            category_of(a.subject)  # 先確認存得了，避免白跑一次搜尋
        except ValueError as e:
            ap.error(str(e))

    read_at = dt.datetime.now()  # 固定讀取時間，讓 {date} 與輸出內容一致
    info: dict = {}
    mails = search(a.subject, a.folder, a.days, a.limit, a.exact, a.body, exclude=a.exclude,
                   include_all=a.include_all, info=info)
    scope = scope_note(a.folder, a.include_all, info)
    excl_note = f"、排除主旨含「{'、'.join(a.exclude)}」" if a.exclude else ""
    header = f"找到 {len(mails)} 封（{scope}、近 {a.days} 天、主旨{'=' if a.exact else '包含'}{subjects_text(a.subject)}{excl_note}）"


    # 沒有指定 --out / --save 時直接印到終端機
    if not a.out and not a.save:
        print(json.dumps(mails, ensure_ascii=False, indent=2) if a.json else render_text(mails, header, a.body))
        return 0

    out = save_path(a.subject, a.folder, a.days, a.limit, read_at, a.period) if a.save else resolve_out(a.out, read_at)
    if out.exists():
        sys.exit(f"{out} 已存在，不覆寫")  # 唯讀工具，避免覆蓋既有紀錄
    # 依副檔名決定輸出格式
    ext = out.suffix.lower()
    if ext == ".md":
        text = render_md(mails, a, read_at, command, scope)
    elif ext == ".json":
        text = json.dumps(mails, ensure_ascii=False, indent=2) + "\n"
    else:
        text = render_text(mails, header, a.body) + "\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"{header}\n已寫入 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
