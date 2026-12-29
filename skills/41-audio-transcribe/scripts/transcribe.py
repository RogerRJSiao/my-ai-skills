"""將 input/ 下的音訊轉成逐字稿，存到 output/。

用法：
    python scripts/transcribe.py                       # 轉 input/ 下所有音訊檔
    python scripts/transcribe.py --file 錄音.m4a         # 只轉指定檔案（相對 input/ 或絕對路徑皆可）
    python scripts/transcribe.py --model small --language en          # .md 內文預設含時間戳
    python scripts/transcribe.py --model small --language en --no-timestamps
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import re
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_INPUT_DIR = SKILL_DIR / "input"
DEFAULT_OUTPUT_DIR = SKILL_DIR / "output"

MEDIA_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".wma"}

MODEL_SIZES = ["tiny", "base", "small", "medium", "large-v2", "large-v3"]


def find_media_files(input_dir: Path) -> list[Path]:
    return sorted(
        p for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in MEDIA_EXTS and p.name != ".gitkeep"
    )


def resolve_targets(input_dir: Path, file_arg: str | None) -> list[Path]:
    if not file_arg:
        files = find_media_files(input_dir)
        if not files:
            raise SystemExit(f"input/ 底下沒有找到音訊檔（支援：{', '.join(sorted(MEDIA_EXTS))}）")
        return files

    candidate = Path(file_arg)
    if not candidate.is_absolute():
        candidate = input_dir / file_arg
    if not candidate.is_file():
        raise SystemExit(f"找不到檔案：{candidate}")
    return [candidate]


def format_srt_timestamp(seconds: float) -> str:
    td = dt.timedelta(seconds=max(seconds, 0))
    total_ms = int(td.total_seconds() * 1000)
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def format_mmss(seconds: float) -> str:
    total = int(max(seconds, 0))
    minutes, secs = divmod(total, 60)
    return f"{minutes:02d}:{secs:02d}"


def escape_md_cell(text: str) -> str:
    return text.replace("|", "\\|")


SERIAL_PREFIX = "AT"  # audio-transcribe


def format_serial_code(serial: int) -> str:
    return f"{SERIAL_PREFIX}{serial:04d}"


def compute_sha256(path: Path, chunk_size: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


TRANSCRIPTS_LOG_NAME = "transcripts.md"
TRANSCRIPTS_LOG_HEADER = (
    "| 流水序號 | 輸出檔名 | 原始路徑 | 原始檔大小(MB) | 檔案更新時戳 | 音訊長度(秒) | 轉錄開始時戳 "
    "| 轉錄時間(秒) | SHA256 | 使用模型 | 語言信心度 | 重複轉錄 |\n"
    "|---|---|---|---|---|---|---|---|---|---|---|---|\n"
)


def find_duplicate_serial(existing_text: str, hash8: str) -> str | None:
    """在既有紀錄裡找同一個 SHA256（取前 8 碼比對）第一次出現時的流水號代碼。"""
    for line in existing_text.splitlines():
        if not line.startswith("|"):
            continue
        if hash8 in line:
            m = re.search(rf"\b({re.escape(SERIAL_PREFIX)}\d{{4}})_", line)
            if m:
                return m.group(1)
    return None


def next_serial_number(output_dir: Path) -> int:
    """依 transcripts.md 現有資料列數決定下一個流水號；檔案不存在就從 1 開始。"""
    log_path = output_dir / TRANSCRIPTS_LOG_NAME
    if not log_path.exists():
        return 1
    existing_lines = log_path.read_text(encoding="utf-8").splitlines()
    row_count = sum(
        1 for line in existing_lines
        if line.startswith("|") and not line.startswith("| 流水序號") and not line.startswith("|---")
    )
    return row_count + 1


def append_transcript_log(
    output_dir: Path,
    serial_code: str,
    source_path: Path,
    produced_path: Path,
    model_name: str,
    file_size_mb: float,
    duration_sec: float,
    elapsed: float,
    start: dt.datetime,
    sha256_hash: str,
    language_confidence: float,
    source_mtime: dt.datetime,
) -> None:
    """每次轉錄都在 output/transcripts.md 加一筆紀錄；同一支音訊重複轉錄也各自記一筆，不去重，但會標記出是第幾次重複。"""
    log_path = output_dir / TRANSCRIPTS_LOG_NAME
    existing_text = log_path.read_text(encoding="utf-8") if log_path.exists() else ""

    if not log_path.exists():
        log_path.write_text(f"# 轉錄紀錄\n\n{TRANSCRIPTS_LOG_HEADER}", encoding="utf-8")

    hash8 = sha256_hash[:8]
    duplicate_of = find_duplicate_serial(existing_text, hash8)
    duplicate_note = f"是（同 {duplicate_of}）" if duplicate_of else "否"

    row = (
        f"| {serial_code} "
        f"| `{escape_md_cell(produced_path.name)}` "
        f"| `{escape_md_cell(str(source_path))}` "
        f"| {file_size_mb:.1f} "
        f"| {source_mtime.strftime('%Y-%m-%d %H:%M:%S')} "
        f"| {duration_sec:.1f} "
        f"| {start.strftime('%Y-%m-%d %H:%M:%S')} "
        f"| {elapsed:.1f} "
        f"| {hash8} "
        f"| {model_name} "
        f"| {language_confidence:.2f} "
        f"| {duplicate_note} |\n"
    )
    with log_path.open("a", encoding="utf-8") as f:
        f.write(row)


# 英式拼寫 → 美式拼寫（Whisper 依發音輸出，拼寫會跟著錄音口音走，所以英文結果統一後處理）
# 對照表維護在 dict_british_to_us.csv，使用者可自行增刪，不用改這支程式
BRITISH_TO_US_PATH = SKILL_DIR / "scripts" / "dict_british_to_us.csv"


def load_british_to_us(path: Path) -> dict[str, str]:
    """讀取英式→美式拼寫對照表（CSV，一行「英式,美式」，#開頭為註解）；檔案不存在就回傳空字典。"""
    mapping: dict[str, str] = {}
    if not path.exists():
        return mapping
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(",")
        if len(parts) != 2:
            continue
        british, american = parts[0].strip(), parts[1].strip()
        if british and american:
            mapping[british] = american
    return mapping


BRITISH_TO_US = load_british_to_us(BRITISH_TO_US_PATH)
_BRITISH_PATTERN = (
    re.compile(r"\b(" + "|".join(sorted(BRITISH_TO_US, key=len, reverse=True)) + r")\b", re.IGNORECASE)
    if BRITISH_TO_US else None
)


def to_american_spelling(text: str) -> str:
    """把常見英式拼寫換成美式拼寫，保留原本的大小寫（首字大寫、全大寫）。"""
    if _BRITISH_PATTERN is None:
        return text

    def repl(m: re.Match) -> str:
        word = m.group(0)
        target = BRITISH_TO_US[word.lower()]
        if word.isupper() and len(word) > 1:
            return target.upper()
        if word[0].isupper():
            return target[0].upper() + target[1:]
        return target
    return _BRITISH_PATTERN.sub(repl, text)


def transcribe_file(
    model,
    model_name: str,
    media_path: Path,
    output_dir: Path,
    language: str | None,
    task: str,
    timestamps: bool,
    vad_filter: bool,
    us_spelling: bool,
) -> Path:
    start = dt.datetime.now()
    serial = next_serial_number(output_dir)
    sha256_hash = compute_sha256(media_path)
    hash8 = sha256_hash[:8]

    segments_iter, info = model.transcribe(
        str(media_path),
        language=language,
        task=task,
        beam_size=5,
        vad_filter=vad_filter,
    )
    segments = list(segments_iter)
    elapsed = (dt.datetime.now() - start).total_seconds()

    # 英文內容預設轉成美式拼寫（--keep-spelling 可關閉）
    convert_us = us_spelling and info.language == "en"

    def seg_text(seg) -> str:
        text = seg.text.strip()
        return to_american_spelling(text) if convert_us else text

    stem = f"{format_serial_code(serial)}_{hash8}"
    srt_path = output_dir / f"{stem}.srt"
    md_path = output_dir / f"{stem}.md"

    # .srt：永遠含時間戳，方便回去對照
    srt_lines = []
    for i, seg in enumerate(segments, start=1):
        srt_lines.append(str(i))
        srt_lines.append(f"{format_srt_timestamp(seg.start)} --> {format_srt_timestamp(seg.end)}")
        srt_lines.append(seg_text(seg))
        srt_lines.append("")
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")

    # .md：逐字稿內文 + 執行資訊表頭
    if timestamps:
        body = "\n".join(f"[{format_mmss(seg.start)}] {seg_text(seg)}" for seg in segments)
    else:
        body = "\n".join(seg_text(seg) for seg in segments)

    duration_min = info.duration / 60
    file_stat = media_path.stat()
    file_size_mb = file_stat.st_size / (1024 * 1024)
    source_mtime = dt.datetime.fromtimestamp(file_stat.st_mtime)

    header = (
        f"# 逐字稿：{media_path.name}\n\n"
        f"- 流水號：{format_serial_code(serial)}\n"
        f"- 來源檔案：`{media_path}`\n"
        f"- 來源檔案 SHA256：{sha256_hash}\n"
        f"- 原始檔大小(MB)：{file_size_mb:.1f}\n"
        f"- 檔案更新時戳：{source_mtime.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"- 轉錄模型：faster-whisper ({model_name})\n"
        f"- 偵測語言：{info.language}（信心度 {info.language_probability:.2f}）\n"
        f"- 音訊長度：約 {duration_min:.1f} 分鐘\n"
        f"- 音訊長度(秒)：{info.duration:.1f}\n"
        f"- 轉錄耗時：{elapsed:.1f} 秒\n"
        f"- 執行時間：{start.strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        f"---\n\n"
    )
    md_path.write_text(header + body + "\n", encoding="utf-8")

    append_transcript_log(
        output_dir, format_serial_code(serial), media_path, md_path, f"faster-whisper ({model_name})",
        file_size_mb, info.duration, elapsed, start,
        sha256_hash, info.language_probability, source_mtime,
    )

    return md_path


def main() -> None:
    #-- 解析命令列參數
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", help="只轉這個檔案（相對 input/ 或絕對路徑）；不給就轉 input/ 下所有音訊")
    parser.add_argument("--model", default="medium", choices=MODEL_SIZES, help="faster-whisper 模型大小，預設 medium")
    parser.add_argument("--language", default="zh", help="語言代碼（例如 zh、en）；留空交給模型自動偵測")
    parser.add_argument("--task", default="transcribe", choices=["transcribe", "translate"], help="transcribe=原語言逐字稿；translate=翻成英文")
    parser.add_argument("--device", default="cpu", choices=["cpu", "cuda"], help="推論裝置，預設 cpu")
    parser.add_argument("--compute-type", default=None, help="CTranslate2 精度（int8／float16／float32…）；不給依 device 自動選預設值")
    parser.add_argument("--timestamps", action=argparse.BooleanOptionalAction, default=True, help=".md 逐字稿內文每段標開始時間（預設開啟；--no-timestamps 關閉）；.srt 永遠都有時間戳")
    parser.add_argument("--no-vad", action="store_true", help="關閉語音活動偵測（預設開啟，會自動跳過靜音段落）")
    parser.add_argument("--keep-spelling", action="store_true", help="英文內容保留模型原始拼寫；預設會把常見英式拼寫換成美式（colour→color 等）")
    parser.add_argument("--input-dir", default=str(DEFAULT_INPUT_DIR), help="輸入資料夾，預設本 skill 的 input/")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="輸出資料夾，預設本 skill 的 output/")
    args = parser.parse_args()

    #-- 延遲匯入 faster-whisper，缺套件時給出友善的安裝提示
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise SystemExit(
            "找不到 faster-whisper，請先在本 skill 資料夾執行 `poetry install`（見 README「環境建置」）"
        )

    #-- 準備輸入／輸出資料夾與待轉錄檔案清單
    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    targets = resolve_targets(input_dir, args.file)
    language = args.language or None
    compute_type = args.compute_type or ("float16" if args.device == "cuda" else "int8")

    #-- 載入 faster-whisper 模型
    print(f"載入模型：{args.model}（device={args.device}, compute_type={compute_type}）… 第一次使用會下載模型檔，需要網路")
    model = WhisperModel(args.model, device=args.device, compute_type=compute_type)

    #-- 逐檔轉錄，個別失敗不中斷整批
    failed = []
    for media_path in targets:
        print(f"轉錄中：{media_path.name}")
        try:
            md_path = transcribe_file(
                model, args.model, media_path, output_dir,
                language=language, task=args.task,
                timestamps=args.timestamps, vad_filter=not args.no_vad,
                us_spelling=not args.keep_spelling,
            )
            print(f"  → {md_path}")
        except Exception as exc:  # noqa: BLE001
            print(f"  失敗：{exc}", file=sys.stderr)
            failed.append(media_path.name)

    #-- 彙整失敗清單，有失敗就以非零狀態碼結束
    if failed:
        print(f"\n{len(failed)} 個檔案失敗：{', '.join(failed)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
