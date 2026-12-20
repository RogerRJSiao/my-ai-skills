"""80-background-check 共用：路徑、查詢名單、每人輸出資料夾、jsonl、限速、瀏覽器與驗證碼處理。

bg_01_search.py、bg_02_registry.py、bg_03_report.py 都 import 這裡。
"""

from __future__ import annotations

import csv
import io
import json
import random
import re
import ssl
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import cast

#--命名：類型在前（DIR_／FILE_），再接用途
DIR_BG = Path(__file__).resolve().parents[1]
DIR_BG_SRC = DIR_BG / "src"
DIR_BG_OUTPUT = DIR_BG / "output"
DIR_BG_REFERENCES = DIR_BG / "references"
FILE_BG_PEOPLE = DIR_BG_SRC / "input_people.csv"
FILE_BG_PEOPLE_EXAMPLE = DIR_BG_SRC / "input_people.example.csv"
FILE_BG_STOPWORDS = DIR_BG_REFERENCES / "stopwords.txt"
#--jieba 內建詞庫是簡體，繁體會被切成單字；改用官方 extra_dict/dict.txt.big（含繁體）
FILE_BG_JIEBA_DICT = DIR_BG_REFERENCES / "jieba_dict.txt.big"
#--Bing 用的瀏覽器設定檔（cookie 等）：放在 output/ 底下，不進版控；只給 Bing 用
#--（findbiz 的防火牆會封鎖帶有舊 cookie 的設定檔，所以公司登記改用開放資料 API，不開瀏覽器）
DIR_BG_BROWSER_PROFILE = DIR_BG_OUTPUT / ".browser_profile"
#--董事/監察人/經理人以姓名反查只有 findbiz 網頁提供，且會封鎖自動化查詢：只附手動查詢步驟
FINDBIZ_URL = "https://findbiz.nat.gov.tw/fts/query/QueryBar/queryInit.do"
#--步驟 4 公司登記、專利各自的查詢結果 (ok/error/skipped)
FILE_REGISTRY_STATUS = "bg_4_status.json"

PEOPLE_COLUMNS = ["項次", "中文名", "英文名", "已知線索"]

#--每次查詢之間隨機等待的秒數（不平行、不連發）
DELAY_QUERY = (3.0, 8.0)
DELAY_PAGE = (1.5, 3.0)
#--遇到驗證碼／封鎖頁時，等使用者在瀏覽器視窗手動處理的最長秒數
WAIT_HUMAN_SECONDS = 300

#--查詢紀錄中「判定」只能是這三種；只有「相符」能寫進 bg_5-1_profile.json
VERDICTS = ("相符", "不確定", "他人")


class BgError(Exception):
    """可預期的錯誤（名單缺欄位、找不到項次、上一步沒跑…）：印訊息後以結束代碼 1 結束。"""


def setup_stdout() -> None:
    """Windows 主控台預設 cp950，中文以外的字元（例如 ›、é）會印不出來；一律改成 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            cast(io.TextIOWrapper, stream).reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def now_iso() -> str:
    """查詢日期時刻：ISO 8601 含時區，例如 2026-12-20T14:30:00+08:00。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def polite_sleep(delay: tuple[float, float] = DELAY_QUERY) -> None:
    time.sleep(random.uniform(*delay))


def https_context() -> ssl.SSLContext:
    """一般的憑證驗證，只關掉 Python 3.13 起預設的 X509 嚴格檢查：
    政府網站（data.gcis.nat.gov.tw）的憑證缺 Subject Key Identifier，嚴格模式會拒絕連線。"""
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


#--查詢名單
def load_people() -> list[dict]:
    if not FILE_BG_PEOPLE.exists():
        raise BgError(f"找不到 {FILE_BG_PEOPLE.relative_to(DIR_BG)}：請複製 "
                      f"{FILE_BG_PEOPLE_EXAMPLE.name} 成 input_people.csv 再填入要查的人")
    with FILE_BG_PEOPLE.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in PEOPLE_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise BgError(f"input_people.csv 缺少欄位：{'、'.join(missing)}（需要 {','.join(PEOPLE_COLUMNS)}）")
        return [{k: (row.get(k) or "").strip() for k in PEOPLE_COLUMNS} for row in reader]


def find_person(item: str) -> dict:
    people = load_people()
    for p in people:
        if p["項次"] == str(item).strip():
            if not (p["中文名"] or p["英文名"]):
                raise BgError(f"項次 {item} 的中文名、英文名都是空的")
            return p
    raise BgError(f"input_people.csv 沒有項次 {item}（現有：{'、'.join(p['項次'] for p in people) or '無'}）")


def display_name(person: dict) -> str:
    return person["中文名"] or person["英文名"]


#--每人輸出資料夾
def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_") or "noname"


def is_person_dir(d: Path, item, name: str) -> bool:
    """資料夾名稱剛好是 <yyyymmdd>_<項次>_<姓名>；改過名 (例如加 _test01) 的視為封存，不再使用。"""
    return re.fullmatch(rf"\d{{8}}_{re.escape(_safe(str(item)))}_{re.escape(_safe(name))}", d.name) is not None


def person_dir(person: dict, *, create: bool = False) -> Path:
    """output/<yyyymmdd>_<項次>_<姓名>/：同一項次沿用最新的資料夾；
    create=True 且還沒有時，用今天的日期建立。"""
    suffix = f"{_safe(person['項次'])}_{_safe(display_name(person))}"
    existing = sorted(p for p in DIR_BG_OUTPUT.glob(f"*_{suffix}")
                      if p.is_dir() and is_person_dir(p, person["項次"], display_name(person)))
    if existing:
        return existing[-1]
    if not create:
        raise BgError(f"項次 {person['項次']} 還沒有查詢資料夾：先執行 bg_01_search.py stage1 --item {person['項次']}")
    d = DIR_BG_OUTPUT / f"{date.today():%Y%m%d}_{suffix}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


#--瀏覽器
def launch_chrome(pw, *, headless: bool, persistent: bool = False):
    """優先用本機安裝的 Chrome（channel="chrome"），沒有才用 Playwright 內建的 Chromium。
    persistent=True 時用 DIR_BG_BROWSER_PROFILE（只給 Bing），回傳 (context, page)。"""
    def _launch(channel):
        kw = {"headless": headless, "locale": "zh-TW"}
        if channel:
            kw["channel"] = channel
        if persistent:
            DIR_BG_BROWSER_PROFILE.mkdir(parents=True, exist_ok=True)
            ctx = pw.chromium.launch_persistent_context(str(DIR_BG_BROWSER_PROFILE), **kw)
            return ctx, (ctx.pages[0] if ctx.pages else ctx.new_page())
        browser = pw.chromium.launch(**{k: v for k, v in kw.items() if k != "locale"})
        ctx = browser.new_context(locale="zh-TW")
        return ctx, ctx.new_page()
    try:
        return _launch("chrome")
    except Exception:
        return _launch(None)


#--驗證碼／封鎖頁的特徵（不嘗試破解，只偵測後暫停等人處理）
BLOCK_MARKERS = ("captcha", "驗證您是", "verify you are human", "are you a robot",
                 "unusual traffic", "you have been blocked", "attention required")


def looks_blocked(page) -> bool:
    try:
        text = (page.title() + " " + page.inner_text("body")[:2000]).lower()
    except Exception:
        return False
    return any(m in text for m in BLOCK_MARKERS)


def wait_for_human(page, ready_selector: str, what: str) -> None:
    """頁面出現驗證碼或封鎖時暫停：請使用者在瀏覽器視窗手動完成，
    等 ready_selector 出現就繼續；超過 WAIT_HUMAN_SECONDS 秒則放棄。"""
    log(f"[暫停] {what} 出現驗證或封鎖頁面：請在開啟的瀏覽器視窗手動完成驗證，"
        f"完成後會自動繼續（最多等 {WAIT_HUMAN_SECONDS} 秒）。")
    try:
        page.wait_for_selector(ready_selector, timeout=WAIT_HUMAN_SECONDS * 1000)
    except Exception:
        raise BgError(f"{what} 的驗證沒有在 {WAIT_HUMAN_SECONDS} 秒內完成，已停止；稍後再重跑這一步")
