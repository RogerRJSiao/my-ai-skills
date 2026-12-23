# C1-claude-code-usage

統計這台電腦的 Claude Code token 用量與換算金額。純本機執行，不連網、不上傳。
產出的 JSON 與公司內部的用量回報 skill（ccusage 20.1.3）架構相同。

## 環境建置

需要 Python 3.9 以上，只用標準函式庫，不必建 `.venv`，也不需要 Node.js 或 ccusage。

## 用法

```powershell
cd skills/C1-claude-code-usage

# 第一次執行：設定帳號（公司 email 的 @ 前面那段），之後會記住
python scripts/scan_usage.py scan --account <帳號>

# 之後
python scripts/scan_usage.py scan
```

要和公司內部用量回報 skill 比對，先複製 `.env.example` 為 `.env`（不進版控），把 `COMPANY_SKILL` 填成該 skill 的名稱。
沒有 `.env` 或沒填寫也能執行，但 `scan` 開頭會先顯示提醒，詢問是否在不比對公司 skill 的情況下繼續。

```
output/
├─ run_log.md              ← 執行紀錄，每次執行往下加一段
└─ C1_20261223/
   └─ <帳號>-win.json      ← 用量檔（從最早的紀錄累計到當天），同一天重跑會覆蓋
```

同一天重跑時，前一次的產出不會消失：會先依它原本的產出時間，留存成 `<帳號>-win_yyyymmdd_hhMMss.json` 再寫入新檔。

用量檔只有日期、模型、token 數與金額，不含對話、專案名稱、路徑或電腦名稱。

## 執行紀錄

`output/run_log.md` 每次記錄：

- **資料來源**：讀取的資料夾、檔案數、去重前後筆數、期間、沿用舊檔的日期
- **價格表與產出檔案**的位置與 sha256；同一天重跑時，留存的舊檔檔名
- **公司 skill 設定**是否比對過：ccusage 版本、指令、檔名格式、產出資料夾，以及 SKILL.md 的位置
- **公司 skill 產出檔**（`~/claude-usage-report/<帳號>-<環境>.json`）是否比對過：JSON 架構，以及到該檔產生前一天為止的逐日數字

找不到公司 skill 或它的產出檔時，會記為「未比對」。紀錄含本機路徑，不要連同用量檔一起交出去。

## 資料來源與計算方式

資料來源是 `<Claude 設定資料夾>/projects/**/*.jsonl`（含 subagent）。設定資料夾依序取：
`--config-dir` → 環境變數 `CLAUDE_CONFIG_DIR` → `~/.config/claude` 與 `~/.claude`。

1. 只取有 `message.usage` 的紀錄，跳過 `<synthetic>`（Claude Code 自己產生，沒有呼叫 API）。
2. 以「`message.id`＋`requestId`」去重。同一個回應會寫成多行，不去重會多算將近一倍。
3. 依本機時區分日，再依模型加總。
4. 金額（單價為每百萬 token）：

```
( 輸入×輸入價 + 輸出×輸出價
  + 5 分鐘快取寫入×5m 價 + 1 小時快取寫入×1h 價
  + 快取讀取×讀取價 ) ÷ 1,000,000
```

fast 模式另列為 `<模型>-fast` 並乘上倍率；Haiku 5.5 單次提示超過 10 萬 token 時套用較高費率。

## 更新價格

修改 `references/pricing.json` 後重跑 `scan`。價格表沒有的模型仍會計入 token，金額列為 0 並標示「缺價格」。

## 驗證

2026-12-23 與 ccusage 20.1.3（`claude daily --json --offline`）同時執行，輸出的 JSON **逐位元組相同**，
補上 Opus 5.6 價格與缺價格兩種情況都測過。只涵蓋 Opus 5.5、Opus 5.6、Sonnet 5 的標準速度；
fast 模式、Haiku 長提示與其他模型的價格沒有實際紀錄可驗證。

公司 skill 的原始指令沒有補價格；ccusage 不認得的模型，公司檔案會是 0 元，與本 skill 的金額不同。

Claude Code 改版後可用 `compare` 再比對一次：

```powershell
python scripts/scan_usage.py compare output/C1_<yyyymmdd>/<帳號>-win.json <ccusage 輸出>.json --until 2026-12-22
```

### 實際畫面

在 Claude Code 對話中請 Claude 依流程重新執行公司 skill 產出用量檔，再跑 `scan` 比對兩邊差異，並說明原因（此例為本機紀錄被清掉造成的已知差異）：

![Claude Code 對話中重新產出公司用量檔、跑 scan 比對，並列出差異原因與各模型用量](images/claude_code_usage_01.PNG)

## 限制

- 金額是 Anthropic API 牌價換算，不是實際帳單；不含網頁搜尋等另計的費用。
- 只涵蓋這台電腦的 Claude Code，不含其他電腦、claude.ai 網頁與手機，也不能換算每週 % 額度。
- 本機紀錄可能被清掉，建議定期執行 `scan`。會沿用上一份用量檔裡已被清掉的日期（`--fresh` 可關閉），所以至少要留著最新的一份。

計算規則參考 [ccusage](https://github.com/ccusage/ccusage)（MIT 授權）的輸出結果推得，腳本為獨立撰寫，未使用其程式碼。
