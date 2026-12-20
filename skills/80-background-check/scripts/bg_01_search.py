"""Bing 搜尋（Playwright，開視窗的 Chrome）。

  stage1：中文名、英文名各查一次，各取前 10 筆 → bg_1-1_bing_stage1.jsonl；
          從標題＋摘要統計出現最多的 20 個關鍵詞 → bg_1-2_keywords.json 的 top20
  stage2：姓名＋ bg_1-2_keywords.json 的 selected（由 Claude 依已知線索挑選的四類詞）再查，
          每類取前 10 筆，並抓每個網頁的前 3,000 字 → bg_3-2_bing_stage2.jsonl

  python scripts/bg_01_search.py stage1 --item 1
  python scripts/bg_01_search.py stage2 --item 1 [--no-fetch]

注意：Bing 對「直接開搜尋網址」的自動化瀏覽器會回傳不相關的結果，
所以一律從 bing.com 首頁在搜尋框輸入關鍵詞；遇到驗證碼就暫停等人處理，不嘗試破解。
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from collections import Counter
from contextlib import contextmanager
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

from bg_common import (
    DELAY_PAGE, FILE_BG_JIEBA_DICT, FILE_BG_STOPWORDS, BgError, display_name, find_person, launch_chrome, log,
    looks_blocked, now_iso, person_dir, polite_sleep, read_json, setup_stdout,
    wait_for_human, write_json, write_jsonl,
)

BING_HOME = "https://www.bing.com/?setlang=zh-Hant&cc=TW"
RESULTS_PER_QUERY = 10
TOP_KEYWORDS = 20
PAGE_TEXT_CHARS = 3000
PAGE_TIMEOUT_MS = 20000
#--keywords.json 的 selected：四類，各對應一次 stage2 查詢
CATEGORIES = ["專業領域", "現職", "學歷", "經歷"]
#--每類最多帶幾個詞進搜尋（太多詞 Bing 會找不到東西）
WORDS_PER_QUERY = 3
#--結果品質檢查：前 10 筆至少幾筆的標題或摘要提到姓名，否則重查
MIN_RELEVANT = 3
RELEVANCE_RETRIES = 2


#--Bing
def decode_bing_url(href: str) -> str:
    """Bing 的結果連結是 bing.com/ck/a?...&u=a1<base64> 的轉址，解回原始網址。"""
    try:
        u = parse_qs(urlparse(href).query).get("u", [""])[0]
        if u.startswith("a1"):
            raw = u[2:]
            return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8")
    except Exception:
        pass
    return href


def bing_search(page, query: str) -> list[dict]:
    """在 Bing 搜尋框輸入 query，回傳前 RESULTS_PER_QUERY 筆自然搜尋結果（不含廣告）。"""
    box = page.locator("#sb_form_q")
    try:
        box.wait_for(timeout=15000)
    except Exception:
        if looks_blocked(page):
            wait_for_human(page, "#sb_form_q", "Bing")
        else:
            raise BgError("Bing 首頁沒有出現搜尋框，可能改版了")
    box.fill("")
    box.type(query, delay=60)
    old_url = page.url
    box.press("Enter")
    try:
        #--先等網址換成這次的搜尋，否則會讀到上一次查詢還留在頁面上的結果
        page.wait_for_url(lambda u: u != old_url and "/search" in u, timeout=15000)
        page.wait_for_selector("li.b_algo", timeout=15000)
    except Exception:
        if looks_blocked(page):
            wait_for_human(page, "li.b_algo", "Bing")
        else:
            log(f"  [WARN] 「{query}」沒有搜尋結果")
            return []
    #--下半部的結果捲到才會繪製；用 textContent（不受是否繪製影響）而不是 innerText
    page.mouse.wheel(0, 6000)
    page.wait_for_timeout(1500)
    fetched_at = now_iso()
    rows = []
    for li in page.query_selector_all("li.b_algo")[:RESULTS_PER_QUERY]:
        a = li.query_selector("h2 a")
        if not a:
            continue
        snippet = li.query_selector(".b_caption p, .b_lineclamp2, .b_lineclamp3, .b_lineclamp4, p")
        rows.append({
            "query": query,
            "rank": len(rows) + 1,
            "title": _text(a),
            "url": decode_bing_url(a.get_attribute("href") or ""),
            "snippet": _text(snippet),
            "fetched_at": fetched_at,
        })
    return rows


def _text(el) -> str:
    return re.sub(r"\s+", " ", (el.text_content() or "") if el else "").strip()


def search_relevant(page, query: str, person: dict) -> list[dict]:
    """bing_search 加上品質檢查：Bing 偶爾會對自動化瀏覽器回傳與查詢無關的結果
    （例如查「施小榮 星辰 集團」卻回傳「施」字的字典頁）。前 10 筆提到姓名的不到
    MIN_RELEVANT 筆就回首頁重查，最多 RELEVANCE_RETRIES 次；仍然不行就不存，避免垃圾結果存進結果檔。"""
    names = [n.lower() for n in (person["中文名"], person["英文名"]) if n]
    #--同一個查詢字串重查會拿到同樣的無關結果，所以重查時換字串，依序: 只留姓名+第一個詞、詞序反過來、
    #--整串加引號、加上已知線索的第一個詞；去掉重複後取前 RELEVANCE_RETRIES+1 個，不夠就提早停 (不送重複的字串)
    #--結果裡的 query 仍記原本的查詢，方便對應 bg_1-2_keywords.json，實際送出的記在 query_sent
    words = query.split()
    hint = re.split(r"[、，,;；\s]+", person["已知線索"].strip())[0]
    variants = [query]
    if len(words) > 2:
        variants.append(" ".join(words[:2]))
    if len(words) > 1:
        variants.append(" ".join(words[1:] + words[:1]))
    variants.append(f'"{query}"')
    if hint and hint not in query:
        variants.append(f"{query} {hint}")
    variants = list(dict.fromkeys(variants))[:RELEVANCE_RETRIES + 1]
    for attempt, q in enumerate(variants):
        rows = [{**r, "query": query, "query_sent": q} for r in bing_search(page, q)]
        hits = sum(1 for r in rows if any(n in f"{r['title']} {r['snippet']}".lower() for n in names))
        if hits >= min(MIN_RELEVANT, len(rows)) and rows:
            return rows
        if attempt < len(variants) - 1:
            log(f"  [WARN] 「{q}」前 {len(rows)} 筆只有 {hits} 筆提到姓名，像是 Bing 回傳的無關結果；換字串重查")
            polite_sleep()
            page.goto(BING_HOME, wait_until="domcontentloaded")
    log(f"  [WARN] 「{query}」重查 {len(variants) - 1} 次仍是無關結果，這次查詢不存；稍後可重跑")
    return []


def fetch_page_text(ctx, url: str) -> dict:
    """開新分頁讀網頁前 PAGE_TEXT_CHARS 字；需要登入、下載檔或逾時就記錄錯誤，不重試。"""
    page = ctx.new_page()
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
        page.wait_for_timeout(1500)
        text = re.sub(r"\s+", " ", page.inner_text("body")).strip()
        return {"page_text": text[:PAGE_TEXT_CHARS], "page_fetched_at": now_iso()}
    except Exception as e:
        return {"page_text": "", "page_error": str(e).splitlines()[0][:200], "page_fetched_at": now_iso()}
    finally:
        page.close()


#--關鍵詞
def load_stopwords() -> set[str]:
    if not FILE_BG_STOPWORDS.exists():
        return set()
    return {w.strip().lower() for w in FILE_BG_STOPWORDS.read_text(encoding="utf-8").splitlines()
            if w.strip() and not w.startswith("#")}


def top_keywords(rows: list[dict], person: dict, n: int = TOP_KEYWORDS) -> list[dict]:
    """jieba 斷中文、英文另外切字，去掉停用詞、姓名本身、單字與純數字，取出現最多的 n 個。"""
    import jieba  # 載入字典要一兩秒，只有 stage1 用到
    jieba.setLogLevel(60)
    if FILE_BG_JIEBA_DICT.exists():
        jieba.set_dictionary(str(FILE_BG_JIEBA_DICT))
    stop = load_stopwords()
    names = {person["中文名"].lower(), *(w.lower() for w in re.split(r"[\s,.\-]+", person["英文名"]) if w)}
    names.discard("")
    counter: Counter[str] = Counter()
    for r in rows:
        text = f"{r['title']} {r['snippet']}"
        for w in jieba.cut(re.sub(r"[A-Za-z][A-Za-z.+#&'\-]*", " ", text)):
            w = w.strip()
            if len(w) >= 2 and re.search(r"[\u4e00-\u9fff]", w) and w.lower() not in stop and w not in names:
                counter[w] += 1
        for w in re.findall(r"[A-Za-z][A-Za-z.+#&'\-]*[A-Za-z+#]|[A-Za-z]", text):
            lw = w.lower()
            if len(lw) >= 3 and lw not in stop and lw not in names:
                counter[w if w.isupper() else lw] += 1
    for name in names:  # 斷詞可能把姓名切成兩半，例如「施小榮」→「施」「小榮」
        if len(name) >= 3:
            for part in (name[1:], name[:2]):
                counter.pop(part, None)
    return [{"word": w, "count": c} for w, c in counter.most_common(n)]


#--指令
@contextmanager
def open_bing():
    """開 Chrome 視窗 (沿用 .browser_profile) 並進到 Bing 首頁，用完一定關掉；回傳 (ctx, page)。"""
    with sync_playwright() as pw:
        ctx, page = launch_chrome(pw, headless=False, persistent=True)
        try:
            page.goto(BING_HOME, wait_until="domcontentloaded")
            yield ctx, page
        finally:
            ctx.close()


def cmd_stage1(person: dict) -> dict:
    out = person_dir(person, create=True)
    queries = [q for q in (person["中文名"], person["英文名"]) if q]
    rows: list[dict] = []
    #--1-1. Bing 首頁搜尋框: 中文名、英文名各查前 10 筆 → bg_1-1_bing_stage1.jsonl
    with open_bing() as (_, page):
        for i, q in enumerate(queries):
            if i:
                polite_sleep()
            log(f"  Bing：{q}")
            rows += search_relevant(page, q, person)
    write_jsonl(out / "bg_1-1_bing_stage1.jsonl", rows)
    #--1-2. 統計出現最多的 20 個詞 → bg_1-2_keywords.json 的 top20 (已挑好的 selected 保留)
    kw_path = out / "bg_1-2_keywords.json"
    old = read_json(kw_path) if kw_path.exists() else {}
    keywords = {
        "item": person["項次"],
        "name": display_name(person),
        "hint": person["已知線索"],
        "stage1_at": now_iso(),
        "top20": top_keywords(rows, person),
        #--由 Claude 從 top20 依已知線索挑出，每類 1～3 個詞；空的類別 stage2 不查
        "selected": old.get("selected") or {c: [] for c in CATEGORIES},
    }
    write_json(kw_path, keywords)
    return {"stage": "stage1_done", "dir": str(out), "results": len(rows),
            "top20": keywords["top20"], "selected": keywords["selected"]}


def cmd_stage2(person: dict, fetch: bool = True) -> dict:
    out = person_dir(person)
    kw_path = out / "bg_1-2_keywords.json"
    if not kw_path.exists():
        raise BgError("沒有 bg_1-2_keywords.json：先執行 stage1")
    selected = read_json(kw_path).get("selected") or {}
    base = display_name(person)
    plan = [(c, f"{base} {' '.join(selected.get(c, [])[:WORDS_PER_QUERY])}")
            for c in CATEGORIES if selected.get(c)]
    if not plan:
        raise BgError("bg_1-2_keywords.json 的 selected 四類都是空的：請先從 top20 挑出關鍵詞填進去")
    rows: list[dict] = []
    with open_bing() as (ctx, page):
        #--3-1. 每類查「姓名+詞」，Bing 前 10 筆 (提到姓名的不到 3 筆就換詞序重查)
        for i, (cat, q) in enumerate(plan):
            if i:
                polite_sleep()
            log(f"  Bing（{cat}）：{q}")
            for r in search_relevant(page, q, person):
                rows.append({"category": cat, **r})
        #--3-2. 讀每個網頁前 3,000 字 → bg_3-2_bing_stage2.jsonl
        if fetch:
            seen: dict[str, dict] = {}
            for r in rows:
                if r["url"] not in seen:
                    log(f"  讀網頁：{r['url'][:90]}")
                    seen[r["url"]] = fetch_page_text(ctx, r["url"])
                    polite_sleep(DELAY_PAGE)
                r.update(seen[r["url"]])
    write_jsonl(out / "bg_3-2_bing_stage2.jsonl", rows)
    return {"stage": "stage2_done", "dir": str(out), "queries": [q for _, q in plan],
            "results": len(rows), "pages_fetched": sum(1 for r in rows if r.get("page_text")),
            "page_errors": sum(1 for r in rows if r.get("page_error"))}


def main(argv=None) -> int:
    #--終端機輸出改成 UTF-8 (Windows 預設 cp950 印不出 ›、é 等字元)
    setup_stdout()
    #--讀參數: stage1 或 stage2、項次；--no-fetch 讓 stage2 只存搜尋結果、不讀網頁
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["stage1", "stage2"])
    ap.add_argument("--item", required=True, help="input_people.csv 的項次")
    ap.add_argument("--no-fetch", action="store_true", help="stage2 不讀結果網頁內文")
    a = ap.parse_args(argv)
    try:
        #--從 input_people.csv 找出這個項次的人
        person = find_person(a.item)
        #--執行 README 流程圖的 1. stage1 (步驟 1-1、1-2) 或 3. stage2 (步驟 3-1、3-2)
        res = cmd_stage1(person) if a.stage == "stage1" else cmd_stage2(person, fetch=not a.no_fetch)
    except BgError as e:
        #--預期中的錯誤 (找不到項次、還沒挑關鍵詞、驗證逾時等): 印出原因，回傳 1
        log(f"[FAIL] {e}")
        return 1
    #--把結果摘要印成 JSON，給 Claude 判斷下一步
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
