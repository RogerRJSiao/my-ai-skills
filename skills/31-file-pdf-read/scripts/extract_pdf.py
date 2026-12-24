"""將 input/ 下的多頁 PDF 逐頁轉成 Markdown，存到 output/。

用法：
    python scripts/extract_pdf.py                         # 轉 input/ 下所有 PDF
    python scripts/extract_pdf.py --file 規章手冊.pdf        # 只轉指定檔案（相對 input/ 或絕對路徑皆可）
    python scripts/extract_pdf.py --file "D:\\docs\\手冊.pdf" --min-text-chars 30
    python scripts/extract_pdf.py --file 簡報.pdf --no-ocr   # 關閉本機 OCR 圖表判讀，只做純文字擷取
    python scripts/extract_pdf.py --file 簡報.pdf --rec-model cht  # 繁體字較多、英文/程式碼較少時可試試看
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import re
import sys
import urllib.request
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_INPUT_DIR = SKILL_DIR / "input"
DEFAULT_OUTPUT_DIR = SKILL_DIR / "output"

PDF_EXT = ".pdf"
SERIAL_PREFIX = "PF"  # pdf-file-read
DEFAULT_MIN_TEXT_CHARS = 20
DEFAULT_CHART_VECTOR_THRESHOLD = 15  # 頁面內矩形/線條/曲線數量達到這個數字，視為可能含向量繪製的圖表
DEFAULT_OCR_MODEL_LABEL = "rapidocr-onnxruntime（預設 ch_PP-OCRv4_rec）"
CHT_OCR_MODEL_LABEL = "rapidocr-onnxruntime（繁體 chinese_cht_PP-OCRv3_rec）"
OCR_SECTION_HEADING = "## 圖表／圖片文字（本機 OCR 自動判讀，細節請人工覆核）"
OCR_MAX_CHARS = 2000

# 繁體辨識模型非 rapidocr-onnxruntime 內建，不放進 repo，第一次使用 --rec-model cht 時自動下載到本機快取。
CHT_MODEL_CACHE_DIR = Path.home() / ".cache" / "my-ai-skills-pdf-read" / "chinese_cht_PP-OCRv3_rec"
CHT_MODEL_SOURCE = "https://huggingface.co/deepghs/paddleocr/resolve/main/rec/chinese_cht_PP-OCRv3_rec"
CHT_MODEL_FILES = {
    "model.onnx": f"{CHT_MODEL_SOURCE}/model.onnx",
    "dict.txt": f"{CHT_MODEL_SOURCE}/dict.txt",
}


def find_pdf_files(input_dir: Path) -> list[Path]:
    return sorted(
        p for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() == PDF_EXT and p.name != ".gitkeep"
    )


def resolve_targets(input_dir: Path, file_arg: str | None) -> list[Path]:
    if not file_arg:
        files = find_pdf_files(input_dir)
        if not files:
            raise SystemExit(f"input/ 底下沒有找到 PDF 檔")
        return files

    candidate = Path(file_arg)
    if not candidate.is_absolute():
        candidate = input_dir / file_arg
    if not candidate.is_file():
        raise SystemExit(f"找不到檔案：{candidate}")
    return [candidate]


def format_serial_code(serial: int) -> str:
    return f"{SERIAL_PREFIX}{serial:04d}"


def compute_sha256(path: Path, chunk_size: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def escape_md_cell(text: str) -> str:
    return text.replace("|", "\\|")


EXTRACTS_LOG_NAME = "pdf_extracts.md"
EXTRACTS_LOG_HEADER = (
    "| 流水序號 | 輸出資料夾 | 原始路徑 | 原始檔案大小(MB) | 檔案更新時戳 | 總頁數 | 轉換開始時戳 "
    "| 轉換時間(秒) | 檔案SHA256 | PDF版本 | 是否加密 | 可能為掃描檔頁數 | 含圖表頁數 | 判讀模型 | 重複轉換 |\n"
    "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n"
)


def find_duplicate_serial(existing_text: str, hash8: str) -> str | None:
    """在既有紀錄裡找同一個 檔案SHA256（同一份 PDF 內容，取前 8 碼比對）第一次出現時的流水號代碼。"""
    for line in existing_text.splitlines():
        if not line.startswith("|"):
            continue
        if hash8 in line:
            m = re.search(rf"\b({re.escape(SERIAL_PREFIX)}\d{{4}})_", line)
            if m:
                return m.group(1)
    return None


def next_serial_number(output_dir: Path) -> int:
    """依 pdf_extracts.md 現有資料列數決定下一個流水號；檔案不存在就從 1 開始。"""
    log_path = output_dir / EXTRACTS_LOG_NAME
    if not log_path.exists():
        return 1
    existing_lines = log_path.read_text(encoding="utf-8").splitlines()
    row_count = sum(
        1 for line in existing_lines
        if line.startswith("|") and not line.startswith("| 流水序號") and not line.startswith("|---")
    )
    return row_count + 1


def append_extract_log(
    output_dir: Path,
    serial_code: str,
    source_path: Path,
    pdf_out_dir: Path,
    file_size_mb: float,
    source_mtime: dt.datetime,
    total_pages: int,
    start: dt.datetime,
    elapsed: float,
    sha256_hash: str,
    pdf_version: str | None,
    is_encrypted: bool,
    scanned_pages: list[int],
    graphics_pages: list[int],
    ocr_model_name: str | None,
) -> None:
    """每次轉換都在 output/pdf_extracts.md 加一筆紀錄；同一份 PDF 重複轉換也各自記一筆，不去重，但會標記出第幾次重複。"""
    log_path = output_dir / EXTRACTS_LOG_NAME
    existing_text = log_path.read_text(encoding="utf-8") if log_path.exists() else ""

    if not log_path.exists():
        log_path.write_text(f"# PDF 轉換紀錄\n\n{EXTRACTS_LOG_HEADER}", encoding="utf-8")

    hash8 = sha256_hash[:8]
    duplicate_of = find_duplicate_serial(existing_text, hash8)
    duplicate_note = f"是（同 {duplicate_of}）" if duplicate_of else "否"

    row = (
        f"| {serial_code} "
        f"| `{escape_md_cell(pdf_out_dir.name)}/` "
        f"| `{escape_md_cell(str(source_path))}` "
        f"| {file_size_mb:.1f} "
        f"| {source_mtime.strftime('%Y-%m-%d %H:%M:%S')} "
        f"| {total_pages} "
        f"| {start.strftime('%Y-%m-%d %H:%M:%S')} "
        f"| {elapsed:.1f} "
        f"| {hash8} "
        f"| {pdf_version or '—'} "
        f"| {'是' if is_encrypted else '否'} "
        f"| {len(scanned_pages) if scanned_pages else '—'} "
        f"| {len(graphics_pages) if graphics_pages else '—'} "
        f"| {ocr_model_name or '—'} "
        f"| {duplicate_note} |\n"
    )
    with log_path.open("a", encoding="utf-8") as f:
        f.write(row)


def page_has_graphics(page, vector_threshold: int) -> bool:
    """判斷這頁是否可能含圖表／圖片：有內嵌點陣圖，或向量繪製的矩形/線條/曲線數量夠多（典型長條圖/折線圖畫法）。"""
    if page.images:
        return True
    vector_count = len(page.rects) + len(page.lines) + len(page.curves)
    return vector_count >= vector_threshold


def ensure_cht_model_files() -> tuple[Path, Path]:
    """確保繁體 chinese_cht_PP-OCRv3_rec 模型檔已下載到本機快取，回傳 (model.onnx 路徑, dict.txt 路徑)。"""
    CHT_MODEL_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    paths = {}
    for filename, url in CHT_MODEL_FILES.items():
        dest = CHT_MODEL_CACHE_DIR / filename
        if not dest.exists():
            print(f"第一次使用繁體 OCR 模型，下載 {filename} 到 {dest}（需要網路）…")
            tmp_dest = dest.with_suffix(dest.suffix + ".download")
            urllib.request.urlretrieve(url, tmp_dest)
            tmp_dest.replace(dest)
        paths[filename] = dest
    return paths["model.onnx"], paths["dict.txt"]


class OCRReader:
    """包住本機 RapidOCR（PP-OCR 系列模型，透過 onnxruntime 推論，純文字辨識，不是圖片描述）。
    模型只在第一次真的用到時才載入與下載。"""

    def __init__(self, rec_model: str = "v4"):
        if rec_model not in ("v4", "cht"):
            raise ValueError(f"不支援的 rec_model：{rec_model}（可用：v4, cht）")
        self.rec_model = rec_model
        self.model_name = CHT_OCR_MODEL_LABEL if rec_model == "cht" else DEFAULT_OCR_MODEL_LABEL
        self._engine = None

    def _load(self):
        from rapidocr_onnxruntime import RapidOCR

        print(f"載入 OCR：{self.model_name}（CPU 推論）… 第一次使用會下載模型檔，需要網路")
        if self.rec_model == "cht":
            rec_model_path, rec_keys_path = ensure_cht_model_files()
            return RapidOCR(rec_model_path=str(rec_model_path), rec_keys_path=str(rec_keys_path))
        return RapidOCR()

    def read(self, pil_image) -> str:
        import numpy as np

        if self._engine is None:
            self._engine = self._load()
        result, _ = self._engine(np.array(pil_image))
        if not result:
            return "（OCR 沒有辨識到文字）"
        lines = [item[1] for item in result]
        text = "\n".join(lines)
        if len(text) > OCR_MAX_CHARS:
            text = text[:OCR_MAX_CHARS].rstrip() + "…（內容過長，已截斷）"
        return text


def extract_pdf(
    pdf_path: Path,
    output_dir: Path,
    min_text_chars: int,
    chart_vector_threshold: int,
    ocr: OCRReader | None,
) -> Path:
    import pypdf
    import pdfplumber

    start = dt.datetime.now()
    serial = next_serial_number(output_dir)
    serial_code = format_serial_code(serial)
    sha256_hash = compute_sha256(pdf_path)
    hash8 = sha256_hash[:8]
    stem = f"{serial_code}_{hash8}"
    pdf_out_dir = output_dir / stem
    pdf_out_dir.mkdir(parents=True, exist_ok=True)

    is_encrypted = False
    pdf_version = None
    try:
        reader = pypdf.PdfReader(str(pdf_path))
        is_encrypted = reader.is_encrypted
        header = getattr(reader, "pdf_header", None)  # 例如 "%PDF-1.4"
        if header:
            pdf_version = header.replace("%PDF-", "")
        if is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                pass
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"無法讀取 PDF（可能已加密或檔案損毀）：{pdf_path}（{exc}）")

    full_parts = []
    scanned_pages: list[int] = []
    graphics_pages: list[int] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        total_pages = len(pdf.pages)
        for i, page in enumerate(pdf.pages, start=1):
            text = (page.extract_text() or "").strip()
            if len(text) < min_text_chars:
                scanned_pages.append(i)
            body = text if text else "（本頁無可擷取文字，可能是掃描影像，需要 OCR）"

            has_graphics = page_has_graphics(page, chart_vector_threshold)
            ocr_section = ""
            page_image_name = None
            if has_graphics:
                graphics_pages.append(i)
                page_image = page.to_image(resolution=150)
                page_image_name = f"{stem}_p{i:04d}_page.png"
                page_image.save(str(pdf_out_dir / page_image_name))

                if ocr is not None:
                    try:
                        description = ocr.read(page_image.original)
                    except Exception as exc:  # noqa: BLE001
                        description = f"（OCR 判讀失敗：{exc}）"
                else:
                    description = (
                        "（偵測到可能的圖表／圖片，但這次沒有啟用本機 OCR；"
                        f"可開啟同資料夾的 `{page_image_name}` 人工確認，或讓 Claude 直接讀這張圖）"
                    )
                ocr_section = f"\n\n{OCR_SECTION_HEADING}\n\n{description}\n"
                ocr_section += f"\n（對應頁面圖檔：`{page_image_name}`）\n"

            page_header = (
                f"---\n"
                f"檔名：{pdf_path.name}\n"
                f"來源路徑：{pdf_path}\n"
                f"流水號：{serial_code}\n"
                f"頁碼：{i} / {total_pages}\n"
                f"檔案SHA256：{sha256_hash}\n"
                f"---\n\n"
            )
            page_name = f"{stem}_p{i:04d}.md"
            (pdf_out_dir / page_name).write_text(page_header + body + "\n" + ocr_section, encoding="utf-8")

            full_parts.append(f"## 第 {i} 頁\n\n{body}\n" + ocr_section)

    elapsed = (dt.datetime.now() - start).total_seconds()
    file_stat = pdf_path.stat()
    file_size_mb = file_stat.st_size / (1024 * 1024)
    source_mtime = dt.datetime.fromtimestamp(file_stat.st_mtime)

    full_header = (
        f"# PDF 內容：{pdf_path.name}\n\n"
        f"- 流水號：{serial_code}\n"
        f"- 來源檔案：`{pdf_path}`\n"
        f"- 來源檔案 檔案SHA256：{sha256_hash}\n"
        f"- 原始檔案大小(MB)：{file_size_mb:.1f}\n"
        f"- 檔案更新時戳：{source_mtime.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"- 總頁數：{total_pages}\n"
        + (f"- PDF 版本：{pdf_version}\n" if pdf_version else "")
        + f"- 是否加密：{'是' if is_encrypted else '否'}\n"
        + (f"- 可能為掃描檔的頁碼（無文字層，建議 OCR）：{', '.join(str(p) for p in scanned_pages)}\n" if scanned_pages else "")
        + (f"- 含圖表／圖片的頁碼：{', '.join(str(p) for p in graphics_pages)}\n" if graphics_pages else "")
        + (f"- 圖表判讀模型：{ocr.model_name}\n" if graphics_pages and ocr is not None else "")
        + f"- 轉換耗時：{elapsed:.1f} 秒\n"
        f"- 執行時間：{start.strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        f"---\n\n"
    )
    full_path = pdf_out_dir / f"{stem}_full.md"
    full_path.write_text(full_header + "\n".join(full_parts), encoding="utf-8")

    if not graphics_pages:
        ocr_model_name = "—"
    elif ocr is not None:
        ocr_model_name = ocr.model_name
    else:
        ocr_model_name = "未判讀"

    append_extract_log(
        output_dir, serial_code, pdf_path, pdf_out_dir,
        file_size_mb, source_mtime, total_pages, start, elapsed,
        sha256_hash, pdf_version, is_encrypted, scanned_pages, graphics_pages,
        ocr_model_name,
    )

    return full_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", help="只轉這個檔案（相對 input/ 或絕對路徑）；不給就轉 input/ 下所有 PDF")
    parser.add_argument(
        "--min-text-chars", type=int, default=DEFAULT_MIN_TEXT_CHARS,
        help=f"單頁擷取文字少於這個字數就標記為可能是掃描檔，預設 {DEFAULT_MIN_TEXT_CHARS}",
    )
    parser.add_argument(
        "--chart-vector-threshold", type=int, default=DEFAULT_CHART_VECTOR_THRESHOLD,
        help=f"頁面內矩形/線條/曲線數量達到這個數字就視為可能含圖表，預設 {DEFAULT_CHART_VECTOR_THRESHOLD}",
    )
    parser.add_argument("--no-ocr", action="store_true", help="關閉本機 OCR 圖表判讀，只存頁面圖檔、不產生判讀文字")
    parser.add_argument(
        "--rec-model", choices=["v4", "cht"], default="v4",
        help=(
            "OCR 文字辨識模型，預設 v4（ch_PP-OCRv4_rec，rapidocr-onnxruntime 內建）。"
            "cht 為繁體 chinese_cht_PP-OCRv3_rec，繁體字較多、英文/程式碼較少的素材可嘗試；"
            "第一次使用會自動下載模型檔到本機快取，需要網路（詳見 README）"
        ),
    )
    parser.add_argument("--input-dir", default=str(DEFAULT_INPUT_DIR), help="輸入資料夾，預設本 skill 的 input/")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="輸出資料夾，預設本 skill 的 output/")
    args = parser.parse_args()

    try:
        import pypdf  # noqa: F401
        import pdfplumber  # noqa: F401
    except ImportError:
        raise SystemExit(
            "找不到 pypdf／pdfplumber，請先在本 skill 資料夾執行 `poetry install`（見 README「環境建置」）"
        )

    ocr = None
    if not args.no_ocr:
        try:
            import rapidocr_onnxruntime  # noqa: F401
        except ImportError:
            print(
                "提醒：找不到 rapidocr-onnxruntime，略過圖表 OCR 判讀"
                "（執行 `poetry install --with ocr` 安裝後即可使用本機 OCR，或加 --no-ocr 關閉這個提醒）",
                file=sys.stderr,
            )
        else:
            ocr = OCRReader(rec_model=args.rec_model)

    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    targets = resolve_targets(input_dir, args.file)

    failed = []
    for pdf_path in targets:
        print(f"轉換中：{pdf_path.name}")
        try:
            full_path = extract_pdf(pdf_path, output_dir, args.min_text_chars, args.chart_vector_threshold, ocr)
            print(f"  → {full_path}")
        except SystemExit as exc:
            print(f"  失敗：{exc}", file=sys.stderr)
            failed.append(pdf_path.name)
        except Exception as exc:  # noqa: BLE001
            print(f"  失敗：{exc}", file=sys.stderr)
            failed.append(pdf_path.name)

    if failed:
        print(f"\n{len(failed)} 個檔案失敗：{', '.join(failed)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
