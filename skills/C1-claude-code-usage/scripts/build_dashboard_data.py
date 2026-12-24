#!/usr/bin/env python3
"""把 scan_usage.py 的累積檔（<帳號>-<環境>-history.json），轉成 dashboard/ 要讀的 JSON（usage_rows.json、source_files.json）。

每次都依累積檔完整重建；歷史由累積檔保留。
只讀本機檔案，不連網；只用 Python 標準函式庫（3.9 以上）。

  python scripts/build_dashboard_data.py
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scan_usage import (  # noqa: E402
    all_file, environment, load_pricing, load_usage, row_tokens,
    write_atomic, PRICING_FILE,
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


def find_all_file(out_dir, account):
    """scan 產出的累積檔。"""
    found = all_file(out_dir, account)
    if not found.exists():
        sys.exit(f"找不到累積檔 {found}：請先執行 python scripts/scan_usage.py scan")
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
    own_file = find_all_file(args.dir, account)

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
    for name, data, note in (
        ("usage_rows.json", {"rows": rows}, f"{len(rows)} 列，{min(days)} ~ {max(days)}，{len(days)} 天" if days else "沒有資料"),
        ("source_files.json", {"rows": sources}, f"{len(sources)} 筆來源"),
        ("pricing.json", {"rows": pricing_rows, "unit": pricing_source}, f"{len(pricing_rows)} 個模型費率"),
    ):
        write_atomic(out_dir / name, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        print(f"已寫入 {out_dir / name}（{note}）")
    print(f"接著可用：cd {DASHBOARD_DIR} && python -m http.server 8787，再開 http://localhost:8787/")


if __name__ == "__main__":
    main()
