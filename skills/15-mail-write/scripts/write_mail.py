#!/usr/bin/env python3
r"""
write_mail.py — 在本機 Outlook（桌面版）建立郵件草稿。只建草稿，絕不呼叫 Send()，
寄出一律由使用者自己在 Outlook 裡按。

需求：Windows、已安裝並設定好帳號的 Outlook 桌面版、pywin32（在 skill 資料夾執行 poetry install，裝進 .venv）。
寄件帳號：讀 .env 的 MAIL_ACCOUNT（複製 .env.example 並填入），對應 Outlook 設定檔裡已加好的帳號。
Outlook 沒開時會在背景啟動；若跳出「程式存取」安全性提示，請在 Outlook 視窗中允許。

用法（在 skill 資料夾執行）：
    python scripts/write_mail.py --to a@x.com --subject "主旨" --body "內文" --dry-run   # 先預覽，不建草稿
    python scripts/write_mail.py --to a@x.com --cc b@y.com --subject "主旨" --body "內文"  # 實際建草稿
    python scripts/write_mail.py --to a@x.com --subject "主旨" --body-file note.txt --attach report.pdf
    python scripts/write_mail.py --to a@x.com --subject "主旨" --html-body-file templates/範本.html  # HTML 內文（排版範本）
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from types import SimpleNamespace

try:
    from dotenv import load_dotenv  # type: ignore
except ImportError:
    load_dotenv = None

SKILL_DIR = Path(__file__).resolve().parents[1]  # write_mail.py\..\..
OUTPUT_DIR = SKILL_DIR / "output"
LOG_DIR = OUTPUT_DIR / "_logs"
ENV_FILE = SKILL_DIR / ".env"

ALLOWED_ATTACH_EXT = {".docx", ".pptx", ".xlsx", ".pdf", ".jpg", ".jpeg", ".png"}
MAX_ATTACH_BYTES = 15 * 1024 * 1024  # 15 MB，每個附件各自的上限

OL_MAIL_ITEM = 0  # olMailItem


def _join(addrs: list[str] | None) -> str:
    return "; ".join(a.strip() for a in (addrs or []) if a.strip())


def validate_attachments(paths: list[str]) -> list[Path]:
    """逐一檢查附件存在、副檔名在白名單內、單檔不超過 15MB；任一檔案不合格就直接報錯中止，不建立任何草稿。"""
    out = []
    for raw in paths:
        p = Path(raw)
        if not p.is_file():
            raise ValueError(f"附件不存在：{raw}")
        ext = p.suffix.lower()
        if ext not in ALLOWED_ATTACH_EXT:
            allowed = "、".join(sorted(ALLOWED_ATTACH_EXT))
            raise ValueError(f"附件副檔名不允許：{raw}（只接受 {allowed}）")
        size = p.stat().st_size
        if size > MAX_ATTACH_BYTES:
            raise ValueError(f"附件超過 15MB：{raw}（{size / 1024 / 1024:.1f}MB）")
        out.append(p.resolve())
    return out


def load_mail_account() -> str | None:
    if load_dotenv is not None and ENV_FILE.is_file():
        load_dotenv(ENV_FILE)
    import os
    return os.environ.get("MAIL_ACCOUNT") or None


def find_account(ns, smtp: str):
    """在目前 Outlook 設定檔的帳號清單中，找 SMTP 位址相符的 Account（大小寫不分）。找不到回傳 None。"""
    smtp_lower = smtp.strip().lower()
    for acc in ns.Session.Accounts if hasattr(ns, "Session") else ns.Accounts:
        try:
            if str(acc.SmtpAddress).strip().lower() == smtp_lower:
                return acc
        except Exception:
            continue
    return None


def render_preview(a: argparse.Namespace | SimpleNamespace, body: str, is_html: bool, attachments: list[Path], account: str | None) -> str:
    lines = [
        "將建立以下草稿（尚未建立，--dry-run 僅預覽）：",
        f"- 寄件帳號：{account or '（.env 未設定 MAIL_ACCOUNT，使用 Outlook 預設帳號）'}",
        f"- 收件者：{_join(a.to) or '—'}",
        f"- 副本：{_join(a.cc) or '—'}",
        f"- 密件副本：{_join(a.bcc) or '—'}",
        f"- 主旨：{a.subject}",
        f"- 附件：{', '.join(p.name for p in attachments) or '—'}",
        "",
        "內文（HTML 原始碼，Outlook 會依此排版顯示）：" if is_html else "內文：",
        body,
    ]
    return "\n".join(lines)


def create_draft(a: argparse.Namespace | SimpleNamespace, body: str, is_html: bool, attachments: list[Path], account_smtp: str | None) -> dict:
    try:
        import win32com.client  # type: ignore
    except ImportError:
        sys.exit("需要 pywin32：在 skill 資料夾執行 poetry install，再用 poetry run python 執行")

    import pywintypes  # type: ignore  # 隨 pywin32 安裝
    try:
        outlook = win32com.client.Dispatch("Outlook.Application")
        ns = outlook.GetNamespace("MAPI")
    except pywintypes.com_error as e:
        #-- com_error 的 hresult 即 args[0]；pywin32 型別 stub 沒宣告 hresult
        if e.args[0] in (-2147221005, -2147221164):
            sys.exit("找不到傳統版 Outlook 桌面版（COM 元件 Outlook.Application 未註冊）。\n"
                     "新版 Outlook（Outlook for Windows）不支援 COM，本腳本無法使用；"
                     "請在有傳統版 Outlook 的電腦執行。")
        raise

    mail = outlook.CreateItem(OL_MAIL_ITEM)
    if a.to:
        mail.To = _join(a.to)
    if a.cc:
        mail.CC = _join(a.cc)
    if a.bcc:
        mail.BCC = _join(a.bcc)
    mail.Subject = a.subject
    if is_html:
        mail.HTMLBody = body  # 設定 HTMLBody 時 Outlook 會自動把格式切成 olFormatHTML
    else:
        mail.Body = body

    account = find_account(ns, account_smtp) if account_smtp else None
    if account_smtp and account is None:
        sys.exit(f".env 的 MAIL_ACCOUNT={account_smtp} 在這台 Outlook 的設定檔裡找不到對應帳號，"
                 "請確認帳號拼字，或先用 Outlook 把這個帳號加進設定檔。")
    if account is not None:
        mail.SendUsingAccount = account

    for p in attachments:
        mail.Attachments.Add(str(p))

    mail.Recipients.ResolveAll()  # 把收件者名稱（含部門群組顯示名稱）解析成通訊錄項目，解析不到也不中止
    mail.Save()
    return {
        "entry_id": mail.EntryID,
        "folder": mail.Parent.Name if hasattr(mail, "Parent") else "草稿",
        "account": account_smtp or "（Outlook 預設帳號）",
    }


def log_draft(result: dict, a: argparse.Namespace | SimpleNamespace, is_html: bool, attachments: list[Path], created_at: dt.datetime) -> Path:
    """只記建立了哪封草稿（時間／帳號／收件者／主旨／附件檔名／內文格式），不記內文。"""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"draft_{created_at:%Y%m%d}.log"
    line = (f"{created_at:%Y-%m-%d %H:%M:%S}\t帳號={result['account']}\t"
            f"收件者={_join(a.to)}\t副本={_join(a.cc)}\t密件副本={_join(a.bcc)}\t"
            f"主旨={a.subject}\t內文格式={'HTML' if is_html else '純文字'}\t"
            f"附件={','.join(p.name for p in attachments) or '—'}\t"
            f"資料夾={result['folder']}\tEntryID={result['entry_id']}\n")
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line)
    return log_path


# ---- draft_dx_promotion_v1.py / draft_dx_promotion_v2.py 共用邏輯 ----
# 兩個版本除了範本與內文欄位不同，收件者預設群組、date/time/location 等共用參數、
# 以及「組 namespace → 驗證附件 → 讀帳號 → dry-run 或建草稿＋記錄＋印出結果」的流程完全相同。

DX_PROMOTION_BASIC_FILE = SKILL_DIR / "jobs" / "dx_promotion_basic.json"


def _load_dx_promotion_basic() -> dict:
    """收件者／副本與活動時間地點等固定不變的基本資訊改放 jobs/dx_promotion_basic.json 維護，不寫死在程式碼裡；
    檔案不存在或格式不對時整組退回空值（to/cc 用空清單，其餘欄位用空字串），讓使用者自行用對應參數指定。"""
    try:
        data = json.loads(DX_PROMOTION_BASIC_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {
        "to": [str(x) for x in data.get("to", [])],
        "cc": [str(x) for x in data.get("cc", [])],
        "time": str(data.get("time", "")),
        "location": str(data.get("location", "")),
        "location_note": str(data.get("location_note", "")),
        "signup_url": str(data.get("signup_url", "")),
    }


_DX_PROMOTION_BASIC = _load_dx_promotion_basic()
DX_PROMOTION_DEFAULT_TO = _DX_PROMOTION_BASIC["to"]
DX_PROMOTION_DEFAULT_CC = _DX_PROMOTION_BASIC["cc"]
DX_PROMOTION_DEFAULT_TIME = _DX_PROMOTION_BASIC["time"]
DX_PROMOTION_DEFAULT_LOCATION = _DX_PROMOTION_BASIC["location"]
DX_PROMOTION_DEFAULT_LOCATION_NOTE = _DX_PROMOTION_BASIC["location_note"]
DX_PROMOTION_DEFAULT_SIGNUP_URL = _DX_PROMOTION_BASIC["signup_url"]


def dx_promotion_subject(date_obj: dt.date) -> str:
    """對應 10-mail-read 的 kd01_info_dx_by_workshop 類別，固定的主旨格式。"""
    return f"📢【數位開箱日 Office Hour】活動說明及報名連結 ({date_obj:%Y/%m/%d})"


def parse_dx_promotion_date(ap: argparse.ArgumentParser, date_str: str) -> dt.date:
    try:
        return dt.date.fromisoformat(date_str)
    except ValueError:
        ap.error("--date 格式需為 yyyy-mm-dd，例如 2026-12-25")


def add_dx_promotion_args(ap: argparse.ArgumentParser) -> None:
    """加入 date/time/location/location-note/signup-url 這些共用活動參數。"""
    ap.add_argument("--date", required=True, help="活動日期，yyyy-mm-dd（例如 2026-12-25）")
    ap.add_argument("--time", default=DX_PROMOTION_DEFAULT_TIME, help=f"活動時間，預設「{DX_PROMOTION_DEFAULT_TIME}」")
    ap.add_argument("--location", default=DX_PROMOTION_DEFAULT_LOCATION, help=f"地點，預設「{DX_PROMOTION_DEFAULT_LOCATION}」")
    ap.add_argument("--location-note", default=DX_PROMOTION_DEFAULT_LOCATION_NOTE, help="地點備註")
    ap.add_argument("--signup-url", default=DX_PROMOTION_DEFAULT_SIGNUP_URL, help="報名連結")


def add_dx_promotion_send_args(ap: argparse.ArgumentParser) -> None:
    """加入 video-title/video-desc 與收件者、附件、主旨、dry-run 這些共用寄送參數。"""
    ap.add_argument("--video-title", required=True, help="本期播放影片標題")
    ap.add_argument("--video-desc", required=True, help="影片簡介內容")
    ap.add_argument("--subject", default=None, help="主旨，預設依 --date 組成 kd01 類別的固定主旨格式")
    ap.add_argument("--to", action="append", default=None,
                     help=f"收件者，可重複；不給則用預設群組（{len(DX_PROMOTION_DEFAULT_TO)} 個）")
    ap.add_argument("--cc", action="append", default=None,
                     help=f"副本，可重複；不給則用預設群組（{len(DX_PROMOTION_DEFAULT_CC)} 個）")
    ap.add_argument("--bcc", action="append", default=[], help="密件副本，可重複")
    ap.add_argument("--attach", action="append", default=[], metavar="PATH",
                     help=f"附件路徑，可重複；只接受 {'/'.join(sorted(ALLOWED_ATTACH_EXT))}，單檔上限 15MB")
    ap.add_argument("--dry-run", action="store_true", help="只印出預覽，不呼叫 Outlook、不建立草稿")


def run_dx_promotion_draft(a: argparse.Namespace, body: str, is_html: bool) -> int:
    """組收件者 namespace → 驗證附件 → 讀帳號 → dry-run 預覽或實際建草稿＋記錄＋印出結果。"""
    from types import SimpleNamespace

    ns = SimpleNamespace(
        to=a.to or DX_PROMOTION_DEFAULT_TO,
        cc=a.cc or DX_PROMOTION_DEFAULT_CC,
        bcc=a.bcc,
        subject=a.subject,
    )

    try:
        attachments = validate_attachments(a.attach)
    except ValueError as e:
        sys.exit(str(e))

    account_smtp = load_mail_account()

    if a.dry_run:
        print(render_preview(ns, body, is_html, attachments, account_smtp))
        return 0

    created_at = dt.datetime.now()
    result = create_draft(ns, body, is_html, attachments, account_smtp)
    log_path = log_draft(result, ns, is_html, attachments, created_at)
    print(f"已建立草稿（未寄出）：資料夾={result['folder']}、帳號={result['account']}、EntryID={result['entry_id']}")
    print(f"請自行到 Outlook 草稿匣檢查後按寄出。記錄：{log_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="write_mail", description="在本機 Outlook 建立郵件草稿（唯建草稿，不寄出）")
    ap.add_argument("--to", action="append", default=[], help="收件者 email，可重複")
    ap.add_argument("--cc", action="append", default=[], help="副本 email，可重複")
    ap.add_argument("--bcc", action="append", default=[], help="密件副本 email，可重複")
    ap.add_argument("--subject", required=True, help="主旨")
    body_group = ap.add_mutually_exclusive_group(required=True)
    body_group.add_argument("--body", help="純文字內文")
    body_group.add_argument("--body-file", help="純文字內文檔案路徑（UTF-8）")
    body_group.add_argument("--html-body-file", help="HTML 內文檔案路徑（UTF-8），用於排版範本（見 templates/）")
    ap.add_argument("--attach", action="append", default=[], metavar="PATH",
                    help=f"附件路徑，可重複；只接受 {'/'.join(sorted(ALLOWED_ATTACH_EXT))}，單檔上限 15MB")
    ap.add_argument("--dry-run", action="store_true", help="只印出預覽，不呼叫 Outlook、不建立草稿")
    a = ap.parse_args(argv)

    if not a.to:
        ap.error("--to 至少要有一個收件者")

    is_html = a.html_body_file is not None
    if is_html:
        body = Path(a.html_body_file).read_text(encoding="utf-8")
    elif a.body is not None:
        body = a.body
    else:
        body = Path(a.body_file).read_text(encoding="utf-8")

    try:
        attachments = validate_attachments(a.attach)
    except ValueError as e:
        sys.exit(str(e))

    account_smtp = load_mail_account()

    if a.dry_run:
        print(render_preview(a, body, is_html, attachments, account_smtp))
        return 0

    created_at = dt.datetime.now()
    result = create_draft(a, body, is_html, attachments, account_smtp)
    log_path = log_draft(result, a, is_html, attachments, created_at)
    print(f"已建立草稿（未寄出）：資料夾={result['folder']}、帳號={result['account']}、EntryID={result['entry_id']}")
    print(f"請自行到 Outlook 草稿匣檢查後按寄出。記錄：{log_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
