#!/usr/bin/env python3
"""把 scan_usage.py 的產出，轉成 dashboard/ 要讀的 JSON（usage_rows.json、source_files.json）。

只讀本機檔案，不連網；只用 Python 標準函式庫（3.9 以上）。

  python scripts/build_dashboard_data.py
"""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scan_usage import (  # noqa: E402
    ROW_KEYS, TOKEN_KEYS, environment, load_pricing, load_usage, previous_file, row_tokens,
    PRICING_FILE,
)

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = SKILL_DIR / "output"
DASHBOARD_DIR = SKILL_DIR / "dashboard"
LOCAL_CONFIG = Path(__file__).resolve().parent / "local_config.json"


def get_account():
    try:
        return json.loads(LOCAL_CONFIG.read_text(encoding="utf-8-sig"))["account"]
    except (OSError, ValueError, KeyError):
        sys.exit("找不到帳號：請先執行過一次 scan_usage.py scan --account <帳號>")


def latest_own_file(out_dir, account, env):
    """本 skill 最新一次 scan 的產出檔（排除帶時戳的備份檔）。"""
    found = previous_file(out_dir, f"{account}-{env}.json")
    if not found:
        sys.exit(f"找不到用量檔：請先執行過 python scripts/scan_usage.py scan（{out_dir}）")
    return found


def to_rows(days):
    """days[日期][模型] = row → 攤平成 [{date, model, ...tokens, cost}]。"""
    rows = []
    for date in sorted(days):
        for model, r in days[date].items():
            rows.append({
                "date": date,
                "model": model,
                "inputTokens": r["inputTokens"],
                "outputTokens": r["outputTokens"],
                "cacheCreationTokens": r["cacheCreationTokens"],
                "cacheReadTokens": r["cacheReadTokens"],
                "totalTokens": row_tokens(r),
                "cost": r["cost"],
            })
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default=DEFAULT_OUT_DIR, help="scan_usage.py 的輸出資料夾（預設 output/）")
    ap.add_argument("--pricing", default=PRICING_FILE, help="價格表（預設 references/pricing.json）")
    ap.add_argument("--out", default=DASHBOARD_DIR / "data", help="寫出 JSON 的資料夾（預設 dashboard/data/）")
    args = ap.parse_args()

    pricing = load_pricing(args.pricing)
    pricing_source = json.loads(Path(args.pricing).read_text(encoding="utf-8-sig")).get("_source", "")
    account = get_account()
    env = environment()
    own_file = latest_own_file(Path(args.dir), account, env)

    days = load_usage(own_file, pricing)
    rows = to_rows(days)

    models_used = sorted({r["model"] for r in rows})
    pricing_rows = [
        {"model": m, **pricing[m]}
        for m in models_used
        if m in pricing
    ]

    sources = [{
        "label": "C1 skill 本機掃描",
        "purpose": "用量資料（token 數、金額）",
        "path": str(own_file.resolve()),
        "modifiedAt": datetime.fromtimestamp(own_file.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
    }]
    company_file = Path.home() / "claude-usage-report" / f"{account}-{env}.json"
    if company_file.exists():
        sources.append({
            "label": "公司 skill（ccusage）重新產出",
            "purpose": "用量資料（token 數、金額）",
            "path": str(company_file.resolve()),
            "modifiedAt": datetime.fromtimestamp(company_file.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
        })
    pricing_path = Path(args.pricing)
    sources.append({
        "label": "計價檔案",
        "purpose": "各模型 API 牌價（換算金額用）",
        "path": str(pricing_path.resolve()),
        "modifiedAt": datetime.fromtimestamp(pricing_path.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
    })

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "usage_rows.json").write_text(
        json.dumps({"rows": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "source_files.json").write_text(
        json.dumps({"rows": sources}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "pricing.json").write_text(
        json.dumps({"rows": pricing_rows, "unit": pricing_source}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")

    span = f"{min(days)} ~ {max(days)}，{len(days)} 天" if days else "沒有資料"
    print(f"已寫入 {out_dir / 'usage_rows.json'}（{len(rows)} 列，{span}）")
    print(f"已寫入 {out_dir / 'source_files.json'}（{len(sources)} 筆來源）")
    print(f"已寫入 {out_dir / 'pricing.json'}（{len(pricing_rows)} 個模型費率）")
    print(f"接著可用：cd {DASHBOARD_DIR} && python -m http.server 8787，再開 http://localhost:8787/")


if __name__ == "__main__":
    main()
