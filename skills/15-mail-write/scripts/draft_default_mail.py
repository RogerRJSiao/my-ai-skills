#!/usr/bin/env python3
r"""
draft_default_mail.py — 用通用範本（{{...}} 佔位符）＋任意變數建立郵件草稿；沒給 --template 時
用 templates/temp_default_mail.txt 當樣板。純文字 .txt 範本當純文字內文，.html 範本當 HTML 內文。
只建草稿，不寄出（同 write_mail.py）。

用法（在 skill 資料夾執行）：
    python scripts/draft_default_mail.py --to a@x.com --subject "主旨" \
        --var 收件人="王小明" --var 事項說明="……" --var 寄件人="資訊部" --dry-run

    python scripts/draft_default_mail.py --template templates/其他範本.html --to a@x.com --subject "主旨" \
        --var 標題="……" --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import write_mail  # noqa: E402  （同目錄的 scripts/write_mail.py，重用建草稿／記錄／帳號邏輯）

DEFAULT_TEMPLATE = write_mail.SKILL_DIR / "templates" / "temp_default_mail.txt"


def parse_vars(items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            sys.exit(f"--var 格式需為 key=value，收到：{item}")
        key, value = item.split("=", 1)
        out[key] = value
    return out


def build_body(template_path: Path, variables: dict[str, str]) -> str:
    content = template_path.read_text(encoding="utf-8")
    for key, value in variables.items():
        content = content.replace("{{" + key + "}}", value)
    remaining = sorted(set(re.findall(r"\{\{[^{}]+\}\}", content)))
    if remaining:
        sys.exit(f"範本還有未代換的佔位符：{'、'.join(remaining)}（用 --var 名稱=值 補齊，名稱要跟範本裡的 {{...}} 一致）")
    return content


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="draft_default_mail",
                                  description="用通用範本＋{{...}} 變數建立郵件草稿（唯建草稿，不寄出）")
    ap.add_argument("--template", default=str(DEFAULT_TEMPLATE),
                     help=f"範本檔路徑，預設 {DEFAULT_TEMPLATE.relative_to(write_mail.SKILL_DIR)}")
    ap.add_argument("--var", action="append", default=[], metavar="KEY=VALUE",
                     help="範本佔位符代換值，可重複，例如 --var 收件人=王小明")
    ap.add_argument("--to", action="append", default=[], help="收件者 email，可重複")
    ap.add_argument("--cc", action="append", default=[], help="副本 email，可重複")
    ap.add_argument("--bcc", action="append", default=[], help="密件副本 email，可重複")
    ap.add_argument("--subject", required=True, help="主旨")
    ap.add_argument("--attach", action="append", default=[], metavar="PATH",
                     help=f"附件路徑，可重複；只接受 {'/'.join(sorted(write_mail.ALLOWED_ATTACH_EXT))}，單檔上限 15MB")
    ap.add_argument("--dry-run", action="store_true", help="只印出預覽，不呼叫 Outlook、不建立草稿")
    a = ap.parse_args(argv)

    if not a.to:
        ap.error("--to 至少要有一個收件者")

    template_path = Path(a.template)
    if not template_path.is_absolute():
        template_path = write_mail.SKILL_DIR / template_path
    if not template_path.is_file():
        sys.exit(f"範本檔不存在：{template_path}")

    body = build_body(template_path, parse_vars(a.var))
    is_html = template_path.suffix.lower() == ".html"

    try:
        attachments = write_mail.validate_attachments(a.attach)
    except ValueError as e:
        sys.exit(str(e))

    account_smtp = write_mail.load_mail_account()

    if a.dry_run:
        print(write_mail.render_preview(a, body, is_html, attachments, account_smtp))
        return 0

    created_at = dt.datetime.now()
    result = write_mail.create_draft(a, body, is_html, attachments, account_smtp)
    log_path = write_mail.log_draft(result, a, is_html, attachments, created_at)
    print(f"已建立草稿（未寄出）：資料夾={result['folder']}、帳號={result['account']}、EntryID={result['entry_id']}")
    print(f"請自行到 Outlook 草稿匣檢查後按寄出。記錄：{log_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
