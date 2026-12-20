"""驗證 dx_mail_copy.py 的資料來源：郵件檔、src/ 的場次規劃表與素材、15 的範本 job 與 HTML 模板、
文案 JSON（--copy）。

  python scripts/dx_source_check.py [--session 3] [--copy output/copy_20261225.json]

結束代碼 = 失敗項目數。dx_mail_copy.py 也 import 這裡的函式。
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import cast

#--命名：類型在前（DIR_／FILE_／JOB_／HTML_／FIELDS_／ROLES_／IGNORE_），再接所屬與用途
#--所屬：DX = 90-dx-copywriter、READ = 10-mail-read、WRITE = 15-mail-write、BG = 80-background-check
DIR_DX = Path(__file__).resolve().parents[1]
DIR_ROOT = DIR_DX.parent
DIR_DX_SRC = DIR_DX / "src"
DIR_DX_OUTPUT = DIR_DX / "output"

DIR_READ = DIR_ROOT / "10-mail-read"
DIR_READ_KD01 = DIR_READ / "output" / "kd01_info_dx_by_workshop" / "all"

DIR_WRITE = DIR_ROOT / "15-mail-write"
DIR_WRITE_JOBS = DIR_WRITE / "jobs"
DIR_WRITE_GENERATED = DIR_WRITE_JOBS / "generated"
DIR_WRITE_SCRIPTS = DIR_WRITE / "scripts"
DIR_WRITE_TEMPLATES = DIR_WRITE / "templates"

#--80 的背景調查結果：只讀這一份（80 的 README 指定給其他 skill 讀的檔案），不讀各人資料夾裡的 bg_* 檔
FILE_BG_PROFILES = DIR_ROOT / "80-background-check" / "output" / "bg_profiles_fetched.json"

#--文案 JSON 欄位：v1/v2 共用欄位；必填 = 共用欄位 + 兩個版本各自的活動說明
FIELDS_SHARED = ["date", "video_title", "speaker", "speaker_bio", "video_desc", "tags"]
FIELDS_REQUIRED = FIELDS_SHARED + ["topic_intro_v1", "topic_intro_v2"]

#--文案欄位 → (15 的範本 job, 產生到 jobs/generated/ 的 job 名稱)
JOB_MAP = {
    "topic_intro_v1": ("dx_promotion_v1.json", "dx_copywriter_v1"),
    "topic_intro_v2": ("dx_promotion_v2.json", "dx_copywriter_v2"),
}

#--文案字數與標籤規則（只提醒，不擋流程）；依 2026 年 29 集歸納，見 references/copy_style.md
#--字數 = 去掉換行後的字元數，含標點、空白與 emoji
#--  活動說明：A／B／C 三期最小值 57／34／48 取最小 34，容許 30–40
#--  影片簡介：A／B／C 三期平均 189／183／230 再平均約 200，容許 180–220
STYLE_INTRO_TARGET, STYLE_INTRO_RANGE = 34, (30, 40)
STYLE_DESC_TARGET, STYLE_DESC_RANGE = 200, (180, 220)
STYLE_TAGS_RANGE = (3, 5)
STYLE_INTRO_V2_PREFIX = "這週將放映"

#--15 的 HTML 模板；檔名寫死在 draft_dx_promotion_v1/v2.py 的 TEMPLATE_FILE，那邊改名這裡要跟著改
HTML_TEMPLATES = ["temp_dx_promnotion_v1.html", "temp_dx_promnotion_v2.html"]

#--HTML 模板裡的佔位符，例如 {{影片標題}}
PLACEHOLDER_RE = re.compile(r"\{\{[^{}]+\}\}")

#--場次規劃表：一列一場；留在 src/ 跨集使用，archive 只備存副本
#--歷次電郵檔名、原檔檢查次數由本檔單獨執行 --session 時回寫；文案生成次數、文案歸檔位置由 dx_mail_copy.py 的 apply、archive 回寫
FILE_DX_PLAN = DIR_DX_SRC / "plan_workshops.csv"
FIELDS_PLAN = ["場次", "預定日期", "活動種類", "活動全名", "地點", "線上同步", "主辦者",
               "影片全名", "逐字稿檔名", "講義文字檔名", "歷次電郵檔名", "原檔檢查次數", "文案生成次數", "文案歸檔位置"]
FIELDS_PLAN_REQUIRED = ["場次", "預定日期", "活動種類", "活動全名", "地點", "主辦者", "影片全名"]
PLAN_DATE_RE = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")

#--src/ 素材：代號 → (名稱, 規劃表的檔名欄位, 欄位空白時的預設檔名, 是否必有)
ROLES_DX_SRC = {
    "transcript": ("影片逐字稿", "逐字稿檔名", "transcript.md", True),
    "handout": ("影片講義文字", "講義文字檔名", "handout.md", False),
}

#--主講者：一集一位，讀 src/speaker.json（每集改這份；不進版控，archive 不搬、只備存副本）
#--speaker.example.json 是格式範本（進版控），程式不讀；第一次使用時複製成 speaker.json
#--nick_name 可以是空字串，experiences 是字串清單（可以是空清單），其他兩個欄位必填
#--speaker／speaker_bio 由 format_speaker() 產生：簡介 = job_title + experiences 前 SPEAKER_BIO_EXPERIENCES 項
FILE_DX_SPEAKER = DIR_DX_SRC / "speaker.json"
FILE_DX_SPEAKER_EXAMPLE = DIR_DX_SRC / "speaker.example.json"
FIELDS_SPEAKER_REQUIRED = ["full_name", "job_title"]
SPEAKER_BIO_EXPERIENCES = 2

#--src/ 裡不算主題素材的檔案（不檢查、archive 也不搬）
IGNORE_DX_SRC = {"README.md", ".gitkeep", "plan_workshops.example.csv", "speaker.example.json", "speaker.json"}


class SourceError(Exception):
    """資料來源不存在或格式不對。"""


#--1. 10-mail-read 的讀信產出
def latest_mail_file() -> Path:
    #--找 kd01 的 all 子資料夾修改時間最新的 .md
    files = list(DIR_READ_KD01.rglob("*.md"))
    if not files:
        raise SourceError(f"找不到郵件檔：{DIR_READ_KD01}\n"
                          "請先在 10-mail-read 執行 run_weekly.py（或 MCP 的 mail_run_weekly）。")
    #--回傳存檔時戳最大的 .md 完整路徑
    return max(files, key=lambda p: p.stat().st_mtime)


def latest_history_file() -> Path:
    #--dx_mail_copy.py context（第 0 步）產生的歷次摘要：output/ 第一層最新的 history_*.md
    files = list(DIR_DX_OUTPUT.glob("history_*.md"))
    if not files:
        raise SourceError(f"找不到歷次摘要（{DIR_DX_OUTPUT}\\history_*.md）：請先執行 "
                          "python scripts/dx_mail_copy.py context --session <場次>")
    return max(files, key=lambda p: p.stat().st_mtime)

#--2. src/ 的場次規劃表與素材
def list_src_files() -> list[Path]:
    #--列出 src/ 底下所有檔案（不含說明檔），依路徑排序
    if not DIR_DX_SRC.exists():
        return []
    return sorted(p for p in DIR_DX_SRC.rglob("*") if p.is_file() and p.name not in IGNORE_DX_SRC)


def load_plan() -> tuple[list[dict], list[str], str]:
    #--回傳 (各列, 欄位順序, 編碼)；Excel 存的 CSV 可能是 UTF-8（含 BOM）或 Big5，兩種都讀
    if not FILE_DX_PLAN.is_file():
        raise SourceError(f"找不到場次規劃表：{FILE_DX_PLAN}")
    raw = FILE_DX_PLAN.read_bytes()
    for enc in ("utf-8-sig", "cp950"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise SourceError(f"場次規劃表不是 UTF-8 或 Big5：{FILE_DX_PLAN}")

    #--欄位要齊全；欄名與內容去掉前後空白，略過整列空白
    reader = csv.DictReader(io.StringIO(text, newline=""))
    fieldnames = [f.strip() for f in reader.fieldnames or []]
    reader.fieldnames = fieldnames
    missing = [f for f in FIELDS_PLAN if f not in fieldnames]
    if missing:
        raise SourceError(f"場次規劃表缺少欄位：{', '.join(missing)}（{FILE_DX_PLAN}）")
    rows = [{k: (v or "").strip() for k, v in r.items() if k} for r in reader]
    return [r for r in rows if any(r.values())], fieldnames, enc


def parse_plan_date(text: str) -> date:
    #--預定日期接受 2026-12-25、2026/12/25、2026/1/5
    m = PLAN_DATE_RE.fullmatch(text.strip())
    try:
        if not m:
            raise ValueError
        return date(*map(int, m.groups()))
    except ValueError as e:
        raise SourceError(f"場次規劃表的預定日期看不懂：{text}（要 yyyy-mm-dd 或 yyyy/m/d）") from e


def find_session(rows: list[dict], session: str) -> dict:
    #--依場次找那一列：要剛好一列、必填欄位都有、預定日期看得懂；01 與 1 視為同一場
    def norm(s: str) -> str:
        return str(int(s)) if s.isdigit() else s

    hits = [r for r in rows if norm(r["場次"]) == norm(session.strip())]
    if not hits:
        have = "、".join(r["場次"] for r in rows) or "（沒有任何場次）"
        raise SourceError(f"場次規劃表找不到場次「{session}」；目前有：{have}")
    if len(hits) > 1:
        raise SourceError(f"場次規劃表的場次「{session}」重複 {len(hits)} 列")
    row = hits[0]
    missing = [f for f in FIELDS_PLAN_REQUIRED if not row[f]]
    if missing:
        raise SourceError(f"場次 {session} 缺少：{', '.join(missing)}")
    parse_plan_date(row["預定日期"])
    #--線上同步：有線上同步填 Y，沒有留空
    if row["線上同步"].upper() not in ("Y", ""):
        raise SourceError(f"場次 {session} 的線上同步只能填 Y 或留空：{row['線上同步']}")
    return row


def session_files(row: dict) -> dict[str, Path]:
    #--逐字稿、講義的路徑：依規劃表的檔名欄位，空白用預設檔名；不能指到 src/ 以外
    paths = {}
    for role, (_, column, default, _) in ROLES_DX_SRC.items():
        path = (DIR_DX_SRC / (row[column] or default)).resolve()
        if not path.is_relative_to(DIR_DX_SRC.resolve()):
            raise SourceError(f"{column} 要是 src/ 裡的檔名：{row[column]}")
        paths[role] = path
    return paths


def load_speaker() -> dict:
    #--speaker.json 要存在、是一個物件（只存一位主講者），四個欄位型別正確
    if not FILE_DX_SPEAKER.is_file():
        raise SourceError(f"找不到主講者資料：{FILE_DX_SPEAKER}\n"
                          f"請把 {FILE_DX_SPEAKER_EXAMPLE.name} 複製成 {FILE_DX_SPEAKER.name} 再改成這一集的講者"
                          "（講者查過 80-background-check 時，可用 dx_mail_copy.py speaker-from-bg 產生草稿）。")
    try:
        data = json.loads(FILE_DX_SPEAKER.read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SourceError(f"主講者資料不是 UTF-8 的合法 JSON：{FILE_DX_SPEAKER}（{e}）") from e
    if not isinstance(data, dict):
        raise SourceError(f"主講者資料最外層要是物件，且只存一位主講者：{FILE_DX_SPEAKER}")

    #--full_name、job_title 必填；nick_name 是字串（可空）；experiences 是字串清單
    missing = [k for k in FIELDS_SPEAKER_REQUIRED
               if not isinstance(data.get(k), str) or not data[k].strip()]
    if missing:
        raise SourceError(f"主講者資料缺少：{', '.join(missing)}")
    if not isinstance(data.get("nick_name", ""), str):
        raise SourceError("主講者資料的 nick_name 要是字串（沒有暱稱填空字串）")
    exps = data.get("experiences", [])
    if not isinstance(exps, list) or not all(isinstance(x, str) and x.strip() for x in exps):
        raise SourceError("主講者資料的 experiences 要是字串清單，例如 [\"經歷一\", \"經歷二\"]")
    return {
        "full_name": data["full_name"].strip(),
        "nick_name": data.get("nick_name", "").strip(),
        "job_title": data["job_title"].strip(),
        "experiences": [x.strip() for x in exps],
    }


def ensure_plan_writable() -> None:
    #--回寫前先確認規劃表沒被 Excel 鎖住，避免做到一半才失敗
    try:
        with FILE_DX_PLAN.open("ab"):
            pass
    except PermissionError as e:
        raise SourceError(f"場次規劃表無法寫入，請先在 Excel 關閉：{FILE_DX_PLAN}") from e


def update_plan(session: str, **changes: str) -> dict:
    #--改寫某一場的欄位並存回，保留原本的欄位順序與編碼；回傳改好的那一列
    rows, fieldnames, enc = load_plan()
    row = find_session(rows, session)
    row.update(changes)
    try:
        with FILE_DX_PLAN.open("w", encoding=enc, newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
    except PermissionError as e:
        raise SourceError(f"場次規劃表無法寫入，請先在 Excel 關閉：{FILE_DX_PLAN}") from e
    return row

def add_plan_session(values: dict, dry_run: bool = False) -> dict:
    #--在規劃表最後加一列新場次，保留原本的欄位順序與編碼；規劃表不存在時照範例的欄位建一份（UTF-8 含 BOM）
    #--  活動種類、地點、線上同步、主辦者沒給時沿用最後一場；逐字稿、講義檔名沒給時用預設檔名
    #--  由腳本回寫的欄位：兩個次數填 0，歷次電郵檔名、文案歸檔位置留空
    if FILE_DX_PLAN.is_file():
        rows, fieldnames, enc = load_plan()
    else:
        rows, fieldnames, enc = [], FIELDS_PLAN, "utf-8-sig"
    session = values["場次"].strip()
    #--01 與 1 視為同一場（和 find_session 相同）
    def norm(s: str) -> str:
        return str(int(s)) if s.isdigit() else s

    if any(norm(r["場次"]) == norm(session) for r in rows):
        raise SourceError(f"場次規劃表已經有場次「{session}」，不重複新增")
    last = rows[-1] if rows else {}
    row = {f: "" for f in fieldnames}
    #--有給就用（線上同步給空字串代表沒有線上同步），沒給（None）才沿用最後一場
    for f in ("活動種類", "地點", "線上同步", "主辦者"):
        row[f] = values[f].strip() if values.get(f) is not None else last.get(f, "")
    for role, (_, column, default, _) in ROLES_DX_SRC.items():
        row[column] = (values.get(column) or "").strip() or default
    row.update({"場次": session, "預定日期": parse_plan_date(values["預定日期"]).isoformat(),
                "活動全名": values["活動全名"].strip(), "影片全名": values["影片全名"].strip(),
                "原檔檢查次數": "0", "文案生成次數": "0"})
    #--新的這一列要能通過 find_session 的檢查（必填欄位、日期、線上同步）
    find_session([row], session)
    if not dry_run:
        if FILE_DX_PLAN.is_file():
            ensure_plan_writable()
        try:
            with FILE_DX_PLAN.open("w", encoding=enc, newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows([*rows, row])
        except PermissionError as e:
            raise SourceError(f"場次規劃表無法寫入，請先在 Excel 關閉：{FILE_DX_PLAN}") from e
    return row


#--3. 15-mail-write 的範本 job
def load_template_job(template_name: str) -> dict:
    #--範本檔要存在、是合法 JSON、有 params 物件
    path = DIR_WRITE_JOBS / template_name
    if not path.exists():
        raise SourceError(f"找不到範本 job：{path}")
    try:
        job = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SourceError(f"範本 job 不是合法 JSON：{path}（{e}）") from e
    if not isinstance(job.get("params"), dict):
        raise SourceError(f"範本 job 沒有 params 物件：{path}")

    #--範本指定的 draft 腳本要存在，否則產生的 job 跑不起來
    script = job.get("script", "")
    if not (DIR_WRITE_SCRIPTS / script).is_file():
        raise SourceError(f"範本 job 的 script 找不到：{DIR_WRITE_SCRIPTS / script}")
    return job


#--4. 15-mail-write 的 HTML 模板
def check_html_template(name: str) -> None:
    #--模板要存在、能用 UTF-8 讀取
    path = DIR_WRITE_TEMPLATES / name
    if not path.is_file():
        raise SourceError(f"找不到 HTML 模板：{path}")
    try:
        html = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        raise SourceError(f"HTML 模板不是 UTF-8：{path}") from e

    #--內容要是 HTML，且至少有一個 {{...}} 佔位符，否則文案填不進去
    if "<html" not in html.lower():
        raise SourceError(f"HTML 模板沒有 <html> 標籤：{path}")
    if not PLACEHOLDER_RE.search(html):
        raise SourceError(f"HTML 模板沒有任何 {{{{...}}}} 佔位符：{path}")


#--5. 文案 JSON
def load_copy(copy_path: Path) -> dict:
    #--文案檔要存在、是合法 JSON 物件
    if not copy_path.exists():
        raise SourceError(f"找不到文案 JSON：{copy_path}")
    try:
        data = json.loads(copy_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SourceError(f"文案 JSON 格式錯誤：{copy_path}（{e}）") from e
    if not isinstance(data, dict):
        raise SourceError(f"文案 JSON 最外層要是物件：{copy_path}")

    #--必填欄位缺任何一個就算失敗
    missing = [k for k in FIELDS_REQUIRED if not str(data.get(k, "")).strip()]
    if missing:
        raise SourceError(f"文案 JSON 還沒寫完，缺少欄位：{', '.join(missing)}"
                          "（第 1 步建立的草稿只帶入日期、影片、講者；其餘請 Claude 依 "
                          "references/copy_style.md 填寫後再檢查）")

    #--日期要是 yyyy-mm-dd
    try:
        date.fromisoformat(data["date"])
    except ValueError as e:
        raise SourceError(f"文案 JSON 的 date 不是 yyyy-mm-dd：{data['date']}") from e
    return data


def check_copy_matches_session(data: dict, row: dict) -> None:
    #--文案日期要等於該場的預定日期，避免拿錯場次的文案
    planned = parse_plan_date(row["預定日期"])
    if date.fromisoformat(data["date"]) != planned:
        raise SourceError(f"文案日期 {data['date']} 與場次 {row['場次']} 的預定日期 "
                          f"{planned.isoformat()} 不同")


def format_speaker(speaker: dict) -> tuple[str, str]:
    #--回傳 (speaker, speaker_bio)，照原文組合，不改寫：
    #--  speaker：有暱稱寫成「全名 (暱稱)」，沒有就只寫全名
    #--  speaker_bio：職稱，接 experiences 前幾項（依檔案裡的順序，最重要的放前面），以「、」串成一行
    name = speaker["full_name"] + (f" ({speaker['nick_name']})" if speaker["nick_name"] else "")
    bio = "、".join([speaker["job_title"], *speaker["experiences"][:SPEAKER_BIO_EXPERIENCES]])
    return name, bio


def load_bg_profile(name: str) -> dict:
    #--從 bg_profiles_fetched.json 找這個人最新的 profile：
    #--  姓名或別名等於 name（英文不分大小寫）；同一人可能有多筆（重新查詢、重跑 render），取寫入時刻最大的
    #--  同一姓名出現在多個項次時可能是不同的人，不猜，列出來請使用者確認
    if not FILE_BG_PROFILES.is_file():
        raise SourceError(f"找不到背景調查結果：{FILE_BG_PROFILES}\n"
                          "請先在 80-background-check 查詢這位講者。")
    try:
        rows = json.loads(FILE_BG_PROFILES.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SourceError(f"背景調查結果不是 UTF-8 的合法 JSON：{FILE_BG_PROFILES}（{e}）") from e
    key = name.strip().casefold()
    found = [p for p in rows if isinstance(p, dict)
             and key in (str(n).strip().casefold() for n in [p.get("姓名", ""), *p.get("別名", [])])]
    if not found:
        raise SourceError(f"背景調查結果裡沒有「{name}」（比對姓名與別名）：{FILE_BG_PROFILES}")
    people = sorted({(str(p.get("項次")), p.get("姓名", "")) for p in found})
    if len(people) > 1:
        listed = "、".join(f"項次 {i} {n}" for i, n in people)
        raise SourceError(f"「{name}」對到多位：{listed}；可能是同名的不同人，請確認後改用更完整的姓名")
    return max(found, key=lambda p: p.get("寫入時刻", ""))


def draft_speaker_from_bg(profile: dict, name: str) -> dict:
    #--把 profile 照欄位搬成主講者資料的草稿，不改寫內容（縮短職稱、挑經歷由 Claude 做，使用者確認後才寫入）：
    #--  full_name：用呼叫時給的姓名（使用者想在信裡呈現的寫法）；profile 沒有暱稱，nick_name 留空
    #--  job_title：現職第一項；experiences：其餘現職、經歷、學歷依序接在一起
    current = [str(x) for x in profile.get("現職", [])]
    return {
        "full_name": name.strip(),
        "nick_name": "",
        "job_title": current[0] if current else "",
        "experiences": current[1:] + [str(x) for x in profile.get("經歷", []) + profile.get("學歷", [])],
    }


def check_copy_matches_speaker(data: dict, speaker: dict) -> None:
    #--文案的講者要包含主講者資料的全名、簡介要包含職稱，避免拿錯講者的文案
    if speaker["full_name"] not in data["speaker"]:
        raise SourceError(f"文案講者「{data['speaker']}」沒有包含 {FILE_DX_SPEAKER.name} 的全名"
                          f"「{speaker['full_name']}」")
    if speaker["job_title"] not in data["speaker_bio"]:
        raise SourceError(f"文案講者簡介「{data['speaker_bio']}」沒有包含 {FILE_DX_SPEAKER.name} 的職稱"
                          f"「{speaker['job_title']}」")


def count_chars(text: str) -> int:
    #--字數：去掉換行後的字元數（含標點、空白、emoji），和 references/copy_style.md 的統計同一算法
    return len(text.replace("\r", "").replace("\n", ""))


def split_tags(text: str) -> list[str]:
    #--標籤以空白分隔，只算 # 開頭的
    return [t for t in text.split() if t.startswith("#")]


def style_report(data: dict) -> list[dict]:
    #--逐欄回傳 {field, value, rule, ok}；給 check_copy_style 與 preview 的字數表共用
    def row(field: str, value: str, rule: str, ok: bool) -> dict:
        return {"field": field, "value": value, "rule": rule, "ok": ok}

    lo, hi = STYLE_INTRO_RANGE
    out = []
    for key in ("topic_intro_v1", "topic_intro_v2"):
        n = count_chars(str(data.get(key, "")))
        out.append(row(key, f"{n} 字", f"{lo}–{hi} 字（目標 {STYLE_INTRO_TARGET}）", lo <= n <= hi))
    intro_v2 = str(data.get("topic_intro_v2", "")).strip()
    out.append(row("topic_intro_v2 開頭", intro_v2[:len(STYLE_INTRO_V2_PREFIX)],
                   f"以「{STYLE_INTRO_V2_PREFIX}」開頭", intro_v2.startswith(STYLE_INTRO_V2_PREFIX)))
    v1, v2 = str(data.get("topic_intro_v1", "")).strip(), intro_v2
    out.append(row("topic_intro_v1／v2", "不同" if v1 != v2 else "相同", "兩句要不同", v1 != v2))

    lo, hi = STYLE_DESC_RANGE
    n = count_chars(str(data.get("video_desc", "")))
    out.append(row("video_desc", f"{n} 字", f"{lo}–{hi} 字（目標 {STYLE_DESC_TARGET}）", lo <= n <= hi))

    lo, hi = STYLE_TAGS_RANGE
    tags = split_tags(str(data.get("tags", "")))
    out.append(row("tags", f"{len(tags)} 個", f"{lo}–{hi} 個", lo <= len(tags) <= hi))
    return out


def check_copy_style(data: dict) -> list[str]:
    #--不符合字數／標籤規則的項目，回傳提醒文字（不拋例外：規則是建議，使用者可決定保留）
    return [f"{r['field']}：{r['value']}，建議 {r['rule']}" for r in style_report(data) if not r["ok"]]


def copy_path_for(row: dict) -> Path:
    #--文案 JSON 的路徑：output/copy_<預定日期 yyyymmdd>.json
    return DIR_DX_OUTPUT / f"copy_{parse_plan_date(row['預定日期']):%Y%m%d}.json"


def write_copy_draft(row: dict) -> Path | None:
    #--依規劃表該列與 speaker.json 建立文案 JSON 草稿；已存在就不動（可能已經寫好文案），回傳 None
    #--能從資料直接帶的欄位先填好，其餘留空給 Claude 寫；留空的必填欄位會讓 load_copy／apply 擋下
    path = copy_path_for(row)
    if path.exists():
        return None
    try:
        speaker, speaker_bio = format_speaker(load_speaker())
    except SourceError:
        speaker = speaker_bio = ""
    draft = {
        "date": parse_plan_date(row["預定日期"]).isoformat(),
        "video_title": row["影片全名"],
        "speaker": speaker,
        "speaker_bio": speaker_bio,
        "video_desc": "",
        "tags": "",
        "topic_intro_v1": "",
        "topic_intro_v2": "",
        "subject": "",
    }
    DIR_DX_OUTPUT.mkdir(exist_ok=True)
    path.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


#--逐項檢查，回傳每一項的結果（給 main() 印出，也給 dx_mail_copy.py archive 寫進 metadata.json）
def run_checks(copy_path: Path | None = None, session: str | None = None) -> list[dict]:
    results: list[dict] = []

    def ok(kind: str, path: Path, **extra) -> None:
        results.append({"type": kind, "status": "ok", "path": str(path), **extra})

    def fail(kind: str, message: str) -> None:
        results.append({"type": kind, "status": "fail", "message": message})

    def skip(kind: str, message: str) -> None:
        results.append({"type": kind, "status": "skip", "message": message})

    def warn(kind: str, message: str) -> None:
        results.append({"type": kind, "status": "warn", "message": message})

    def mtime_of(path: Path) -> str:
        return f"{datetime.fromtimestamp(path.stat().st_mtime):%Y-%m-%d %H:%M:%S}"

    #--2. 場次規劃表：要存在、欄位齊全
    row = None
    try:
        rows, _, _ = load_plan()
        ok("plan", FILE_DX_PLAN, mtime=mtime_of(FILE_DX_PLAN), sessions=len(rows))
    except SourceError as e:
        rows = None
        fail("plan", str(e))

    #--有指定場次才檢查那一列與它的逐字稿、講義
    #--逐字稿必有；講義選填，但規劃表有填檔名卻找不到也算失敗
    role_paths: dict[str, Path] = {}
    if session is None:
        skip("session", "未指定 --session：不檢查場次、逐字稿、講義")
    elif rows is not None:
        try:
            row = find_session(rows, session)
            role_paths = session_files(row)
            results.append({"type": "session", "status": "ok", "session": row["場次"],
                            "date": row["預定日期"], "video": row["影片全名"]})
        except SourceError as e:
            fail("session", str(e))
    for role, path in role_paths.items():
        #--role_paths 只在 row 取得之後才會有內容
        assert row is not None
        name, column, _, required = ROLES_DX_SRC[role]
        if path.is_file():
            ok("src", path, role=role, mtime=mtime_of(path))
        elif required or row[column]:
            fail("src", f"找不到{name}：{path}")
        else:
            skip("src", f"{name}：沒有（選填）")

    #--郵件檔：資料夾裡最新的一份，找不到才算失敗
    try:
        mail = latest_mail_file()
        ok("mail", mail, mtime=mtime_of(mail))
    except SourceError as e:
        fail("mail", str(e))

    #--歷次摘要（第 0 步的產出）：有指定場次才檢查，要寫進規劃表的「歷次電郵檔名」
    if session is None:
        skip("history", "未指定 --session：不檢查歷次摘要")
    else:
        try:
            hist = latest_history_file()
            ok("history", hist, mtime=mtime_of(hist))
        except SourceError as e:
            fail("history", str(e))

    #--主講者：必有，一律檢查（不需要 --session）
    speaker = None
    try:
        speaker = load_speaker()
        ok("speaker", FILE_DX_SPEAKER, mtime=mtime_of(FILE_DX_SPEAKER),
           full_name=speaker["full_name"])
    except SourceError as e:
        fail("speaker", str(e))

    #--其他素材：規劃表、主講者、逐字稿、講義以外的檔案，不擋流程
    known = {FILE_DX_PLAN.resolve(), FILE_DX_SPEAKER.resolve(), *role_paths.values()}
    for p in list_src_files():
        if p.resolve() not in known:
            ok("src", p, role="other", mtime=mtime_of(p))

    #--3. 範本 job：v1、v2 各檢查一次
    for template_name, _ in JOB_MAP.values():
        try:
            load_template_job(template_name)
            ok("job_template", DIR_WRITE_JOBS / template_name)
        except SourceError as e:
            fail("job_template", str(e))

    #--4. HTML 模板：v1、v2 各檢查一次
    for name in HTML_TEMPLATES:
        try:
            check_html_template(name)
            ok("html_template", DIR_WRITE_TEMPLATES / name)
        except SourceError as e:
            fail("html_template", str(e))

    #--5. 文案 JSON：有給才檢查；有指定場次時日期要對得上，講者要對得上 speaker.json
    if copy_path is not None:
        try:
            data = load_copy(copy_path)
            if row is not None:
                check_copy_matches_session(data, row)
            if speaker is not None:
                check_copy_matches_speaker(data, speaker)
            ok("copy", copy_path)
            #--字數與標籤規則：不符合只提醒（warn），不算失敗項目
            for msg in check_copy_style(data):
                warn("copy_style", msg)
        except SourceError as e:
            fail("copy", str(e))
    return results


def record_session_check(session: str, results: list[dict]) -> dict:
    #--有指定場次且該列有效時（不論其他項目是否通過）：
    #--  原檔檢查次數 +1；有找到歷次摘要時，歷次電郵檔名填入 history 檔名（不同才改）
    #--  建立文案 JSON 草稿 output/copy_<預定日期>.json（已存在就不動）
    #--寫不進去（例如 Excel 開著）只回報在 warnings，不算失敗項目
    rec = {"check_count": None, "history_name": None, "copy_draft": None,
           "copy_path": "", "warnings": []}
    if not any(r["type"] == "session" and r["status"] == "ok" for r in results):
        return rec
    hist_path = next((r["path"] for r in results
                      if r["type"] == "history" and r["status"] == "ok"), None)
    try:
        row = find_session(load_plan()[0], session)
        count = row["原檔檢查次數"] or "0"
        if not count.isdigit():
            raise SourceError(f"原檔檢查次數不是數字：{count}")
        changes = {"原檔檢查次數": str(int(count) + 1)}
        old_hist = row["歷次電郵檔名"]
        if hist_path and Path(hist_path).name != old_hist:
            changes["歷次電郵檔名"] = Path(hist_path).name
        update_plan(session, **changes)
        rec["check_count"] = (int(count), int(count) + 1)
        if "歷次電郵檔名" in changes:
            rec["history_name"] = (old_hist, changes["歷次電郵檔名"])
    except SourceError as e:
        rec["warnings"].append(f"規劃表沒有更新：{e}")
    try:
        row = find_session(load_plan()[0], session)
        path = write_copy_draft(row)
        rec["copy_path"] = str(path or copy_path_for(row))
        rec["copy_draft"] = "created" if path else "exists"
    except (SourceError, OSError) as e:
        rec["warnings"].append(f"文案草稿沒有建立：{e}")
    return rec


#--單獨執行：逐項檢查並印出結果
def main() -> int:
    #--Windows 終端機預設 cp950，改成 UTF-8 才不會印出亂碼
    cast(io.TextIOWrapper, sys.stdout).reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--session",
                    help="一併檢查這一場（plan_workshops.csv 的場次）與它的逐字稿、講義")
    ap.add_argument("--copy", help="一併檢查文案 JSON，例如 output/copy_20261225.json")
    args = ap.parse_args()

    #--每一項印一行；失敗、略過的印原因
    labels = {"mail": "郵件檔", "plan": "場次規劃表", "speaker": "主講者", "history": "歷次摘要", "src": "src/ 素材",
              "job_template": "範本 job", "html_template": "HTML 模板", "copy": "文案 JSON"}
    results = run_checks(Path(args.copy) if args.copy else None, args.session)
    for r in results:
        if r["status"] == "fail":
            print(f"[FAIL] {r['message']}")
        elif r["status"] == "skip":
            print(f"[SKIP] {r['message']}")
        elif r["status"] == "warn":
            print(f"[WARN] 文案規則｜{r['message']}")
        elif r["type"] == "session":
            print(f"[OK]   場次 {r['session']}：{r['date']}｜{r['video']}")
        else:
            label = labels[r["type"]]
            if r.get("role") in ROLES_DX_SRC:
                label = f"src/ {ROLES_DX_SRC[r['role']][0]}"
            elif r.get("role") == "other":
                label = "src/ 其他素材"
            print(f"[OK]   {label}：{r['path']}")

    #--有指定場次且該列有效：回寫規劃表（原檔檢查次數 +1、歷次電郵檔名）、建立文案 JSON 草稿
    if args.session:
        rec = record_session_check(args.session, results)
        if rec["check_count"]:
            old, new = rec["check_count"]
            print(f"\n場次 {args.session} 原檔檢查次數：{old} → {new}")
        if rec["history_name"]:
            old, new = rec["history_name"]
            print(f"場次 {args.session} 歷次電郵檔名：{old or '（空白）'} → {new}")
        if rec["copy_draft"] == "created":
            print(f"文案草稿：已建立 {rec['copy_path']}（video_desc、tags、topic_intro_v1/v2 待 Claude 填寫）")
            print(f"  下一步：在 Claude Code 說「寫 {args.session} 場的文案」，會自動補上空欄位並產生電郵內文 MD")
        elif rec["copy_draft"] == "exists":
            print("文案草稿：已存在，不覆蓋")
        for msg in rec["warnings"]:
            print(f"[WARN] {msg}")

    failed = sum(r["status"] == "fail" for r in results)
    print(f"\n失敗 {failed} 項" if failed else "\n全部通過")
    return failed


if __name__ == "__main__":
    sys.exit(main())
