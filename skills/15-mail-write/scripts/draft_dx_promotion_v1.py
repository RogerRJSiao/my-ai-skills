#!/usr/bin/env python3
r"""
draft_dx_promotion_v1.py — 建立「數位開箱日 Office Hour」活動通知草稿（HTML 排版，表格／綠色主題，
版面對應 2026/11/20 實際寄出的「📢【數位開箱日 Office Hour】活動說明及報名連結」那封信）。
固定套用 templates/temp_dx_promnotion_v1.html，只需要填每次會變的欄位；只建草稿，不寄出（同 write_mail.py）。

對應 10-mail-read 的 kd01_info_dx_by_workshop 類別：主旨固定為
「📢【數位開箱日 Office Hour】活動說明及報名連結 (yyyy/mm/dd)」。

用法（在 skill 資料夾執行）：
    python scripts/draft_dx_promotion_v1.py --date 2026-12-25 \
        --topic-intro "這一集我們要探討……" \
        --video-title "Vibe Coding 是寫程式還是開盲盒？" \
        --speaker "高見龍" --speaker-bio "五倍學院共同創辦人、資深軟體工程師" \
        --video-desc "對 AI 下了指令，結果卻和想像中差很多？……" \
        --tags "#VibeCoding #規格驅動開發 #SDD #AI協作 #提示詞" \
        --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import write_mail  # noqa: E402  （同目錄的 scripts/write_mail.py，重用建草稿／記錄／帳號邏輯，
                    # 以及與 v2 共用的 dx_promotion 參數／流程邏輯）

TEMPLATE_FILE = Path(__file__).resolve().parents[1] / "templates" / "temp_dx_promnotion_v1.html"


def build_body(a: argparse.Namespace) -> str:
    content = TEMPLATE_FILE.read_text(encoding="utf-8")
    repl = {
        "{{本次活動說明}}": a.topic_intro,
        "{{日期}}": a.date,
        "{{時間}}": a.time,
        "{{地點}}": a.location,
        "{{地點備註}}": a.location_note,
        "{{報名連結}}": a.signup_url,
        "{{影片標題}}": a.video_title,
        "{{講者}}": a.speaker,
        "{{講者簡介}}": a.speaker_bio,
        "{{影片簡介}}": a.video_desc,
        "{{標籤}}": a.tags,
    }
    for k, v in repl.items():
        content = content.replace(k, v)
    remaining = [k for k in repl if k in content]
    if remaining:
        sys.exit(f"範本還有未代換的佔位符：{'、'.join(remaining)}（檢查 templates/temp_dx_promnotion_v1.html 是否改過欄位名稱）")
    return content


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="draft_dx_promotion_v1",
                                  description="建立數位開箱日 Office Hour 通知草稿（v1 HTML 表格排版，唯建草稿）")
    write_mail.add_dx_promotion_args(ap)
    ap.add_argument("--topic-intro", required=True, help="本次活動說明（取代原信「這一集我們要探討……」那段）")
    ap.add_argument("--speaker", required=True, help="講者姓名")
    ap.add_argument("--speaker-bio", required=True, help="講者簡介（職稱／經歷）")
    write_mail.add_dx_promotion_send_args(ap)
    ap.add_argument("--tags", required=True, help="文末 hashtag 列，例如 #VibeCoding #規格驅動開發")
    a = ap.parse_args(argv)

    date_obj = write_mail.parse_dx_promotion_date(ap, a.date)
    a.subject = a.subject or write_mail.dx_promotion_subject(date_obj)

    body = build_body(a)
    return write_mail.run_dx_promotion_draft(a, body, is_html=True)


if __name__ == "__main__":
    sys.exit(main())
