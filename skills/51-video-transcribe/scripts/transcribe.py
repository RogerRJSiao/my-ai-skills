"""將 input/ 下的影片／音訊轉成逐字稿，存到 output/。

用法：
    python scripts/transcribe.py                       # 轉 input/ 下所有影片／音訊檔
    python scripts/transcribe.py --file 課程錄影.mp4     # 只轉指定檔案（相對 input/ 或絕對路徑皆可）
    python scripts/transcribe.py --model small --language en --timestamps
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_INPUT_DIR = SKILL_DIR / "input"
DEFAULT_OUTPUT_DIR = SKILL_DIR / "output"

MEDIA_EXTS = {
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".ts",
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".wma",
}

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
            raise SystemExit(f"input/ 底下沒有找到影片或音訊檔（支援：{', '.join(sorted(MEDIA_EXTS))}）")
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


TRANSCRIPTS_LOG_NAME = "transcripts.md"
TRANSCRIPTS_LOG_HEADER = (
    "| 流水號 | 原始路徑 | 產出檔案 | 使用模型 | 原始檔案大小(MB) | 影片長度(秒數) | 總耗時 | 開始時戳 |\n"
    "|---|---|---|---|---|---|---|---|\n"
)


def append_transcript_log(
    output_dir: Path,
    source_path: Path,
    produced_path: Path,
    model_name: str,
    file_size_mb: float,
    duration_sec: float,
    elapsed: float,
    start: dt.datetime,
) -> None:
    """每次轉錄都在 output/transcripts.md 加一筆紀錄；同一支影片重複轉錄也各自記一筆，不去重。"""
    log_path = output_dir / TRANSCRIPTS_LOG_NAME

    if log_path.exists():
        existing_lines = log_path.read_text(encoding="utf-8").splitlines()
        row_count = sum(
            1 for line in existing_lines
            if line.startswith("|") and not line.startswith("| 流水號") and not line.startswith("|---")
        )
        next_index = row_count + 1
    else:
        log_path.write_text(f"# 轉錄紀錄\n\n{TRANSCRIPTS_LOG_HEADER}", encoding="utf-8")
        next_index = 1

    row = (
        f"| {next_index} "
        f"| `{escape_md_cell(str(source_path))}` "
        f"| `{escape_md_cell(produced_path.name)}` "
        f"| {model_name} "
        f"| {file_size_mb:.1f} "
        f"| {duration_sec:.1f} "
        f"| {elapsed:.1f} 秒 "
        f"| {start.strftime('%Y-%m-%d %H:%M:%S')} |\n"
    )
    with log_path.open("a", encoding="utf-8") as f:
        f.write(row)


def transcribe_file(
    model,
    model_name: str,
    media_path: Path,
    output_dir: Path,
    language: str | None,
    task: str,
    timestamps: bool,
    vad_filter: bool,
) -> Path:
    start = dt.datetime.now()
    segments_iter, info = model.transcribe(
        str(media_path),
        language=language,
        task=task,
        beam_size=5,
        vad_filter=vad_filter,
    )
    segments = list(segments_iter)
    elapsed = (dt.datetime.now() - start).total_seconds()

    stem = f"{media_path.stem}_{start:%Y%m%d_%H%M%S}"
    srt_path = output_dir / f"{stem}.srt"
    md_path = output_dir / f"{stem}.md"

    # .srt：永遠含時間戳，方便回去對照影片
    srt_lines = []
    for i, seg in enumerate(segments, start=1):
        srt_lines.append(str(i))
        srt_lines.append(f"{format_srt_timestamp(seg.start)} --> {format_srt_timestamp(seg.end)}")
        srt_lines.append(seg.text.strip())
        srt_lines.append("")
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")

    # .md：逐字稿內文 + 執行資訊表頭
    if timestamps:
        body = "\n".join(f"[{format_mmss(seg.start)}] {seg.text.strip()}" for seg in segments)
    else:
        body = "\n".join(seg.text.strip() for seg in segments)

    duration_min = info.duration / 60
    file_size_mb = media_path.stat().st_size / (1024 * 1024)
    header = (
        f"# 逐字稿：{media_path.name}\n\n"
        f"- 來源檔案：`{media_path}`\n"
        f"- 原始檔案大小(MB)：{file_size_mb:.1f}\n"
        f"- 轉錄模型：faster-whisper ({model_name})\n"
        f"- 偵測語言：{info.language}（信心度 {info.language_probability:.2f}）\n"
        f"- 影片／音訊長度：約 {duration_min:.1f} 分鐘\n"
        f"- 影片長度(秒數)：{info.duration:.1f}\n"
        f"- 轉錄耗時：{elapsed:.1f} 秒\n"
        f"- 執行時間：{start.strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        f"---\n\n"
    )
    md_path.write_text(header + body + "\n", encoding="utf-8")

    append_transcript_log(output_dir, media_path, md_path, model_name, file_size_mb, info.duration, elapsed, start)

    return md_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", help="只轉這個檔案（相對 input/ 或絕對路徑）；不給就轉 input/ 下所有影片／音訊")
    parser.add_argument("--model", default="medium", choices=MODEL_SIZES, help="faster-whisper 模型大小，預設 medium")
    parser.add_argument("--language", default="zh", help="語言代碼（例如 zh、en）；留空交給模型自動偵測")
    parser.add_argument("--task", default="transcribe", choices=["transcribe", "translate"], help="transcribe=原語言逐字稿；translate=翻成英文")
    parser.add_argument("--device", default="cpu", choices=["cpu", "cuda"], help="推論裝置，預設 cpu")
    parser.add_argument("--compute-type", default=None, help="CTranslate2 精度（int8／float16／float32…）；不給依 device 自動選預設值")
    parser.add_argument("--timestamps", action="store_true", help=".md 逐字稿內文也標每段開始時間；.srt 永遠都有時間戳")
    parser.add_argument("--no-vad", action="store_true", help="關閉語音活動偵測（預設開啟，會自動跳過靜音段落）")
    parser.add_argument("--input-dir", default=str(DEFAULT_INPUT_DIR), help="輸入資料夾，預設本 skill 的 input/")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="輸出資料夾，預設本 skill 的 output/")
    args = parser.parse_args()

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise SystemExit(
            "找不到 faster-whisper，請先在本 skill 資料夾執行 `poetry install`（見 README「環境建置」）"
        )

    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    targets = resolve_targets(input_dir, args.file)
    language = args.language or None
    compute_type = args.compute_type or ("float16" if args.device == "cuda" else "int8")

    print(f"載入模型：{args.model}（device={args.device}, compute_type={compute_type}）… 第一次使用會下載模型檔，需要網路")
    model = WhisperModel(args.model, device=args.device, compute_type=compute_type)

    failed = []
    for media_path in targets:
        print(f"轉錄中：{media_path.name}")
        try:
            md_path = transcribe_file(
                model, args.model, media_path, output_dir,
                language=language, task=args.task,
                timestamps=args.timestamps, vad_filter=not args.no_vad,
            )
            print(f"  → {md_path}")
        except Exception as exc:  # noqa: BLE001
            print(f"  失敗：{exc}", file=sys.stderr)
            failed.append(media_path.name)

    if failed:
        print(f"\n{len(failed)} 個檔案失敗：{', '.join(failed)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
