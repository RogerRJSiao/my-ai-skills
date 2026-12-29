"""檢查逐字稿來源檔案是否可用，在執行 step_02_build.py 之前先跑。

用法：
    python scripts/T1_50_eng_words/step_01_check_source.py <逐字稿.md 或流水號>
        # 流水號例如 AT0001，會自動去 41-audio-transcribe/output/ 底下找對應的 hash 檔名

檢查項目：
- 檔案存在
- 檔案非空
- 有 41-audio-transcribe 固定的表頭分隔線（---），確認是預期的逐字稿格式
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent  # scripts/（通用讀檔在這裡）
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from transcript_io import resolve_transcript_path  # noqa: E402


def check_source(md_path: Path) -> list[str]:
    problems = []
    if not md_path.is_file():
        problems.append(f"找不到逐字稿：{md_path}")
        return problems  # 檔案都不存在，後面檢查沒意義

    text = md_path.read_text(encoding="utf-8")
    if not text.strip():
        problems.append(f"逐字稿是空檔案：{md_path}")
        return problems

    if "\n---\n" not in text:
        problems.append(f"{md_path} 沒有 41-audio-transcribe 固定的表頭分隔線（---），不是預期的逐字稿格式")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("transcript", help="錄音逐字稿 .md 路徑，或 41-audio-transcribe 的流水號（例如 AT0001）")
    args = parser.parse_args()

    problems = check_source(resolve_transcript_path(args.transcript))
    print(f"來源檢查：{'通過' if not problems else f'{len(problems)} 項問題'}")
    for p in problems:
        print(f"  - {p}")

    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
