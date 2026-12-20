"""讀寫每人輸出資料夾裡的檔案：給沒有檔案存取權的呼叫端（例如 MCP 客戶端）完成第 2、5 步。

  list  列出 input_people.csv 的人，以及各自的查詢資料夾與已產生的檔案
  get   讀一個檔案：people／stage1／keywords／stage2／gcis／tipo／status／records／profile／report
  put   寫入 Claude 填的內容（JSON 從 stdin 讀入）：
          keywords  {"專業領域": [...], "現職": [...], "學歷": [...], "經歷": [...]} → bg_1-2_keywords.json 的 selected
          records   [{"網址", "判定", "摘要", "理由"}, ...] → 依網址更新 bg_5-1_records.json 的這三欄
          profile   {"別名": [...], "專業領域": [...], ...} → 更新 bg_5-1_profile.json 的清單欄位
        只改這些欄位，其他欄位（來源、搭配關鍵詞、項次、姓名、查詢日期時刻…）不能改；
        格式與敏感詞的完整檢查在 bg_03_report.py render。

  python scripts/bg_files.py list
  python scripts/bg_files.py get --item 1 --name keywords
  python scripts/bg_files.py put --item 1 --name keywords < selected.json

結束代碼：0 = 成功；1 = 有錯誤（看 stderr 的 [FAIL]）。
"""

from __future__ import annotations

import argparse
import json
import sys

from bg_01_search import CATEGORIES, WORDS_PER_QUERY
from bg_03_report import PROFILE_LIST_FIELDS
from bg_common import (
    DIR_BG_OUTPUT, FILE_REGISTRY_STATUS, VERDICTS, BgError, display_name, find_person, is_person_dir,
    load_people, log, person_dir, read_json, read_jsonl, setup_stdout, write_json,
)

#--get 可讀的檔案；jsonl 回傳清單、json 回傳物件、md 回傳文字
FILES = {
    "stage1": "bg_1-1_bing_stage1.jsonl",
    "keywords": "bg_1-2_keywords.json",
    "stage2": "bg_3-2_bing_stage2.jsonl",
    "gcis": "bg_4-1_gcis.jsonl",
    "tipo": "bg_4-2_tipo.jsonl",
    "status": FILE_REGISTRY_STATUS,
    "records": "bg_5-1_records.json",
    "profile": "bg_5-1_profile.json",
    "report": "bg_6-2_report.md",
}
#--records 只能改這三欄
RECORD_EDITABLE = ("判定", "摘要", "理由")


def _str_list(v, what: str) -> list[str]:
    if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
        raise BgError(f"{what} 要是字串清單（沒有資料就給空清單 []）")
    return [x.strip() for x in v]


#--list
def cmd_list() -> dict:
    people = []
    for p in load_people():
        name = display_name(p)
        entry = {**p, "dir": None, "files": []}
        if name:
            dirs = sorted(d for d in DIR_BG_OUTPUT.glob("*_*_*") if d.is_dir() and is_person_dir(d, p["項次"], name))
            if dirs:
                entry["dir"] = str(dirs[-1])
                entry["files"] = [k for k, f in FILES.items() if (dirs[-1] / f).exists()]
        people.append(entry)
    return {"stage": "ok", "people": people}


#--get
def cmd_get(person: dict, name: str, max_page_chars: int | None) -> dict:
    if name == "people":
        return {"stage": "ok", "person": person}
    out = person_dir(person)
    path = out / FILES[name]
    if not path.exists():
        raise BgError(f"{out.name} 還沒有 {path.name}")
    if path.suffix == ".jsonl":
        data = read_jsonl(path)
        #--stage2 每筆有網頁前 3,000 字，可截短以免一次回傳太多
        if max_page_chars is not None:
            for r in data:
                if r.get("page_text"):
                    r["page_text"] = r["page_text"][:max_page_chars]
    elif path.suffix == ".json":
        data = read_json(path)
    else:
        data = path.read_text(encoding="utf-8")
    return {"stage": "ok", "dir": str(out), "file": path.name, "data": data}


#--put
def put_keywords(out, data) -> dict:
    path = out / FILES["keywords"]
    if not path.exists():
        raise BgError("沒有 bg_1-2_keywords.json：先執行 bg_01_search.py stage1")
    if not isinstance(data, dict):
        raise BgError(f"keywords 要是物件，鍵為 {'、'.join(CATEGORIES)}")
    extra = [k for k in data if k not in CATEGORIES]
    if extra:
        raise BgError(f"keywords 多了類別：{'、'.join(extra)}（只能有 {'、'.join(CATEGORIES)}）")
    selected = {c: _str_list(data.get(c, []), f"keywords 的「{c}」") for c in CATEGORIES}
    over = [c for c, v in selected.items() if len(v) > WORDS_PER_QUERY]
    if over:
        raise BgError(f"keywords 每類最多 {WORDS_PER_QUERY} 個詞：{'、'.join(over)}")
    if not any(selected.values()):
        raise BgError("keywords 四類都是空的：至少要有一類有詞，stage2 才有東西可查")
    kw = read_json(path)
    kw["selected"] = selected
    write_json(path, kw)
    return {"selected": selected}


def put_records(out, data) -> dict:
    path = out / FILES["records"]
    if not path.exists():
        raise BgError("沒有 bg_5-1_records.json：先執行 bg_03_report.py init")
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise BgError("records 要是物件清單，每筆有「網址」與要改的「判定」「摘要」「理由」")
    doc = read_json(path)
    by_url = {r["網址"]: r for r in doc["records"]}
    updates = []
    for i, r in enumerate(data, 1):
        url = r.get("網址", "")
        if url not in by_url:
            raise BgError(f"records[{i}] 的網址不在 bg_5-1_records.json：{url[:80]}")
        extra = [k for k in r if k not in ("網址", *RECORD_EDITABLE)]
        if extra:
            raise BgError(f"records[{i}] 只能改 {'、'.join(RECORD_EDITABLE)}，不能改：{'、'.join(extra)}")
        if "判定" in r and r["判定"] not in VERDICTS:
            raise BgError(f"records[{i}] 判定要填 {'／'.join(VERDICTS)} 其中之一，目前是「{r['判定']}」")
        if not all(isinstance(r.get(k, ""), str) for k in RECORD_EDITABLE):
            raise BgError(f"records[{i}] 的 {'、'.join(RECORD_EDITABLE)} 要是字串")
        updates.append((url, {k: r[k].strip() for k in RECORD_EDITABLE if k in r}))
    #--全部檢查過才寫入，避免只寫一半
    for url, fields in updates:
        by_url[url].update(fields)
    write_json(path, doc)
    pending = sum(1 for r in doc["records"] if not r.get("判定"))
    return {"updated": len(updates), "records": len(doc["records"]), "without_verdict": pending}


def put_profile(out, data) -> dict:
    path = out / FILES["profile"]
    if not path.exists():
        raise BgError("沒有 bg_5-1_profile.json：先執行 bg_03_report.py init")
    if not isinstance(data, dict):
        raise BgError(f"profile 要是物件，鍵為 {'、'.join(PROFILE_LIST_FIELDS)}")
    extra = [k for k in data if k not in PROFILE_LIST_FIELDS]
    if extra:
        raise BgError(f"profile 只能改 {'、'.join(PROFILE_LIST_FIELDS)}，不能改：{'、'.join(extra)}")
    fields = {k: _str_list(v, f"profile 的「{k}」") for k, v in data.items()}
    profile = read_json(path)
    profile.update(fields)
    write_json(path, profile)
    return {"updated": list(fields)}


PUTTERS = {"keywords": put_keywords, "records": put_records, "profile": put_profile}


def cmd_put(person: dict, name: str, raw: str) -> dict:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise BgError(f"stdin 不是合法的 JSON：{e}")
    out = person_dir(person)
    return {"stage": "saved", "dir": str(out), "file": FILES[name], **PUTTERS[name](out, data)}


def main(argv=None) -> int:
    #--終端機輸出改成 UTF-8 (Windows 預設 cp950 印不出 ›、é 等字元)
    setup_stdout()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["list", "get", "put"])
    ap.add_argument("--item", help="input_people.csv 的項次（get、put 必填）")
    ap.add_argument("--name", help=f"get：people、{'、'.join(FILES)}；put：{'、'.join(PUTTERS)}")
    ap.add_argument("--max-page-chars", type=int, help="get stage2 時每筆網頁內文最多回傳幾字")
    a = ap.parse_args(argv)
    try:
        if a.command == "list":
            res = cmd_list()
        else:
            if not a.item or not a.name:
                raise BgError(f"{a.command} 要指定 --item 與 --name")
            valid = PUTTERS if a.command == "put" else ["people", *FILES]
            if a.name not in valid:
                raise BgError(f"{a.command} 的 --name 只能是 {'、'.join(valid)}，目前是「{a.name}」")
            person = find_person(a.item)
            if a.command == "get":
                res = cmd_get(person, a.name, a.max_page_chars)
            else:
                #--stdin 一律當 UTF-8 讀（Windows 預設 cp950 會把中文鍵讀成亂碼）
                res = cmd_put(person, a.name, sys.stdin.buffer.read().decode("utf-8-sig", errors="replace"))
    except BgError as e:
        log(f"[FAIL] {e}")
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
