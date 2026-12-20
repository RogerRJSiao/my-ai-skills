"""查詢紀錄（bg_5-1_records.json）與彙整（bg_5-1_profile.json）：建立骨架、檢查 Claude 填的內容、產出 bg_6-2_report.md。

  init   依步驟 3、4 的結果檔建立 bg_5-1_records.json（每個網址一筆，判定／摘要留空）與 bg_5-1_profile.json 骨架；
         已經存在的檔案不覆蓋（--overwrite 才重建）
  render 檢查 bg_5-1_records.json 與 bg_5-1_profile.json → 沒有錯誤才寫 bg_6-2_report.md，並把這次的 profile
         加一筆到 output/bg_profiles_fetched.json（每筆開頭有寫入時刻；舊的筆數保留）

  python scripts/bg_03_report.py init --item 1
  python scripts/bg_03_report.py render --item 1

結束代碼：0 = 通過；1 = 有錯誤（看輸出的 errors）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys

from bg_common import (
    DIR_BG_OUTPUT, FILE_REGISTRY_STATUS, FINDBIZ_URL, VERDICTS, BgError, display_name, find_person,
    log, now_iso, person_dir, read_json, read_jsonl, setup_stdout, write_json,
)

#--摘要字數：去掉空白後的字元數，含標點
SUMMARY_RANGE = (100, 200)
#--profile.json 的欄位與順序（使用者指定）；清單欄位每項一句
PROFILE_FIELDS = ["項次", "姓名", "別名", "專業領域", "現職", "學歷", "經歷", "專利或著作", "查詢日期時刻"]
PROFILE_LIST_FIELDS = ["別名", "專業領域", "現職", "學歷", "經歷", "專利或著作"]
#--只查公開的專業資訊：摘要與 profile 出現這些詞就擋下（健康、家庭、宗教、政治等與講者評估無關）
SENSITIVE_TERMS = ["病危", "病史", "疾病", "住院", "手術", "支架", "中風", "心梗", "癌",
                   "離婚", "婚姻", "配偶", "子女", "宗教", "信仰", "政黨", "黨籍", "性向"]
#--合併檔：每次 render 加一筆，用寫入時刻區分新舊
FILE_PROFILES_ALL = DIR_BG_OUTPUT / "bg_profiles_fetched.json"


def count_chars(s: str) -> int:
    return len(re.sub(r"\s+", "", s or ""))


def sensitive_hits(*texts: str) -> list[str]:
    return [t for t in SENSITIVE_TERMS if any(t in x for x in texts)]


#--init
def build_records(out) -> list[dict]:
    by_url: dict[str, dict] = {}

    def add(url, source, query, title, fetched_at):
        rec = by_url.get(url)
        if rec:
            if query not in rec["搭配關鍵詞"]:
                rec["搭配關鍵詞"].append(query)
            return
        by_url[url] = {"來源": source, "搭配關鍵詞": [query], "標題": title, "網址": url,
                       "查詢日期": (fetched_at or now_iso())[:10], "判定": "", "摘要": "", "理由": ""}

    for r in read_jsonl(out / "bg_3-2_bing_stage2.jsonl"):
        #--重查時實際送出的字串可能跟原本不同（見 bg_01_search.search_relevant），記實際送出的
        add(r["url"], "Bing", r.get("query_sent") or r["query"], r["title"], r.get("fetched_at"))
    for r in read_jsonl(out / "bg_4-1_gcis.jsonl"):
        #--API 網址每家公司不同，當作這筆的網址
        add(r["url"], "公司登記", f"公司登記（{r['source']}）", f"{r['公司名稱']}（{r['職稱']}，{r['公司狀態']}）",
            r.get("fetched_at"))
    tipo = read_jsonl(out / "bg_4-2_tipo.jsonl")
    if tipo:
        #--TIPO 沒有固定網址：同一次檢索的專利合併成一筆，標題列出公告號
        add(f"{tipo[0]['url']}#{tipo[0]['檢索條件']}", "專利", f"專利（{tipo[0]['檢索條件']}）",
            "；".join(f"{t['公開公告號']} {t['專利名稱']}" for t in tipo), tipo[0].get("fetched_at"))
    return list(by_url.values())


def cmd_init(person: dict, overwrite: bool) -> dict:
    out = person_dir(person)
    res: dict = {"stage": "init_done", "dir": str(out), "created": [], "kept": []}
    rec_path, prof_path = out / "bg_5-1_records.json", out / "bg_5-1_profile.json"
    #--5-1. 建 bg_5-1_records.json、bg_5-1_profile.json 骨架 (5-2 到 5-4 由 Claude 填寫)
    if overwrite or not rec_path.exists():
        records = build_records(out)
        if not records:
            raise BgError("沒有 stage2、公司登記或專利的結果：先執行 bg_01_search.py stage2 與 bg_02_registry.py")
        write_json(rec_path, {"item": person["項次"], "name": display_name(person),
                              "hint": person["已知線索"], "records": records})
        res["created"].append(rec_path.name)
    else:
        res["kept"].append(rec_path.name)
    if overwrite or not prof_path.exists():
        kw = out / "bg_1-2_keywords.json"
        asked_at = read_json(kw)["stage1_at"] if kw.exists() else now_iso()
        aliases = [person["英文名"]] if person["中文名"] and person["英文名"] else []
        profile: dict = {f: [] for f in PROFILE_FIELDS}
        item = int(person["項次"]) if person["項次"].isdigit() else person["項次"]
        profile.update({"項次": item, "姓名": display_name(person), "別名": aliases,
                        "查詢日期時刻": asked_at})
        write_json(prof_path, profile)
        res["created"].append(prof_path.name)
    else:
        res["kept"].append(prof_path.name)
    res["records"] = len(read_json(rec_path)["records"])
    return res


#--render
def check(person: dict, records: list[dict], profile: dict) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    for i, r in enumerate(records, 1):
        tag = f"records[{i}]（{r.get('網址', '')[:60]}）"
        verdict = r.get("判定", "")
        if verdict not in VERDICTS:
            errors.append(f"{tag} 判定要填 {'／'.join(VERDICTS)} 其中之一，目前是「{verdict}」")
            continue
        if verdict == "相符":
            n = count_chars(r.get("摘要", ""))
            if not SUMMARY_RANGE[0] <= n <= SUMMARY_RANGE[1]:
                errors.append(f"{tag} 摘要 {n} 字，要 {SUMMARY_RANGE[0]}～{SUMMARY_RANGE[1]} 字")
            if not r.get("網址"):
                errors.append(f"{tag} 相符的結果一定要有網址")
        elif not r.get("理由"):
            warnings.append(f"{tag} 判定「{verdict}」建議寫理由")
        if hits := sensitive_hits(r.get("摘要", "")):
            errors.append(f"{tag} 摘要提到 {'、'.join(hits)}：只寫公開的專業資訊，請刪掉")
    if not any(r.get("判定") == "相符" for r in records):
        warnings.append("沒有任何一筆判定為「相符」：bg_5-1_profile.json 的內容沒有來源可對應")

    missing = [f for f in PROFILE_FIELDS if f not in profile]
    extra = [f for f in profile if f not in PROFILE_FIELDS]
    if missing:
        errors.append(f"bg_5-1_profile.json 缺欄位：{'、'.join(missing)}")
    if extra:
        errors.append(f"bg_5-1_profile.json 多了欄位：{'、'.join(extra)}（只能有 {'、'.join(PROFILE_FIELDS)}）")
    if str(profile.get("項次", "")) != person["項次"] or profile.get("姓名") != display_name(person):
        errors.append("bg_5-1_profile.json 的項次或姓名跟 input_people.csv 不一致")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}", str(profile.get("查詢日期時刻", ""))):
        errors.append("bg_5-1_profile.json 的查詢日期時刻要是 ISO 8601 含時區，例如 2026-12-20T14:30:00+08:00")
    for f in PROFILE_LIST_FIELDS:
        v = profile.get(f)
        if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
            errors.append(f"bg_5-1_profile.json 的「{f}」要是字串清單（沒有資料就給空清單 []）")
        elif not v and f != "別名":
            warnings.append(f"bg_5-1_profile.json 的「{f}」是空的（查無資料就保留空清單）")
        elif hits := sensitive_hits(*v):
            errors.append(f"bg_5-1_profile.json 的「{f}」提到 {'、'.join(hits)}：只寫公開的專業資訊")
    return errors, warnings


def md_cell(s: str) -> str:
    return (s or "").replace("|", "｜").replace("\n", " ").strip()


def render_md(person: dict, records: list[dict], manual: list[str]) -> str:
    name = display_name(person)
    kept = [r for r in records if r["判定"] == "相符"]
    dropped = [r for r in records if r["判定"] != "相符"]
    lines = [f"# 背景調查查詢紀錄：{name}（項次 {person['項次']}）", ""]
    if person["已知線索"]:
        lines += [f"已知線索：{person['已知線索']}", ""]
    lines += ["| 項次 | 姓名 | 搭配關鍵詞 | 摘要 | 網址 | 查詢日期 |", "|---|---|---|---|---|---|"]
    for r in kept:
        lines.append(f"| {person['項次']} | {md_cell(name)} | {md_cell('、'.join(r['搭配關鍵詞']))} | "
                     f"{md_cell(r['摘要'])} | {md_cell(r['網址'])} | {r['查詢日期']} |")
    if dropped:
        lines += ["", "## 排除的結果（同名他人或無法確認）", "",
                  "| 判定 | 標題 | 網址 | 理由 |", "|---|---|---|---|"]
        for r in dropped:
            lines.append(f"| {r['判定']} | {md_cell(r['標題'])} | {md_cell(r['網址'])} | {md_cell(r.get('理由', ''))} |")
    if manual:
        lines += ["", "## 未自動查詢"]
        for m in manual:
            lines += ["", m]
    lines += ["", "> 只收錄公開的專業資訊，僅供講者／合作對象評估使用。"]
    return "\n".join(lines) + "\n"


def append_profile(profile: dict) -> int:
    """把這次的 profile 加到 bg_profiles_fetched.json 的最後一筆，開頭加寫入時刻；回傳總筆數。
    查詢日期時刻是 stage1 的時間，只重跑 render 時會相同，所以另外記寫入時刻。"""
    items = read_json(FILE_PROFILES_ALL) if FILE_PROFILES_ALL.exists() else []
    items.append({"寫入時刻": now_iso(), **profile})
    write_json(FILE_PROFILES_ALL, items)
    return len(items)


def cmd_render(person: dict) -> dict:
    out = person_dir(person)
    rec_path, prof_path = out / "bg_5-1_records.json", out / "bg_5-1_profile.json"
    if not rec_path.exists() or not prof_path.exists():
        raise BgError("沒有 bg_5-1_records.json／bg_5-1_profile.json：先執行 bg_03_report.py init")
    records = read_json(rec_path)["records"]
    profile = read_json(prof_path)
    #--6-1. 檢查: 有錯誤就回傳 has_errors，不寫任何檔案
    errors, warnings = check(person, records, profile)
    res: dict = {"dir": str(out), "errors": errors, "warnings": warnings,
                 "counts": {v: sum(1 for r in records if r.get("判定") == v) for v in VERDICTS}}
    if errors:
        res["stage"] = "has_errors"
        return res
    #--6-2. 寫 bg_6-2_report.md、bg_5-1_profile.json，並加一筆到 output/bg_profiles_fetched.json
    status = read_json(out / FILE_REGISTRY_STATUS) if (out / FILE_REGISTRY_STATUS).exists() else {}
    #--查詢失敗的來源要寫明，否則讀報告的人會以為是「查無資料」
    manual = [f"{label}查詢失敗 ({md_cell(s['error']).replace('<', '&lt;')})：這次沒有{label}資料，不代表查無資料；稍後重跑 bg_02_registry.py。"
              for label, s in status.items() if isinstance(s, dict) and s.get("status") == "error"]
    if (out / "bg_4-1_gcis.jsonl").exists() or status.get("公司登記", {}).get("status") == "error":
        manual.append(f"公司董事／監察人／經理人以姓名反查：請手動到 {FINDBIZ_URL} "
                      f"選「公司董事或監察人或經理人」查「{display_name(person)}」（findbiz 會封鎖自動化查詢）。")
    #--profile.json 依使用者指定的欄位順序重寫一次
    profile = {f: profile[f] for f in PROFILE_FIELDS}
    write_json(prof_path, profile)
    (out / "bg_6-2_report.md").write_text(render_md(person, records, manual), encoding="utf-8")
    res.update(stage="rendered", report=str(out / "bg_6-2_report.md"), profiles_all=str(FILE_PROFILES_ALL),
               entries_in_profiles_all=append_profile(profile))
    return res


def main(argv=None) -> int:
    #--終端機輸出改成 UTF-8 (Windows 預設 cp950 印不出 ›、é 等字元)
    setup_stdout()
    #--讀參數: init 或 render、項次；--overwrite 讓 init 重建已存在的骨架
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["init", "render"])
    ap.add_argument("--item", required=True, help="input_people.csv 的項次")
    ap.add_argument("--overwrite", action="store_true", help="init 時重建已存在的 bg_5-1_records.json／bg_5-1_profile.json")
    a = ap.parse_args(argv)
    try:
        #--從 input_people.csv 找出這個項次的人
        person = find_person(a.item)
        #--執行 README 流程圖的 5. init (步驟 5-1) 或 6. render (步驟 6-1、6-2)
        #     init 遇到已存在的檔案會保留，除非 --overwrite
        res = cmd_init(person, a.overwrite) if a.command == "init" else cmd_render(person)
    except BgError as e:
        #--預期中的錯誤 (找不到項次、沒有步驟 3、4 的結果、還沒 init 等): 印出原因，回傳 1
        log(f"[FAIL] {e}")
        return 1
    #--把結果摘要印成 JSON，給 Claude 判斷下一步；render 檢查出錯誤 (has_errors) 時回傳 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 1 if res.get("stage") == "has_errors" else 0


if __name__ == "__main__":
    sys.exit(main())
