"""「單字清單」樣板：把逐字稿內文解析成單字資料。

這是目前唯一實作的輸出樣板；未來若要支援其他整理方式，會是在 scripts/
下新增一個樣板專屬的資料夾（解析模組 + 編號的 CLI 腳本），而不是讓這份
檔案兼容多種格式。逐字稿的通用讀檔（跟樣板無關）在上一層的 transcript_io.py。

錄音的結構（依單字錄音的念法）：
    Unit 3, Corporate Governance and Organizational Change.
    Basic words.
    1. Accomplish.
    The aspiring entrepreneur has accomplished her goal ...
    ...
    Advanced words.
    1. Adjustment.
    ...

序號語音辨識有時會轉成阿拉伯數字（"1. Accomplish."），有時會轉成英文數字單字
（"One, absolute." "Twenty-one, prevent."），兩種都支援，取決於錄音與辨識結果。

解析規則：
- 單元：第一個符合 "Unit <數字>" 的行。
- 區段：「Basic words」／「Advanced words」行；第一個單字有時會黏在區段行後面
  （例如「Basic words, one, absolute.」），這裡會拆開處理。
- 單字：「<序號>. <單字>.」或「<序號>, <單字>.」行，序號必須依序（1 → 30），
  避免把句子裡的數字誤判成單字。
- 例句：單字後面第一個非空白的文字行。
- 語音辨識常把「21. Overhaul.」黏在前一句後面，這裡會拆回來。
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent.parent  # T1-eng-docs-generation/
# 拼寫轉換沿用 41-audio-transcribe 的對照表，避免兩處維護
AUDIO_SCRIPTS = SKILL_DIR.parent / "41-audio-transcribe" / "scripts"
if str(AUDIO_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(AUDIO_SCRIPTS))

try:
    from transcribe import to_american_spelling  # type: ignore
except ImportError:  # 找不到 41 的腳本時就不做拼寫轉換
    def to_american_spelling(text: str) -> str:
        return text

TIMESTAMP_RE = re.compile(r"^\[\d{1,2}:\d{2}(?::\d{2})?\]\s*")
UNIT_RE = re.compile(r"^unit\s*(\d+)\s*[,.:：]?\s*(.*?)\.?$", re.IGNORECASE)
# 區段行，第一個單字有時會黏在後面（例如 "Basic words, one, absolute."）
SECTION_PREFIX_RE = re.compile(r"^(basic|advanced)\s+words\s*[,.]?\s*(.*)$", re.IGNORECASE)

# 序號語音辨識有時是阿拉伯數字（"21"），有時是英文數字單字（"twenty-one"）
_NUMBER_UNITS = [
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
    "eighteen", "nineteen",
]
_NUMBER_TENS = {"twenty": 20, "thirty": 30}

NUMBER_WORDS: dict[str, int] = {w: i + 1 for i, w in enumerate(_NUMBER_UNITS)}
for _tens_word, _tens_val in _NUMBER_TENS.items():
    NUMBER_WORDS[_tens_word] = _tens_val
    for _i, _w in enumerate(_NUMBER_UNITS[:9], start=1):
        NUMBER_WORDS[f"{_tens_word}-{_w}"] = _tens_val + _i

_NUMBER_WORD_PATTERN = "|".join(sorted(NUMBER_WORDS, key=len, reverse=True))
_NUM_RE = rf"(?:\d+|{_NUMBER_WORD_PATTERN})"


def _parse_num(raw: str) -> int:
    raw = raw.strip()
    return int(raw) if raw.isdigit() else NUMBER_WORDS[raw.lower()]


HEADING_RE = re.compile(rf"^({_NUM_RE})[.,]\s*([A-Za-z][A-Za-z' \-]{{0,40}}?)\.?$", re.IGNORECASE)
# 黏在句子後面的標題，例如 "... on August 12, 21, overhaul." 或 "..., twenty-one, prevent."
MERGED_HEADING_RE = re.compile(
    rf"^(?P<sent>.+?),?\s+(?P<num>{_NUM_RE}),\s*(?P<word>[A-Za-z][A-Za-z' \-]{{0,40}}?)\.?$",
    re.IGNORECASE,
)


@dataclass
class Entry:
    number: int
    word: str
    sentence: str | None = None


@dataclass
class Section:
    name: str  # "Basic Words" / "Advanced Words"
    entries: list[Entry] = field(default_factory=list)


@dataclass
class Unit:
    number: int | None
    title: str | None
    sections: list[Section] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def has_entries(unit: Unit) -> bool:
    """最基本的結構檢查：解析後是否至少有一個區段、一個單字。

    parse_transcript 只認得「單字錄音」這個樣板；餵進其他內容的逐字稿
    不會出錯，但也解析不出任何東西。呼叫端應該在這裡擋下來，
    選擇「不產生輸出檔」，而不是呼叫封裝函式寫出一個幾乎空白的檔案。
    """
    return any(sec.entries for sec in unit.sections)


def _clean_word(raw: str) -> str:
    word = to_american_spelling(raw.strip().rstrip(".").strip())
    return word[:1].upper() + word[1:]


def _clean_sentence(text: str) -> str:
    text = to_american_spelling(text.strip())
    text = re.sub(r"\s+", " ", text)
    if text and text[-1] not in ".?!\"'”":
        text += "."
    return text


def parse_transcript(body: str) -> Unit:
    lines = []
    for raw in body.splitlines():
        line = TIMESTAMP_RE.sub("", raw).strip()
        if line:
            lines.append(line)

    unit = Unit(number=None, title=None)
    section: Section | None = None
    expected = 1
    current: Entry | None = None

    def start_entry(num: int, word: str) -> None:
        nonlocal current, expected
        current = Entry(number=num, word=_clean_word(word))
        section.entries.append(current)  # type: ignore[union-attr]
        expected = num + 1

    for line in lines:
        if unit.number is None:
            m = UNIT_RE.match(line)
            if m:
                unit.number = int(m.group(1))
                unit.title = m.group(2).strip() or None
                continue

        m = SECTION_PREFIX_RE.match(line)
        if m:
            name = f"{m.group(1).capitalize()} Words"
            section = Section(name=name)
            unit.sections.append(section)
            expected = 1
            current = None
            remainder = m.group(2).strip()
            if remainder:
                # 第一個單字黏在區段行後面，例如 "Basic words, one, absolute."
                hm = HEADING_RE.match(remainder)
                if hm and _parse_num(hm.group(1)) == expected:
                    start_entry(_parse_num(hm.group(1)), hm.group(2))
            continue

        if section is None:
            continue  # 區段開始前的文字（標題、說明）不處理

        m = HEADING_RE.match(line)
        if m and _parse_num(m.group(1)) == expected:
            start_entry(_parse_num(m.group(1)), m.group(2))
            continue

        m = MERGED_HEADING_RE.match(line)
        if m and _parse_num(m.group("num")) == expected:
            if current is not None and current.sentence is None:
                current.sentence = m.group("sent").strip() + "."
            start_entry(_parse_num(m.group("num")), m.group("word"))
            continue

        if current is not None:
            current.sentence = (
                line if current.sentence is None else f"{current.sentence} {line}"
            )

    for sec in unit.sections:
        for entry in sec.entries:
            if entry.sentence is None:
                unit.warnings.append(f"{sec.name} {entry.number}. {entry.word}：缺少例句")
            else:
                entry.sentence = _clean_sentence(entry.sentence)
    if unit.number is None:
        unit.warnings.append("找不到 Unit 行")
    return unit
