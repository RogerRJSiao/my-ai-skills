"""開啟 Canva 簡報網址，逐頁按右鍵截圖，存到 output/raw_screenshots/。

用法：
    python scripts/capture_slides.py --url "https://www.canva.com/design/.../view"
    python scripts/capture_slides.py --url "..." --total-pages 20
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
from datetime import datetime
from pathlib import Path

# 避免 stdout 被整批緩衝，確保截圖進度能即時顯示，而不是看起來「沒反應」
sys.stdout.reconfigure(line_buffering=True)

# 公司網路的防火牆/代理伺服器會攔截 HTTPS 並重簽自簽憑證，
# 導致 webdriver_manager 下載 ChromeDriver 版本資訊時 SSL 驗證失敗。
# 這裡只關閉該次版本查詢的 SSL 驗證，不影響瀏覽器本身的連線安全。
os.environ.setdefault("WDM_SSL_VERIFY", "0")

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager

SKILL_DIR = Path(__file__).resolve().parent.parent
OUTPUT_ROOT_DIR = SKILL_DIR / "output"
RAW_SCREENSHOTS_DIR = OUTPUT_ROOT_DIR / "raw_screenshots"

SERIAL_PREFIX = "SL"  # slide
DEFAULT_MAX_PAGES = 300  # 自動偵測模式下的安全上限，避免網頁異常時無限截圖


def format_serial_code(serial: int) -> str:
    return f"{SERIAL_PREFIX}{serial:04d}"


def next_serial_number(output_dir: Path) -> int:
    """依 screenshots.md 現有資料列數決定下一個流水號；檔案不存在就從 1 開始。"""
    log_path = output_dir / "screenshots.md"
    if not log_path.exists():
        return 1
    existing_lines = log_path.read_text(encoding="utf-8").splitlines()
    row_count = sum(
        1 for line in existing_lines
        if line.startswith("|") and not line.startswith("| 流水序號") and not line.startswith("|---")
    )
    return row_count + 1


def _file_hash(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def capture_slides(
    canva_url: str,
    total_pages: int | None = None,
    max_pages: int = DEFAULT_MAX_PAGES,
    output_root: Path = RAW_SCREENSHOTS_DIR,
) -> tuple[Path, int, float]:
    """
    開啟 Canva 簡報並逐頁截圖，回傳 (本次截圖所在資料夾路徑, 實際擷取頁數, 耗時秒數)。

    total_pages=None（預設）：不須事先知道頁數，會持續往右翻頁，
    直到連續兩次翻頁後畫面截圖都跟前一張完全相同（代表已到最後一頁、按右鍵已無反應）才停止，
    並自動刪除最後重複的那張截圖。
    total_pages=數字：沿用舊行為，固定翻指定頁數。
    """
    start = time.monotonic()
    serial = next_serial_number(output_root.parent)
    serial_code = format_serial_code(serial)

    # 每次執行用流水號＋時戳建立獨立資料夾，存放該次所有原始截圖
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = output_root / f"{serial_code}_{timestamp}"
    output_dir.mkdir(parents=True, exist_ok=True)

    options = webdriver.ChromeOptions()
    options.add_argument("--start-maximized")
    # 如果不需要顯示瀏覽器畫面，可以啟用無頭模式（但有些網站無頭模式會被擋，建議先開啟視窗執行）
    # options.add_argument("--headless")

    print("正在準備 ChromeDriver（首次執行或版本不同時需要下載，請稍候）...")
    driver_path = ChromeDriverManager().install()
    print(f"ChromeDriver 準備完成: {driver_path}")

    driver = webdriver.Chrome(service=Service(driver_path), options=options)
    print("Chrome 瀏覽器已啟動")

    try:
        print("正在開啟 Canva 簡報...")
        driver.get(canva_url)
        time.sleep(5)  # 等待頁面與元件完全載入

        # 點擊頁面以確保焦點在簡報區域（方便送出右方向鍵）
        body = driver.find_element(By.TAG_NAME, "body")
        body.click()
        time.sleep(1)

        if total_pages is not None:
            print("開始擷取投影片畫面...")
            for page in range(1, total_pages + 1):
                filename = output_dir / f"slide_{page:02d}.png"
                driver.save_screenshot(str(filename))
                print(f"[{page}/{total_pages}] 已儲存: {filename}")

                body.send_keys(Keys.RIGHT)
                time.sleep(2)  # 等待動畫與圖片載入完成

            actual_pages = total_pages
            print(f"\n全部 {actual_pages} 頁簡報截圖完成！檔案儲存於 '{output_dir}' 資料夾中。")
        else:
            print("未指定頁數，開始自動偵測總頁數並擷取投影片畫面...")
            prev_hash = None
            page = 0

            while page < max_pages:
                page += 1
                filename = output_dir / f"slide_{page:02d}.png"
                driver.save_screenshot(str(filename))
                current_hash = _file_hash(filename)

                if current_hash == prev_hash:
                    # 畫面與前一頁完全相同 → 右方向鍵已無法再前進，代表已超過最後一頁
                    filename.unlink()
                    page -= 1
                    print(f"偵測到已達最後一頁，總頁數為 {page} 頁。")
                    break

                print(f"[{page}] 已儲存: {filename}")
                prev_hash = current_hash

                body.send_keys(Keys.RIGHT)
                time.sleep(2)  # 等待動畫與圖片載入完成
            else:
                print(f"\n已達安全上限 {max_pages} 頁仍未偵測到結尾，請確認簡報網址或自行指定 --total-pages。")

            actual_pages = page
            print(f"\n共擷取 {actual_pages} 頁簡報！檔案儲存於 '{output_dir}' 資料夾中。")
    finally:
        driver.quit()

    elapsed = time.monotonic() - start
    return output_dir, actual_pages, elapsed


def main() -> None:
    parser = argparse.ArgumentParser(description="自動截取 Canva 簡報每一頁畫面")
    parser.add_argument("--url", required=True, help="Canva 簡報網址（必填，沒有預設值）")
    parser.add_argument(
        "--total-pages", type=int, default=None,
        help="固定截取的頁數，不指定則自動偵測總頁數",
    )
    parser.add_argument(
        "--max-pages", type=int, default=DEFAULT_MAX_PAGES,
        help=f"自動偵測模式下的安全上限（預設 {DEFAULT_MAX_PAGES}）",
    )
    args = parser.parse_args()

    output_dir, actual_pages, elapsed = capture_slides(
        canva_url=args.url,
        total_pages=args.total_pages,
        max_pages=args.max_pages,
    )
    print(f"\n完成，共 {actual_pages} 頁，耗時 {elapsed:.1f} 秒：{output_dir}")


if __name__ == "__main__":
    main()
