"""把 output/raw_screenshots/<資料夾> 底下的截圖合併成一份 A4 PDF，存到 output/pdf_output/。

用法：
    python scripts/slides_to_pdf.py SL0001_20261223_094200
    python scripts/slides_to_pdf.py                       # 不給資料夾名稱，轉最新一次擷取的
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

SKILL_DIR = Path(__file__).resolve().parent.parent
OUTPUT_ROOT_DIR = SKILL_DIR / "output"
RAW_SCREENSHOTS_DIR = OUTPUT_ROOT_DIR / "raw_screenshots"
PDF_OUTPUT_DIR = OUTPUT_ROOT_DIR / "pdf_output"

# A4 直向頁面設定（150 DPI）
DPI = 150
A4_WIDTH_PX = int(8.27 * DPI)   # 210mm
A4_HEIGHT_PX = int(11.69 * DPI)  # 297mm
MARGIN_PX = int(0.3 * DPI)  # 外邊界與兩張截圖之間的間距
IMAGES_PER_PAGE = 2


def get_latest_raw_dir() -> Path | None:
    """取得 raw_screenshots 下最新的擷取資料夾"""
    subdirs = [d for d in RAW_SCREENSHOTS_DIR.glob("*") if d.is_dir()]
    if not subdirs:
        return None
    return max(subdirs, key=lambda d: d.stat().st_mtime)


def compose_a4_page(slide_images: list[Image.Image]) -> Image.Image:
    """將 1~2 張截圖垂直排列置中貼到一張 A4 畫布上"""
    page = Image.new("RGB", (A4_WIDTH_PX, A4_HEIGHT_PX), "white")

    slot_width = A4_WIDTH_PX - 2 * MARGIN_PX
    slot_height = (A4_HEIGHT_PX - (len(slide_images) + 1) * MARGIN_PX) // len(slide_images)

    for index, img in enumerate(slide_images):
        fitted = img.copy()
        fitted.thumbnail((slot_width, slot_height), Image.LANCZOS)

        slot_top = MARGIN_PX + index * (slot_height + MARGIN_PX)
        x = MARGIN_PX + (slot_width - fitted.width) // 2
        y = slot_top + (slot_height - fitted.height) // 2

        page.paste(fitted, (x, y))

    return page


def images_to_pdf(source_dir: Path, output_pdf: Path) -> int:
    """回傳成功合併的截圖張數；0 代表找不到截圖。"""
    image_paths = sorted(source_dir.glob("*.png"))
    if not image_paths:
        print(f"在 '{source_dir}' 中找不到任何 PNG 截圖。")
        return 0

    images = [Image.open(p).convert("RGB") for p in image_paths]

    pages = []
    for i in range(0, len(images), IMAGES_PER_PAGE):
        group = images[i:i + IMAGES_PER_PAGE]
        pages.append(compose_a4_page(group))

    first_page, rest_pages = pages[0], pages[1:]
    first_page.save(
        output_pdf,
        save_all=True,
        append_images=rest_pages,
        resolution=DPI,
    )
    print(f"已將 {len(image_paths)} 張截圖（每頁 {IMAGES_PER_PAGE} 張）合併為 {len(pages)} 頁 A4 PDF: {output_pdf}")
    return len(image_paths)


def convert_screenshots_to_pdf(source_dir: Path | str | None = None) -> tuple[Path, int] | tuple[None, None]:
    """
    將指定擷取資料夾（或預設最新一次）內的截圖合併成 A4 PDF。
    成功回傳 (輸出 PDF 路徑, 截圖張數)，失敗回傳 (None, None)。
    """
    if source_dir is None:
        resolved = get_latest_raw_dir()
        if resolved is None:
            print(f"找不到任何截圖資料夾，請確認 '{RAW_SCREENSHOTS_DIR}' 底下已有截圖。")
            return None, None
    else:
        resolved = Path(source_dir)
        if not resolved.is_absolute():
            resolved = RAW_SCREENSHOTS_DIR / source_dir

    if not resolved.is_dir():
        print(f"找不到資料夾: {resolved}")
        return None, None

    PDF_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_pdf = PDF_OUTPUT_DIR / f"{resolved.name}.pdf"

    image_count = images_to_pdf(resolved, output_pdf)
    if image_count == 0:
        return None, None

    return output_pdf, image_count


def main() -> None:
    source_dir = sys.argv[1] if len(sys.argv) > 1 else None
    convert_screenshots_to_pdf(source_dir)


if __name__ == "__main__":
    main()
