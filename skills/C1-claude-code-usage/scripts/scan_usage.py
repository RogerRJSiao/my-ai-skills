#!/usr/bin/env python3
"""統計這台電腦的 Claude Code 用量。

只讀本機的 Claude Code 紀錄，不連網；只用 Python 標準函式庫（3.9 以上）。
用量檔的 JSON 架構與公司內部用量回報 skill（ccusage claude daily --json）相同，
不含對話、專案名稱、路徑或電腦名稱；資料來源與比對結果記在 output/run_log.md。

  scan     寫出 C1_<yyyymmdd>/<帳號>-<win|wsl|mac|linux>.json、累積檔 <帳號>-<環境>-history.json 與 run_log.md
  compare  逐日逐模型比對兩個用量檔（例如與 ccusage 的輸出比對）
"""
import argparse
import hashlib
import json
import os
import platform
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DIR = SKILL_DIR / "output"
PRICING_FILE = SKILL_DIR / "references" / "pricing.json"
LOCAL_CONFIG = Path(__file__).resolve().parent / "local_config.json"  # 本機設定，不進版控
ENV_FILE = SKILL_DIR / ".env"  # 本機設定，不進版控（範例見 .env.example）
TOKEN_KEYS = ("inputTokens", "outputTokens", "cacheCreationTokens", "cacheReadTokens")
COMPANY_CCUSAGE = "20.1.3"  # 計算邏輯比對過的 ccusage 版本
ROW_KEYS = TOKEN_KEYS + ("cacheCreation1hTokens",)  # 1h 是 cacheCreationTokens 的其中一部分


def load_env(path):
    """讀 .env（KEY=VALUE，# 開頭是註解）；檔案不存在時回傳空字典。"""
    env = {}
    if Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            env[key.strip()] = value.strip()
    return env


def get_company_skill():
    """公司內部用量回報 skill 的名稱，取自 .env 的 COMPANY_SKILL；沒填就要求使用者確認是否仍要繼續。"""
    name = load_env(ENV_FILE).get("COMPANY_SKILL", "").strip()
    if name:
        return name
    print("=" * 60)
    print("※ 尚未設定 .env 的 COMPANY_SKILL（公司內部用量回報 skill 的名稱）")
    print(f"  複製 {ENV_FILE.parent / '.env.example'} 為 .env 並填入名稱，就能與公司 skill 比對。")
    print("  不設定也能繼續 scan，但不會比對公司 skill 的設定與產出檔。")
    print("=" * 60)
    try:
        answer = input("是否仍要繼續執行（不比對公司 skill）？[y/N]：").strip().lower()
    except EOFError:
        answer = ""
    if answer != "y":
        sys.exit("已取消：請先在 .env 填入 COMPANY_SKILL 後再執行")
    return ""


# ── 計價 ────────────────────────────────────────────────
def load_pricing(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))["models"]


def cost_of(model, row, pricing, prompt_tokens=None):
    """回傳美元金額；價格表沒有這個模型（或沒有它的 fast 價）時回傳 None。"""
    fast = model.endswith("-fast")
    base = model[:-5] if fast else model
    rate = pricing.get(base) or pricing.get(re.sub(r"-\d{8}$", "", base))
    if rate is None or (fast and "fast_multiplier" not in rate):
        return None
    write_1h = row["cacheCreation1hTokens"]
    per_token = {k: round(v / 1e6, 15) for k, v in rate.items()}  # 先換成單一 token 價格，尾數才會與 ccusage 一致
    usd = (row["inputTokens"] * per_token["input"]
           + row["outputTokens"] * per_token["output"]
           + (row["cacheCreationTokens"] - write_1h) * per_token["cache_write_5m"]
           + write_1h * per_token["cache_write_1h"]
           + row["cacheReadTokens"] * per_token["cache_read"])
    if fast:
        usd *= rate["fast_multiplier"]
    if prompt_tokens and prompt_tokens > rate.get("long_prompt_over", float("inf")):
        usd *= rate["long_prompt_multiplier"]
    return usd


# ── 讀取 Claude Code 紀錄 ────────────────────────────────
def config_dirs(extra):
    if extra:
        dirs = extra
    elif os.environ.get("CLAUDE_CONFIG_DIR"):
        dirs = [d.strip() for d in os.environ["CLAUDE_CONFIG_DIR"].split(",") if d.strip()]
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
        dirs = [Path(xdg) / "claude", Path.home() / ".claude"]
    found = {(Path(d).expanduser() / "projects").resolve() for d in dirs}
    return sorted(p for p in found if p.is_dir())


def read_messages(roots):
    """每個 API 回應只留一筆：同一回應會依內容區塊寫成多行，續接對話也會複製舊紀錄。"""
    best, stats = {}, defaultdict(int)
    for root in roots:
        for path in sorted(root.rglob("*.jsonl"), key=str):
            stats["files"] += 1
            try:
                handle = open(path, encoding="utf-8", errors="replace")
            except OSError:
                stats["unreadable_files"] += 1
                continue
            with handle:
                for line in handle:
                    if '"usage"' not in line:
                        continue
                    try:
                        rec = json.loads(line)
                        msg = rec["message"]
                        usage, model = msg["usage"], msg["model"]
                        when = datetime.fromisoformat(rec["timestamp"].replace("Z", "+00:00"))
                        output = usage.get("output_tokens") or 0
                    except (ValueError, KeyError, TypeError, AttributeError):
                        stats["skipped_lines"] += 1  # 工具輸出等剛好含 "usage" 字樣的行
                        continue
                    if model == "<synthetic>":  # Claude Code 自己產生的訊息，沒有呼叫 API
                        continue
                    stats["records"] += 1
                    key = (msg.get("id"), rec.get("requestId")) if msg.get("id") else rec.get("uuid")
                    if key not in best or output > (best[key][2].get("output_tokens") or 0):
                        best[key] = (when, model, usage)
    stats["responses"] = len(best)
    return list(best.values()), stats


def empty_row():
    return {**dict.fromkeys(ROW_KEYS, 0), "cost": 0.0, "unpriced": False}


def aggregate(messages, pricing):
    """回傳 {日期: {模型: 用量}} 與 {日期: 金額}；當日金額逐筆累加，尾數才會與 ccusage 一致。"""
    days, day_cost = defaultdict(lambda: defaultdict(empty_row)), defaultdict(float)
    for when, model, usage in messages:
        detail = usage.get("cache_creation") or {}
        write_1h = detail.get("ephemeral_1h_input_tokens") or 0
        write_5m = detail.get("ephemeral_5m_input_tokens") or 0
        one = {
            "inputTokens": usage.get("input_tokens") or 0,
            "outputTokens": usage.get("output_tokens") or 0,
            "cacheCreationTokens": max(usage.get("cache_creation_input_tokens") or 0, write_1h + write_5m),
            "cacheReadTokens": usage.get("cache_read_input_tokens") or 0,
            "cacheCreation1hTokens": write_1h,
        }
        if usage.get("speed") == "fast":
            model += "-fast"
        prompt = one["inputTokens"] + one["cacheCreationTokens"] + one["cacheReadTokens"]
        usd = cost_of(model, one, pricing, prompt)
        date = when.astimezone().date().isoformat()  # 依本機時區分日
        row = days[date][model]
        for k in ROW_KEYS:
            row[k] += one[k]
        row["cost"] += usd or 0.0
        day_cost[date] += usd or 0.0
        row["unpriced"] |= usd is None
    return days, day_cost


# ── 用量檔（架構與 ccusage claude daily --json 相同）─────────────
def row_tokens(row):
    return sum(row[k] for k in TOKEN_KEYS)


def day_tokens(models):
    return sum(row_tokens(r) for r in models.values())


def to_json(days, day_cost):
    """days[日期] 的模型順序就是 modelsUsed 的順序；modelBreakdowns 依金額由大到小。"""
    daily, grand, unpriced = [], empty_row(), set()
    for date in sorted(days):
        total, rows = empty_row(), []
        for model, r in sorted(days[date].items(), key=lambda kv: -kv[1]["cost"]):
            item = {"modelName": model, **{k: r[k] for k in ROW_KEYS}, "cost": r["cost"]}
            if r["unpriced"]:
                item["missingPricing"] = True
                unpriced.add(model)
            rows.append(item)
            for k in ROW_KEYS + ("cost",):
                total[k] += r[k]
        total["cost"] = day_cost.get(date, total["cost"])
        for k in ROW_KEYS + ("cost",):
            grand[k] += total[k]
        daily.append({"date": date, **{k: total[k] for k in TOKEN_KEYS}, "totalTokens": row_tokens(total),
                      "totalCost": total["cost"], "modelsUsed": list(days[date]), "modelBreakdowns": rows})
    totals = {**{k: grand[k] for k in TOKEN_KEYS}, "totalTokens": row_tokens(grand), "totalCost": grand["cost"]}
    if unpriced:
        totals["unpricedModels"] = sorted(unpriced)
    return json.dumps({"daily": daily, "totals": totals}, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def load_usage(path, pricing):
    """讀用量檔（本腳本或 ccusage 產生的都可以）；缺價格的列用目前的價格表補算。"""
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    days = defaultdict(dict)
    for day in data["daily"]:
        used = day.get("modelsUsed", [])
        for m in sorted(day["modelBreakdowns"], key=lambda m: used.index(m["modelName"]) if m["modelName"] in used else 99):
            row = {k: m.get(k, 0) for k in ROW_KEYS}
            row["cost"], row["unpriced"] = m.get("cost", 0.0), bool(m.get("missingPricing"))
            if row["unpriced"]:
                usd = cost_of(m["modelName"], row, pricing)
                if usd is not None:
                    row["cost"], row["unpriced"] = usd, False
            days[day["date"]][m["modelName"]] = row
    return days


def write_atomic(path, text):
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)


def print_summary(days, title):
    per = defaultdict(empty_row)
    for models in days.values():
        for model, r in models.items():
            for k in ROW_KEYS + ("cost",):
                per[model][k] += r[k]
            per[model]["unpriced"] |= r["unpriced"]
    span = f"{min(days)} ~ {max(days)}，{len(days)} 天" if days else "沒有資料"
    print(f"\n{title}（{span}）")
    print(f"{'model':<26}{'input':>12}{'output':>13}{'cache write':>14}{'cache read':>16}{'US$':>11}")
    for model, r in sorted(per.items(), key=lambda kv: -kv[1]["cost"]):
        note = "  ※ 缺價格，金額偏低" if r["unpriced"] else ""
        print(f"{model:<26}{r['inputTokens']:>12,}{r['outputTokens']:>13,}{r['cacheCreationTokens']:>14,}"
              f"{r['cacheReadTokens']:>16,}{r['cost']:>11,.2f}{note}")
    print(f"合計 {sum(map(row_tokens, per.values())):,} tokens，US${sum(r['cost'] for r in per.values()):,.2f}")


# ── 指令 ────────────────────────────────────────────────
def environment():
    system = platform.system()
    if system == "Linux" and "microsoft" in platform.release().lower():
        return "wsl"
    return {"Windows": "win", "Darwin": "mac"}.get(system, "linux")


def get_account(args):
    """帳號取自 --account（會記住），否則用上次記住的。"""
    if args.account:
        account = args.account.split("@")[0].strip().lower()
        if not re.fullmatch(r"[a-z0-9._-]+", account):
            sys.exit(f"帳號格式不正確：{args.account}")
        write_atomic(LOCAL_CONFIG, json.dumps({"account": account}, ensure_ascii=False) + "\n")
        return account
    try:
        return json.loads(LOCAL_CONFIG.read_text(encoding="utf-8-sig"))["account"]
    except (OSError, ValueError, KeyError):
        sys.exit("第一次執行請加 --account <帳號>（公司 email 的 @ 前面那段），之後會記住")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def append_log(base, lines):
    log = Path(base) / "run_log.md"
    old = log.read_text(encoding="utf-8-sig") if log.exists() else (
        "# C1-claude-code-usage 執行紀錄\n\n最新的在最下面。\n")
    now = datetime.now().astimezone().isoformat(sep=" ", timespec="seconds")
    write_atomic(log, f"{old}\n## {now}\n\n" + "\n".join(lines) + "\n")
    print(f"執行紀錄 {log}")


def all_file(base, account):
    """累積檔的位置：<帳號>-<環境>-history.json，直接放在 output/ 底下。"""
    return Path(base) / f"{account}-{environment()}-history.json"


def merge_larger(old, new):
    """把 new 併入 old（就地修改），以「日期＋模型」為單位；token 數變少時保留舊值。回傳各動作筆數。"""
    count = {"新增": 0, "更新": 0, "不變": 0, "保留": 0}
    seen = set()
    for date, models in new.items():
        for model, row in models.items():
            seen.add((date, model))
            before = old.get(date, {}).get(model)
            if before is None:
                count["新增"] += 1
            elif row_tokens(row) < row_tokens(before):
                count["保留"] += 1
                continue
            else:
                same = all(row[k] == before[k] for k in ROW_KEYS) and abs(row["cost"] - before["cost"]) <= 1e-6
                count["不變" if same else "更新"] += 1
            old.setdefault(date, {})[model] = row
    count["保留"] += sum((d, m) not in seen for d in old for m in old[d])
    return count


def load_all(path, name, pricing):
    """讀累積檔；還沒有累積檔時，用既有的每日用量檔建立。"""
    if path.exists():
        try:
            return load_usage(path, pricing)
        except (ValueError, KeyError, TypeError) as err:
            sys.exit(f"累積檔無法讀取，為避免遺失舊資料，沒有寫入任何檔案：{path}（{err!r}）")
    history = {}
    for old in sorted(path.parent.glob(f"C1_*/{name}")):
        merge_larger(history, load_usage(old, pricing))
    return history


# ── 與公司 skill 比對 ─────────────────────────────────────
def shape(node, prefix=""):
    """JSON 的欄位路徑集合；缺價格時才會出現的欄位不列入比較。"""
    if isinstance(node, list):
        return set().union(*(shape(v, prefix + "[]") for v in node)) if node else set()
    if isinstance(node, dict):
        return set().union(*({f"{prefix}.{k}"} | shape(v, f"{prefix}.{k}") for k, v in node.items()
                             if k not in ("missingPricing", "unpricedModels")))
    return set()


def diff_rows(a, b, until=None, since=None):
    """回傳（比對列數, 不同的列），一列是一個日期×模型。"""
    keys = sorted({(d, m) for x in (a, b) for d in x for m in x[d]
                   if (not until or d <= until) and (not since or d >= since)})
    bad = []
    for d, m in keys:
        ra, rb = a.get(d, {}).get(m) or empty_row(), b.get(d, {}).get(m) or empty_row()
        if any(ra[k] != rb[k] for k in ROW_KEYS) or abs(ra["cost"] - rb["cost"]) > 1e-6:
            bad.append((d, m, ra, rb))
    return len(keys), bad


def check_company(account, out, days, pricing, company_skill):
    """比對公司 skill 的設定與它的產出檔，回傳寫進執行紀錄的文字。只讀取，不執行公司 skill。"""
    if not company_skill:
        return ["- 公司 skill：未比對（.env 沒有設定 COMPANY_SKILL，使用者已確認略過）"]
    env, lines = environment(), []
    plugins = Path(os.environ.get("CLAUDE_CONFIG_DIR", "").split(",")[0] or Path.home() / ".claude") / "plugins"
    found = [p for p in plugins.rglob("SKILL.md") if p.parent.name == company_skill] if plugins.is_dir() else []
    if found:
        skill = max(found, key=lambda p: p.stat().st_mtime)
        text = skill.read_text(encoding="utf-8-sig")
        versions = sorted(set(re.findall(r"ccusage@(\d[\w.]*)", text)))
        checks = [
            (f"ccusage 版本 {'、'.join(versions) or '未寫明'}（本 skill 依 {COMPANY_CCUSAGE} 驗證）", versions == [COMPANY_CCUSAGE]),
            ("指令 `claude daily --json`，不加 `--since`", "claude daily --json" in text),
            (f"檔名 `<帳號>-{env}.json`", f"<帳號>-{env}.json" in text),
            ("產出資料夾 `~/claude-usage-report`", "$HOME/claude-usage-report" in text),
        ]
        lines.append(f"- 公司 skill 設定：已比對，{'全部相符' if all(ok for _, ok in checks) else '**有不符，請檢查**'}")
        lines.append(f"  - 位置：`{skill}`（sha256 `{sha256(skill)[:12]}…`）")
        lines += [f"  - {'✓ 相符' if ok else '✗ 不符'}：{label}" for label, ok in checks]
    else:
        lines.append(f"- 公司 skill 設定：未比對（這台電腦沒有安裝 {company_skill}）")

    company = Path.home() / "claude-usage-report" / f"{account}-{env}.json"
    if not company.exists():
        return lines + [f"- 公司 skill 產出檔：未比對（找不到 `{company}`）"]
    try:
        theirs = load_usage(company, pricing)
        same_shape = shape(json.loads(company.read_text(encoding="utf-8-sig"))) == shape(json.loads(out.read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError) as err:
        return lines + [f"- 公司 skill 產出檔：無法比對，`{company}` 不是有效的用量檔（{err!r}）"]
    made = datetime.fromtimestamp(company.stat().st_mtime)
    until = (made.date() - timedelta(days=1)).isoformat()
    total, bad = diff_rows(days, theirs, until=until)
    _, later = diff_rows(days, theirs, since=made.date().isoformat())
    ok = same_shape and not bad
    lines.append(f"- 公司 skill 產出檔：已比對，{'相符' if ok else '**有不符，請檢查**'}")
    lines.append(f"  - 位置：`{company}`（{made:%Y-%m-%d %H:%M:%S} 修改）")
    lines.append(f"  - {'✓ 相同' if same_shape else '✗ 不同'}：JSON 架構")
    lines.append(f"  - {'✓ 相同' if not bad else '✗ 不同'}：到 {until} 為止 {total} 列（日期×模型），{len(bad)} 列不同"
                 + (f"（{'、'.join(sorted({d for d, *_ in bad}))}）" if bad else ""))
    if later:
        lines.append(f"  - {made:%Y-%m-%d} 起有 {len(later)} 列不同：公司檔案產生後仍有新用量，屬正常")
    return lines


def cmd_scan(args):
    pricing, account = load_pricing(args.pricing), get_account(args)
    company_skill = get_company_skill()
    roots = config_dirs(args.config_dir)
    if not roots:
        sys.exit("找不到 Claude Code 紀錄（.claude/projects），沒有產生檔案")
    messages, stats = read_messages(roots)
    days, day_cost = aggregate(messages, pricing)
    if not days:
        sys.exit("紀錄裡沒有用量，沒有產生檔案")
    out = Path(args.dir) / f"C1_{datetime.now():%Y%m%d}" / f"{account}-{environment()}.json"
    total_file = all_file(args.dir, account)
    history = load_all(total_file, out.name, pricing)  # 先讀完再寫入，累積檔壞掉時不會動到任何檔案
    merged = merge_larger(history, days)
    out.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if out.exists():
        # 同一天重跑會覆寫：先把前一次的產出存成帶時戳的舊檔，時戳取前一次的產出時間
        ts = datetime.fromtimestamp(out.stat().st_mtime).strftime("%Y%m%d_%H%M%S")
        backup = out.with_name(f"{out.stem}_{ts}{out.suffix}")
        os.replace(out, backup)
    write_atomic(out, to_json(days, day_cost))
    write_atomic(total_file, to_json(history, {}))
    company = check_company(account, out, days, pricing, company_skill)
    source = f"{stats['files']} 個 .jsonl，{stats['records']:,} 筆用量紀錄，去重後 {stats['responses']:,} 個回應"
    if stats["unreadable_files"]:
        source += f"；**{stats['unreadable_files']} 個檔案無法讀取**"
    log = [f"- 資料來源：{'、'.join(f'`{r}`' for r in roots)}", f"  - {source}",
           f"  - 期間 {min(days)} ~ {max(days)}，{len(days)} 天有使用"]
    log.append(f"- 價格表：`{Path(args.pricing).resolve()}`（sha256 `{sha256(args.pricing)[:12]}…`）")
    log.append(f"- 產出檔案：`{out.resolve()}`（sha256 `{sha256(out)[:12]}…`）")
    if backup:
        log.append(f"  - 同一天重跑，前一次的產出留存為 `{backup.name}`")
    log.append(f"  - {sum(map(day_tokens, days.values())):,} tokens，US${sum(r['cost'] for m in days.values() for r in m.values()):,.2f}")
    merged_text = "、".join(f"{k} {v}" for k, v in merged.items())
    log.append(f"- 累積檔：`{total_file.resolve()}`（sha256 `{sha256(total_file)[:12]}…`）")
    log.append(f"  - 期間 {min(history)} ~ {max(history)}，{len(history)} 天；{merged_text}（日期×模型）")
    history_text = f"{sum(map(day_tokens, history.values())):,} tokens，US${sum(r['cost'] for m in history.values() for r in m.values()):,.2f}"
    log.append(f"  - {history_text}")
    print(f"讀取 {stats['files']} 個紀錄檔：{stats['records']:,} 筆，去重後 {stats['responses']:,} 個回應")
    if stats["unreadable_files"]:
        print(f"※ {stats['unreadable_files']} 個檔案無法讀取，結果可能偏低")
    if backup:
        print(f"同一天重跑，前一次的產出留存為 {backup}")
    print_summary(days, out.stem)
    print(f"已寫入 {out}")
    print(f"已寫入 {total_file}（累積檔，{len(history)} 天，{history_text}；{merged_text}）")
    print("\n".join(line for line in company if line.startswith("- ")))
    append_log(args.dir, log + company)


def cmd_compare(args):
    pricing = load_pricing(args.pricing)
    total, bad = diff_rows(load_usage(args.a, pricing), load_usage(args.b, pricing), until=args.until)
    for d, m, ra, rb in bad:
        print(f"{d} {m}: {row_tokens(ra):,} / ${ra['cost']:.4f}  vs  {row_tokens(rb):,} / ${rb['cost']:.4f}")
    print(f"比對 {total} 列（日期×模型），{len(bad)} 列不同")
    sys.exit(1 if bad else 0)


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, func in (("scan", cmd_scan), ("compare", cmd_compare)):
        p = sub.add_parser(name)
        p.set_defaults(func=func)
        p.add_argument("--pricing", default=PRICING_FILE, help="價格表（預設 references/pricing.json）")
        if name == "compare":
            p.add_argument("a")
            p.add_argument("b")
            p.add_argument("--until", help="只比到這一天（YYYY-MM-DD）；今天的用量還在增加，通常比到昨天")
            continue
        p.add_argument("--dir", default=DEFAULT_DIR, help="放 C1_<yyyymmdd>、累積檔與 run_log.md 的資料夾（預設 output/）")
        p.add_argument("--account", help="帳號（公司 email 的 @ 前面那段）；第一次必填，之後會記住")
        p.add_argument("--config-dir", action="append", help="Claude 設定資料夾，可重複（預設自動尋找）")
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
