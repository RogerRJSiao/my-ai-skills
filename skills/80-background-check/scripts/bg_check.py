"""一次往下走一步：看這個人的輸出資料夾做到哪裡，存入 Claude 填的內容，再執行下一步（給 MCP 的 bg_check 用）。

  不給 --item：列出 input_people.csv 的人、各自的資料夾與下一步 (next_step)
  給 --item：先存 stdin 的 {"keywords", "records", "profile"}（都可省略，規則同 bg_files.py put），
            再依進度執行下一步，回傳 stage 與這一步需要的資料 (materials)

  next_step  stage1 → keywords → stage2 → registry → init → verdicts → profile → render → done
  stage      confirm_search   下一步要開 Chrome (stage1／stage2)，加 --run-search 才執行
             need_keywords    stage1 完成：從 materials 挑 keywords 存回
             stage2_done      stage2 完成：再呼叫一次查公司登記與專利
             need_verdicts    records 還有沒判定的：materials 帶這些網址的證據
             need_profile     有判定「相符」但 profile 還是空的：materials 帶相符的摘要與公司登記、專利
             has_errors       render 檢查沒過：依 errors 修正後再呼叫
             rendered         已寫 bg_6-2_report.md 並加一筆到 bg_profiles_fetched.json
             done             報告已存在，什麼都沒做（要重跑用 --redo render）

  --redo stage1|stage2|registry|init|render：明確重跑某一步（init 會清掉已填的判定；render 會在
  bg_profiles_fetched.json 再多一筆：先問使用者）。一次只執行一個耗時步驟 (stage1、stage2、registry)；
  registry 之後的 init 會接著做。

  python scripts/bg_check.py
  python scripts/bg_check.py --item 1 --run-search
  python scripts/bg_check.py --item 1 --data - < filled.json

結束代碼：0 = 成功（stage 見輸出）；1 = 有錯誤（看 stderr 的 [FAIL]）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from bg_01_search import CATEGORIES, cmd_stage1, cmd_stage2
from bg_02_registry import cmd_registry
from bg_03_report import PROFILE_LIST_FIELDS, cmd_init, cmd_render
from bg_common import (
    FILE_REGISTRY_STATUS, VERDICTS, BgError, display_name, find_person, log, person_dir, read_json, read_jsonl,
    setup_stdout,
)
from bg_files import FILES, PUTTERS, cmd_list

REDO = ("stage1", "stage2", "registry", "init", "render")
SEARCH_STEPS = ("stage1", "stage2")
#--need_verdicts 每筆網頁內文預設回傳幾字（檔案裡存的是前 3,000 字）
DEFAULT_PAGE_CHARS = 1500


def find_dir(person: dict) -> Path | None:
    try:
        return person_dir(person)
    except BgError:
        return None


def next_step(out: Path | None) -> str:
    """依資料夾裡已有的檔案決定下一步。"""
    if out is None or not (out / FILES["stage1"]).exists():
        return "stage1"
    kw = out / FILES["keywords"]
    if not kw.exists() or not any((read_json(kw).get("selected") or {}).values()):
        return "keywords"
    if not (out / FILES["stage2"]).exists():
        return "stage2"
    if not (out / FILE_REGISTRY_STATUS).exists():
        return "registry"
    rec_path, prof_path = out / FILES["records"], out / FILES["profile"]
    if not rec_path.exists() or not prof_path.exists():
        return "init"
    records = read_json(rec_path)["records"]
    if any(not r.get("判定") for r in records):
        return "verdicts"
    #--有「相符」的資料，profile 卻全空：還沒填（沒有相符的資料時 profile 本來就可以是空的）
    profile = read_json(prof_path)
    if any(r["判定"] == "相符" for r in records) and \
            not any(profile.get(f) for f in PROFILE_LIST_FIELDS if f != "別名"):
        return "profile"
    if not (out / FILES["report"]).exists():
        return "render"
    return "done"


#--各 stage 給 Claude 的資料
def materials_keywords(person: dict, out: Path) -> dict:
    kw = read_json(out / FILES["keywords"])
    rows = [{k: r.get(k, "") for k in ("query", "title", "url", "snippet")} for r in read_jsonl(out / FILES["stage1"])]
    return {"已知線索": person["已知線索"], "top20": kw.get("top20", []), "selected": kw.get("selected", {}),
            "categories": CATEGORIES, "stage1": rows}


def materials_verdicts(out: Path, max_page_chars: int) -> dict:
    records = read_json(out / FILES["records"])["records"]
    pending = [r for r in records if not r.get("判定")]
    stage2: dict[str, dict] = {}
    for r in read_jsonl(out / FILES["stage2"]):
        stage2.setdefault(r["url"], {"snippet": r.get("snippet", ""),
                                     "page_text": (r.get("page_text") or "")[:max_page_chars],
                                     "page_error": r.get("page_error", "")})
    gcis = {r["url"]: r for r in read_jsonl(out / FILES["gcis"])}
    tipo = read_jsonl(out / FILES["tipo"])
    evidence = []
    for r in pending:
        url = r["網址"]
        if r["來源"] == "Bing":
            ev = stage2.get(url, {})
        elif r["來源"] == "公司登記":
            ev = {"公司登記": gcis.get(url, {})}
        else:
            ev = {"專利": tipo}
        evidence.append({**{k: r[k] for k in ("來源", "標題", "網址", "搭配關鍵詞")}, **ev})
    return {"pending": len(pending), "records": len(records), "evidence": evidence,
            "registry_status": _status(out)}


def materials_profile(out: Path) -> dict:
    records = read_json(out / FILES["records"])["records"]
    return {"matched": [{k: r[k] for k in ("來源", "標題", "網址", "摘要")} for r in records if r["判定"] == "相符"],
            "公司登記": read_jsonl(out / FILES["gcis"]), "專利": read_jsonl(out / FILES["tipo"]),
            "registry_status": _status(out), "profile": read_json(out / FILES["profile"])}


def _status(out: Path) -> dict:
    p = out / FILE_REGISTRY_STATUS
    return read_json(p) if p.exists() else {}


def _counts(out: Path) -> dict:
    records = read_json(out / FILES["records"])["records"]
    return {v: sum(1 for r in records if r.get("判定") == v) for v in VERDICTS}


#--主流程
def advance(person: dict, data: dict, *, run_search: bool, redo: str | None, fetch_pages: bool,
            max_page_chars: int) -> dict:
    res: dict = {"item": person["項次"], "name": display_name(person)}
    out = find_dir(person)

    #--1. 先存 Claude 填的內容（全部格式檢查過才寫入，見 bg_files.py）
    saved = {}
    for name in ("keywords", "records", "profile"):
        if name in data:
            if out is None:
                raise BgError(f"項次 {person['項次']} 還沒有查詢資料夾：{name} 要等 stage1 之後才能存")
            saved[name] = PUTTERS[name](out, data[name])
    if saved:
        res["saved"] = saved

    #--2. 決定這次要做哪一步
    step = redo or next_step(out)
    res["step"] = step

    #--3. 會開 Chrome 的步驟：沒有 run_search 就先停下來，讓 Claude 告訴使用者
    if step in SEARCH_STEPS:
        if not run_search:
            msg = ("下一步會開 Chrome 視窗查 Bing；若出現驗證碼，請使用者在該視窗 5 分鐘內手動完成（不要嘗試繞過）。"
                   "告訴使用者後，以 run_search=true 再呼叫一次。")
            if step == "stage2":
                msg += "stage2 約 5 分鐘。"
            return {**res, "stage": "confirm_search", "next_step": step, "message": msg}
        if step == "stage1":
            res["result"] = cmd_stage1(person)
            out = person_dir(person)
            return {**res, "stage": "need_keywords", "next_step": "keywords",
                    "materials": materials_keywords(person, out)}
        res["result"] = cmd_stage2(person, fetch=fetch_pages)
        #--沒有資料夾時 cmd_stage2 已拋 BgError，走到這裡 out 必有值
        assert out is not None
        if redo and (out / FILES["records"]).exists():
            res["note"] = "已經 init 過：新結果不會自動進 bg_5-1_records.json；要以 redo=init 重建（會清掉已填的判定，先問使用者）"
        return {**res, "stage": "stage2_done", "next_step": next_step(out)}

    if step == "keywords":
        #--keywords 只會由 next_step 給出，而 out 為 None 時 next_step 回傳 stage1
        assert out is not None
        return {**res, "stage": "need_keywords", "next_step": "keywords",
                "materials": materials_keywords(person, out)}

    #--4. 公司登記與專利；之後的 init 很快，接著做
    if step == "registry":
        res["result"] = cmd_registry(person)
        out = person_dir(person)
        if redo and (out / FILES["records"]).exists():
            res["note"] = "已經 init 過：新結果不會自動進 bg_5-1_records.json；要以 redo=init 重建（會清掉已填的判定，先問使用者）"
            step = next_step(out)
        else:
            step = "init"
    if step == "init":
        res["init"] = cmd_init(person, overwrite=redo == "init")
        step = next_step(out)

    #--verdicts、profile、done 只會由 next_step 給出（out 為 None 時回傳 stage1；redo=init 沒有資料夾時
    #--cmd_init 已拋 BgError）；render 不在此列：redo=render 沒有資料夾時要讓 cmd_render 拋 BgError
    if step == "verdicts":
        assert out is not None
        return {**res, "stage": "need_verdicts", "next_step": step, "materials": materials_verdicts(out, max_page_chars)}
    if step == "profile":
        assert out is not None
        return {**res, "stage": "need_profile", "next_step": step, "materials": materials_profile(out)}
    if step == "render":
        r = cmd_render(person)
        return {**res, **r, "next_step": "render" if r["stage"] == "has_errors" else "done"}
    #--done：報告已存在，不重寫也不再加一筆到 bg_profiles_fetched.json
    assert out is not None
    report = out / FILES["report"]
    if saved:
        res["note"] = ("報告已存在，剛存的內容還沒進 bg_6-2_report.md：要更新就以 redo=render 重跑"
                       "（bg_profiles_fetched.json 會再多一筆，先問使用者）")
    return {**res, "stage": "done", "next_step": "done", "dir": str(out), "report": str(report),
            "counts": _counts(out), "report_md": report.read_text(encoding="utf-8")}


def cmd_people() -> dict:
    res = cmd_list()
    for p in res["people"]:
        p["next_step"] = next_step(Path(p["dir"]) if p["dir"] else None) if display_name(p) else None
    return res


def main(argv=None) -> int:
    #--終端機輸出改成 UTF-8 (Windows 預設 cp950 印不出 ›、é 等字元)
    setup_stdout()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--item", help="input_people.csv 的項次；不給就列出名單與進度")
    ap.add_argument("--data", help="'-' 表示從 stdin 讀 JSON：{keywords?, records?, profile?}")
    ap.add_argument("--run-search", action="store_true", help="下一步是 stage1／stage2 時才開 Chrome 執行")
    ap.add_argument("--redo", choices=REDO, help="明確重跑某一步")
    ap.add_argument("--no-fetch", action="store_true", help="stage2 不讀結果網頁內文")
    ap.add_argument("--max-page-chars", type=int, default=DEFAULT_PAGE_CHARS,
                    help=f"need_verdicts 每筆網頁內文最多回傳幾字（預設 {DEFAULT_PAGE_CHARS}）")
    a = ap.parse_args(argv)
    try:
        if not a.item:
            res = cmd_people()
        else:
            data = {}
            if a.data == "-":
                #--stdin 一律當 UTF-8 讀（Windows 預設 cp950 會把中文鍵讀成亂碼）
                raw = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace").strip()
                try:
                    data = json.loads(raw) if raw else {}
                except json.JSONDecodeError as e:
                    raise BgError(f"stdin 不是合法的 JSON：{e}")
                if not isinstance(data, dict) or set(data) - set(PUTTERS):
                    raise BgError(f"stdin 要是物件，鍵只能是 {'、'.join(PUTTERS)}")
            res = advance(find_person(a.item), data, run_search=a.run_search, redo=a.redo,
                          fetch_pages=not a.no_fetch, max_page_chars=a.max_page_chars)
    except BgError as e:
        log(f"[FAIL] {e}")
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
