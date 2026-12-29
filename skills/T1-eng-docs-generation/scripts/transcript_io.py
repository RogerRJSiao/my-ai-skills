"""讀取 41-audio-transcribe 產出的 .md 逐字稿，與輸出樣板無關。

表頭格式固定由 41 的 transcribe.py 產生，跟錄音內容（單字課、會議、簡報…）無關，
所以這一步對任何一份 41 產出的逐字稿都適用；各樣板（例如單字清單）的解析規則
不放在這裡，見各自的 `*_template.py`。
"""

from __future__ import annotations

import re
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent  # T1-eng-docs-generation/scripts/
TRANSCRIBE_OUTPUT_DIR = SCRIPTS_DIR.parent.parent / "41-audio-transcribe" / "output"

SERIAL_RE = re.compile(r"(AT\d{4})(?:\.md)?", re.IGNORECASE)


def resolve_transcript_path(ref: str) -> Path:
    """把使用者輸入解析成逐字稿路徑。

    可以直接給完整路徑，也可以只給 41-audio-transcribe 的流水號（例如 `AT0001`
    或 `AT0001.md`），省去輸入 hash 檔名（`AT0001_99b4b848.md`）的麻煩；流水號會
    去 41-audio-transcribe/output/ 底下用萬用字元比對出實際檔名。
    """
    candidate = Path(ref)
    if candidate.is_file():
        return candidate

    m = SERIAL_RE.fullmatch(ref.strip())
    if not m:
        raise SystemExit(f"找不到逐字稿：{ref}")

    serial = m.group(1).upper()
    matches = sorted(TRANSCRIBE_OUTPUT_DIR.glob(f"{serial}_*.md"))
    if not matches:
        raise SystemExit(f"在 {TRANSCRIBE_OUTPUT_DIR} 找不到流水號 {serial} 的逐字稿")
    if len(matches) > 1:
        names = "、".join(p.name for p in matches)
        raise SystemExit(f"流水號 {serial} 找到多個檔案，無法判斷：{names}")
    return matches[0]


def read_transcript_body(md_path: Path) -> str:
    """跳過 .md 表頭（第一條 --- 之前），只回傳逐字稿內文。

    若找不到表頭分隔線，代表這不是 41-audio-transcribe 產生的 .md，直接報錯，
    避免誤餵其他格式的檔案進去，卻只是靜默地把全文當內文處理。
    """
    text = md_path.read_text(encoding="utf-8")
    if "\n---\n" not in text:
        raise ValueError(f"{md_path} 沒有 41-audio-transcribe 固定的表頭分隔線（---），不是預期的逐字稿格式")
    return text.split("\n---\n", 1)[1]
