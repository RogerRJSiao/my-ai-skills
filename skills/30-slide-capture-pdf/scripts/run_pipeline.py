"""擷取 Canva 簡報每一頁畫面，並合併成一份 A4 PDF；每次執行都會記一筆 output/screenshots.md。

用法：
    python scripts/run_pipeline.py --url "https://www.canva.com/design/.../view"
    python scripts/run_pipeline.py --url "..." --total-pages 20
    python scripts/run_pipeline.py --skip-capture --source-dir SL0001_20261223_094200
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(line_buffering=True)

from capture_slides import capture_slides, SERIAL_PREFIX, RAW_SCREENSHOTS_DIR
from slides_to_pdf import convert_screenshots_to_pdf, get_latest_raw_dir, OUTPUT_ROOT_DIR

SCREENSHOTS_LOG_NAME = "screenshots.md"
SCREENSHOTS_LOG_HEADER = (
    "| 流水序號 | 輸出PDF | Canva網址 | 擷取頁數 | 擷取開始時戳 | 擷取耗時(秒) | PDF頁數 | 重複擷取 |\n"
    "|---|---|---|---|---|---|---|---|\n"
)


def escape_md_cell(text: str) -> str:
    return text.replace("|", "\\|")


def find_duplicate_serial(existing_text: str, canva_url: str) -> str | None:
    """在既有紀錄裡找同一個 Canva 網址第一次出現時的流水號代碼。"""
    escaped_url = escape_md_cell(canva_url)
    for line in existing_text.splitlines():
        if not line.startswith("|"):
            continue
        if escaped_url in line:
            m = re.search(rf"\b({re.escape(SERIAL_PREFIX)}\d{{4}})_", line)
            if m:
                return m.group(1)
    return None


def append_screenshot_log(
    output_dir: Path,
    serial_code: str,
    output_pdf: Path,
    canva_url: str,
    capture_pages: int | None,
    start: dt.datetime,
    elapsed: float,
    pdf_pages: int,
) -> None:
    """每次執行都在 output/screenshots.md 加一筆紀錄；同一個網址重複擷取也各自記一筆，不去重，但會標記出第一次的流水號。"""
    log_path = output_dir / SCREENSHOTS_LOG_NAME
    existing_text = log_path.read_text(encoding="utf-8") if log_path.exists() else ""

    if not log_path.exists():
        log_path.write_text(f"# 簡報截圖紀錄\n\n{SCREENSHOTS_LOG_HEADER}", encoding="utf-8")

    duplicate_of = find_duplicate_serial(existing_text, canva_url)
    duplicate_note = f"是（同 {duplicate_of}）" if duplicate_of else "否"
    capture_pages_display = str(capture_pages) if capture_pages else "—"
    elapsed_display = f"{elapsed:.1f}" if elapsed else "—"

    row = (
        f"| {serial_code} "
        f"| `{escape_md_cell(output_pdf.name)}` "
        f"| `{escape_md_cell(canva_url)}` "
        f"| {capture_pages_display} "
        f"| {start.strftime('%Y-%m-%d %H:%M:%S')} "
        f"| {elapsed_display} "
        f"| {pdf_pages} "
        f"| {duplicate_note} |\n"
    )
    with log_path.open("a", encoding="utf-8") as f:
        f.write(row)


def prompt_source_dir(default_dir: Path | None) -> str | None:
    """互動詢問要轉成 PDF 的截圖資料夾，Enter 則採用預設值"""
    default_name = default_dir.name if default_dir else None

    available = [
        d.name for d in sorted(
            RAW_SCREENSHOTS_DIR.glob("*"), key=lambda d: d.stat().st_mtime, reverse=True
        )
        if d.is_dir()
    ]
    if available:
        print("\n可用的截圖資料夾（新到舊）：")
        for name in available:
            marker = " <- 預設" if name == default_name else ""
            print(f"  - {name}{marker}")

    prompt = f"要轉成 PDF 的資料夾名稱 [預設: {default_name}]: " if default_name else "要轉成 PDF 的資料夾名稱: "
    answer = input(prompt).strip()

    return answer if answer else default_name


def main() -> None:
    parser = argparse.ArgumentParser(description="擷取 Canva 簡報截圖並合併為 A4 PDF")
    parser.add_argument("--url", help="Canva 簡報網址（除非 --skip-capture，否則必填，沒有預設值）")
    parser.add_argument("--total-pages", type=int, default=None, help="簡報總頁數，不指定則自動偵測")
    parser.add_argument(
        "--skip-capture",
        action="store_true",
        help="跳過截圖步驟，直接轉換既有的截圖資料夾（搭配 --source-dir 或互動選擇）",
    )
    parser.add_argument(
        "--source-dir",
        default=None,
        help="指定要轉成 PDF 的資料夾名稱，例如 SL0001_20261223_094200（指定後不會再互動詢問）",
    )
    parser.add_argument(
        "--yes", "-y",
        action="store_true",
        help="不互動詢問，直接採用預設資料夾（最新一次截圖，或剛擷取完成的那次）",
    )
    args = parser.parse_args()

    if not args.skip_capture and not args.url:
        parser.error("--url 為必填（除非加上 --skip-capture 只轉既有截圖）")

    start = dt.datetime.now()
    serial_code = None
    capture_pages = 0
    capture_elapsed = 0.0

    if args.skip_capture:
        default_dir = get_latest_raw_dir()
    else:
        default_dir, capture_pages, capture_elapsed = capture_slides(
            canva_url=args.url, total_pages=args.total_pages,
        )
        serial_code = default_dir.name.split("_", 1)[0]

    if args.source_dir:
        source_dir = args.source_dir
    elif args.yes:
        source_dir = default_dir.name if default_dir else None
    else:
        source_dir = prompt_source_dir(default_dir)

    if not source_dir:
        print("\n找不到可轉換的截圖資料夾，請確認是否已擷取過。")
        return

    if serial_code is None:
        serial_code = source_dir.split("_", 1)[0]

    output_pdf, pdf_pages = convert_screenshots_to_pdf(source_dir)

    if output_pdf:
        print(f"\n全流程完成！PDF 已輸出於: {output_pdf}")
        if args.url:
            append_screenshot_log(
                OUTPUT_ROOT_DIR, serial_code, output_pdf, args.url,
                capture_pages, start, capture_elapsed, pdf_pages,
            )
    else:
        print("\nPDF 轉換失敗，請確認截圖資料夾是否存在。")


if __name__ == "__main__":
    main()
