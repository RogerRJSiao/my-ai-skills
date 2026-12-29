"""把錄音逐字稿轉成單字文字檔（「單字清單」樣板），輸出單一格式。

用法（執行前建議先跑 step_01_check_source.py 確認來源檔案沒問題）：
    python scripts/T1_50_eng_words/step_02_build.py <逐字稿.md 或流水號>
        # 流水號例如 AT0001，會自動去 41-audio-transcribe/output/ 底下找對應的 hash 檔名
        # 輸出到 output/<逐字稿檔名>_generated_yyyymmdd_hhMMss.txt
    python scripts/T1_50_eng_words/step_02_build.py <逐字稿.md 或流水號> --out <路徑.txt>

輸出格式（不分版型，只有這一種）：
    Unit 3 Corporate Governance and Organizational Change

    Basic Words

    1. Accomplish
    The aspiring entrepreneur has accomplished her goal ...

    ...

    Advanced Words

    1. Adjustment
    ...
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent  # scripts/（通用讀檔在這裡）
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from transcript_io import read_transcript_body, resolve_transcript_path  # noqa: E402
from template import Unit, has_entries, parse_transcript  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parent.parent.parent  # T1-eng-docs-generation/
DEFAULT_OUTPUT_DIR = SKILL_DIR / "output"


def render(unit: Unit) -> str:
    title = f"Unit {unit.number}" if unit.number is not None else ""
    if unit.title:
        title = f"{title} {unit.title}".strip()
    parts = [title, ""] if title else []
    for sec in unit.sections:
        parts.append(sec.name)
        parts.append("")
        for entry in sec.entries:
            parts.append(f"{entry.number}. {entry.word}")
            parts.append(entry.sentence or "")
            parts.append("")
    return "\n".join(parts).rstrip("\n") + "\n"


def default_out_path(md_path: Path) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return DEFAULT_OUTPUT_DIR / f"{md_path.stem}_generated_{timestamp}.txt"


def write_word_list_txt(unit: Unit, out_path: Path) -> None:
    """封裝函式：單字清單樣板的寫檔動作。呼叫前應先確認 unit 通過基本結構檢查。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render(unit), encoding="utf-8", newline="\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("transcript", help="錄音逐字稿 .md 路徑，或 41-audio-transcribe 的流水號（例如 AT0001）")
    parser.add_argument("--out", help="輸出 .txt 路徑；預設 output/<逐字稿檔名>_generated_yyyymmdd_hhMMss.txt")
    args = parser.parse_args()

    md_path = resolve_transcript_path(args.transcript)

    try:
        body = read_transcript_body(md_path)
    except ValueError as e:
        raise SystemExit(str(e)) from e

    unit = parse_transcript(body)

    # 目前只有「單字清單」這一種輸出樣板：先確認逐字稿解析出基本結構，
    # 不符合的逐字稿（例如會議、簡報等非單字錄音）就不呼叫封裝函式寫檔。
    if not has_entries(unit):
        if unit.warnings:
            print("警告：", file=sys.stderr)
            for w in unit.warnings:
                print(f"  - {w}", file=sys.stderr)
        raise SystemExit("逐字稿沒有解析出任何單字區段，可能不是單字錄音逐字稿；不產生輸出檔。")

    out_path = Path(args.out) if args.out else default_out_path(md_path)
    write_word_list_txt(unit, out_path)

    counts = ", ".join(f"{s.name} {len(s.entries)}" for s in unit.sections) or "無區段"
    print(f"已輸出：{out_path}（{counts}）")
    if unit.warnings:
        print("警告：", file=sys.stderr)
        for w in unit.warnings:
            print(f"  - {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
