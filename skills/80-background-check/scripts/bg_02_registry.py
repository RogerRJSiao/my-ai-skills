"""公司登記與專利。

  公司登記：經濟部商工登記「開放資料 API」（data.gcis.nat.gov.tw，不需要瀏覽器）
            - 公司負責人資料查詢（以姓名查）→ 每家公司再查基本資料（狀態、所在地）
              與董監事資料（只留本人那一列的職稱）
            → bg_4-1_gcis.jsonl
            「公司董事或監察人或經理人」以姓名反查只有 findbiz 網頁提供，而 findbiz 的防火牆會
            封鎖自動化查詢，所以不自動查：結果裡附上手動查詢的步驟（manual）。
            （API 清單裡標「(測試)」的，例如分公司經理人查詢，要先向商業發展署申請 IP 授權才能用，這裡不用。）
  專利：中華民國專利資訊檢索系統「表格檢索」的發明人(IN) 欄位（Playwright，免開視窗）
            → bg_4-2_tipo.jsonl

  python scripts/bg_02_registry.py --item 1 [--skip-gcis] [--skip-tipo]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request

from playwright.sync_api import sync_playwright

from bg_common import (
    FILE_REGISTRY_STATUS, FINDBIZ_URL, BgError, display_name, find_person, https_context, launch_chrome,
    log, looks_blocked, now_iso, person_dir, polite_sleep, setup_stdout, write_json, write_jsonl,
)

GCIS_BASE = "https://data.gcis.nat.gov.tw/od/data/api/"
#--API 代號見 https://data.gcis.nat.gov.tw/od/rule
GCIS_API_RESPONSIBLE = "4B61A0F1-458C-43F9-93F3-9FD6DA5E1B08"     # 21. 公司負責人資料查詢
GCIS_API_COMPANY = "5F64D864-61CB-4D0D-8AD9-492047CC1EA6"         # 2. 公司登記基本資料-應用一
GCIS_API_DIRECTORS = "4E5F7653-1B91-4DDC-99D5-468530FAE396"       # 14. 公司登記董監事資料
GCIS_MAX_COMPANIES = 50

TIPO_HOME = "https://tiponet.tipo.gov.tw/twpat1/"
#--表格檢索的發明人(IN) 欄位；旁邊的隱藏欄位 @_4_16_T = T_IN
TIPO_FIELD_INVENTOR = "input[name=_4_16_T]"
#--結果表格要另外打開的欄位：申請人、發明人（判斷是不是同一個人用）
TIPO_EXTRA_COLUMNS = ["_0_11_S_PA", "_0_11_S_IN"]
TIPO_COLUMNS = {"PN": "公開公告號", "ID": "公開公告日", "AN": "申請號", "AD": "申請日",
                "TI": "專利名稱", "PA": "申請人", "IN": "發明人", "LS": "案件狀態"}


#--公司登記 (開放資料 API)
def gcis_url(api: str, flt: str, top: int = 50) -> str:
    q = urllib.parse.urlencode({"$format": "json", "$filter": flt, "$skip": 0, "$top": top})
    return GCIS_BASE + api + "?" + q


def gcis_get(api: str, flt: str, top: int = 50) -> list[dict]:
    req = urllib.request.Request(gcis_url(api, flt, top), headers={"User-Agent": "Mozilla/5.0"})
    body = urllib.request.urlopen(req, timeout=30, context=https_context()).read().decode("utf-8")
    if not body.strip():
        return []
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        #--例如「非授權介接之IP」：API 回的是說明文字而不是 JSON
        raise BgError(f"商工登記 API 沒有回傳資料：{body.strip()[:120]}")


def roc_to_iso(d: str) -> str:
    """民國日期 1130905 → 2024-09-05；不是 7 碼就原樣回傳。"""
    d = (d or "").strip()
    if re.fullmatch(r"\d{7}", d):
        return f"{int(d[:3]) + 1911}-{d[3:5]}-{d[5:]}"
    return d


def query_gcis(name: str) -> list[dict]:
    rows: list[dict] = []
    log(f"  公司負責人：{name}")
    companies = gcis_get(GCIS_API_RESPONSIBLE, f"Responsible_Name eq {name}", top=GCIS_MAX_COMPANIES)
    for c in companies:
        no = c.get("Business_Accounting_NO", "")
        polite_sleep((0.5, 1.5))
        basic = (gcis_get(GCIS_API_COMPANY, f"Business_Accounting_NO eq {no}") or [{}])[0]
        directors = gcis_get(GCIS_API_DIRECTORS, f"Business_Accounting_NO eq {no}")
        #--只留本人那一列：其他董監事的姓名、持股與這次調查無關，不存
        positions = sorted({d.get("Person_Position_Name", "") for d in directors
                            if d.get("Person_Name") == name and d.get("Person_Position_Name")})
        rows.append({
            "source": "公司負責人",
            "統一編號": no,
            "公司名稱": c.get("Company_Name") or basic.get("Company_Name", ""),
            "職稱": "、".join(positions) or "代表人",
            "公司狀態": basic.get("Company_Status_Desc", ""),
            "所在地": basic.get("Company_Location", ""),
            "核准設立日期": roc_to_iso(basic.get("Company_Setup_Date", "")),
            "最後核准變更日期": roc_to_iso(basic.get("Change_Of_Approval_Data", "")),
            "url": gcis_url(GCIS_API_COMPANY, f"Business_Accounting_NO eq {no}"),
            "fetched_at": now_iso(),
        })
    return rows


#--專利 (TIPO 表格檢索)
def query_tipo(name: str) -> tuple[int, list[dict]]:
    """回傳 (總筆數, 第一頁結果)。網址帶 session 代碼會過期，所以每次從首頁取「表格檢索」的連結。"""
    log(f"  專利發明人：{name}")
    with sync_playwright() as pw:
        ctx, page = launch_chrome(pw, headless=True)
        try:
            page.goto(TIPO_HOME, wait_until="domcontentloaded")
            #--首頁載入後會再轉址到帶 session 代碼的網址，等連結出現再讀
            try:
                page.wait_for_selector("a:text-is('表格檢索')", state="attached", timeout=20000)
            except Exception:
                pass
            href = page.evaluate("""() => { const a = [...document.querySelectorAll('a')]
                .find(a => a.innerText.trim() === '表格檢索'); return a ? a.href : null; }""")
            if not href:
                raise BgError("TIPO 首頁找不到「表格檢索」連結，可能改版了"
                              + ("（或出現驗證頁面）" if looks_blocked(page) else ""))
            page.goto(href, wait_until="domcontentloaded")
            page.fill(TIPO_FIELD_INVENTOR, name)
            page.locator("input[name=BUTTON][value=檢索]:visible").first.click()
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(2000)
            m = re.search(r"\((\d+)筆\)", page.inner_text("body"))
            total = int(m.group(1)) if m else 0
            if total == 0:
                return 0, []
            #--打開申請人、發明人欄位再顯示一次
            #--這些勾選框在收合的面板裡（看不到就點不到），直接設定表單狀態再送出
            page.evaluate("""(cols) => cols.forEach(n => {
                const el = document.querySelector(`input[name='${n}']`); if (el) el.checked = true; })""",
                TIPO_EXTRA_COLUMNS)
            with page.expect_navigation(wait_until="domcontentloaded"):
                page.evaluate("""() => document.querySelector("input[name=BUTTON][value='顯示結果']").click()""")
            page.wait_for_timeout(2000)
            #--從公告號欄位往上找所在的列；直接篩 tr 會連外層的版面表格一起算到
            rows = page.evaluate("""(cols) => [...document.querySelectorAll('td.sumtd2_PN')]
                .map(td => td.closest('tr'))
                .map(tr => { const o = {};
                    for (const c of cols) { const td = tr.querySelector('td.sumtd2_' + c);
                        o[c] = td ? td.innerText.replace(/\\s+/g, ' ').trim() : ''; }
                    return o; })""", list(TIPO_COLUMNS))
        finally:
            ctx.close()
    fetched_at = now_iso()
    out = [{**{TIPO_COLUMNS[k]: v for k, v in r.items()},
            "url": TIPO_HOME, "檢索條件": f"表格檢索 發明人(IN)={name}", "fetched_at": fetched_at}
           for r in rows]
    return total, out


def cmd_registry(person: dict, skip_gcis: bool = False, skip_tipo: bool = False) -> dict:
    """README 流程圖的 4. 公司登記與專利；一個來源失敗另一個照查，stage 是 registry_done 或 registry_partial。"""
    #--建立 (或沿用) 輸出資料夾
    out = person_dir(person, create=True)
    #--公司登記、專利都只登記中文姓名；沒有中文名時用英文名查（多半查不到）
    name = display_name(person)
    res: dict = {"dir": str(out), "name": name}
    status: dict[str, dict] = {}

    def run_source(label: str, key: str, filename: str, skip: bool, query) -> None:
        """執行一個來源；任何錯誤 (API 沒有回傳、斷線、逾時、改版) 只記錄原因，不影響另一個來源。"""
        path = out / filename
        if skip:
            status[label] = {"status": "skipped"}
            return
        try:
            rows, summary = query()
        except Exception as e:
            #--失敗就刪掉舊結果，避免 init 把上一次的資料當成這次的
            path.unlink(missing_ok=True)
            status[label] = {"status": "error", "error": f"{type(e).__name__}: {e}".splitlines()[0][:200]}
            log(f"[FAIL] {label}：{status[label]['error']}")
            return
        write_jsonl(path, rows)
        status[label] = {"status": "ok", "records": len(rows)}
        #--專利的總筆數也存進狀態檔，第 5 步寫 profile 時要用
        if "total" in summary:
            status[label]["total"] = summary["total"]
        res[key] = summary

    def gcis():
        rows = query_gcis(name)
        return rows, {"records": len(rows),
                      "companies": [f"{r['公司名稱']}（{r['職稱']}，{r['公司狀態']}）" for r in rows]}

    def tipo():
        total, rows = query_tipo(name)
        return rows, {"total": total, "saved": len(rows), "note": "只存第一頁" if total > len(rows) else ""}

    #--4-1. 公司登記: 開放資料 API 以姓名查負責人 → bg_4-1_gcis.jsonl
    run_source("公司登記", "gcis", "bg_4-1_gcis.jsonl", skip_gcis, gcis)
    #--4-2. 專利: TIPO 表格檢索的發明人 → bg_4-2_tipo.jsonl (只存第一頁)
    run_source("專利", "tipo", "bg_4-2_tipo.jsonl", skip_tipo, tipo)
    #--兩個來源的結果 (ok/error/skipped) 寫進狀態檔，render 依此在報告註明哪個沒查到
    write_json(out / FILE_REGISTRY_STATUS, {"checked_at": now_iso(), **status})
    #--董事/監察人/經理人反查無法自動查，附上手動查詢步驟
    res["manual"] = (f"董事／監察人／經理人以姓名反查只能在 findbiz 網頁手動查：開 {FINDBIZ_URL}，"
                     f"「搜尋資料」選「公司董事或監察人或經理人」，查詢條件輸入「{name}」")
    failed = [k for k, v in status.items() if v["status"] == "error"]
    return {"stage": "registry_partial" if failed else "registry_done", "status": status, **res}


def main(argv=None) -> int:
    #--終端機輸出改成 UTF-8 (Windows 預設 cp950 印不出 ›、é 等字元)
    setup_stdout()
    #--讀參數: 項次；--skip-gcis / --skip-tipo 可跳過公司登記 / 專利
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--item", required=True, help="input_people.csv 的項次")
    ap.add_argument("--skip-gcis", action="store_true")
    ap.add_argument("--skip-tipo", action="store_true")
    a = ap.parse_args(argv)
    try:
        #--從 input_people.csv 找出這個項次的人
        res = cmd_registry(find_person(a.item), a.skip_gcis, a.skip_tipo)
    except BgError as e:
        #--預期中的錯誤 (找不到項次、名單缺欄位等): 印出原因，回傳 1
        log(f"[FAIL] {e}")
        return 1
    #--把結果摘要印成 JSON，給 Claude 判斷下一步；有來源失敗 (registry_partial) 時回傳 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 1 if res["stage"] == "registry_partial" else 0


if __name__ == "__main__":
    sys.exit(main())
