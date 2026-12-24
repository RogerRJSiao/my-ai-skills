---
name: claude-code-usage
description: 統計這台電腦的 Claude Code token 用量與 API 牌價換算金額，產出與公司內部用量回報 skill 相同架構的 JSON，並留下執行紀錄。純本機執行，不連網、不上傳。當使用者要「看 Claude Code 用了多少 token／多少錢」「列出各模型用量」「更新模型價格重算」「比對公司用量檔」時使用。不處理 claude.ai 網頁版用量，也不能換算方案的每週 % 額度。
---

# Claude Code 用量統計

```
python scripts/scan_usage.py scan
```

只用 Python 標準函式庫（3.9 以上），不需要 `.venv`。

| 指令 | 用途 |
|---|---|
| `scan` | 統計這台電腦，寫出用量檔與執行紀錄 |
| `compare A B [--until YYYY-MM-DD]` | 逐日逐模型比對兩個用量檔；有差異時結束代碼為 1 |

第一次執行要加 `--account <帳號>`（公司 email 的 @ 前面那段，不知道就問使用者），之後會記在 `scripts/local_config.json`。
其他參數見 `python scripts/scan_usage.py <指令> --help`。

要比對公司內部用量回報 skill 時，需要先複製 `.env.example` 為 `.env`（不進版控），填入 `COMPANY_SKILL=<公司內部用量回報 skill 的名稱>`。沒有 `.env` 或沒填也能跑 `scan`，但執行時會先跳出確認訊息，問是否要在不比對公司 skill 的情況下繼續。

| 產出（在 `output/`） | 內容 |
|---|---|
| `C1_<yyyymmdd>/<帳號>-<win\|wsl\|mac\|linux>.json` | 每日用量檔，只統計當下讀得到的本機紀錄；同一天重跑會覆蓋，前一次的產出會先依它原本的產出時間留存成 `<帳號>-<環境>_yyyymmdd_hhMMss.json` |
| `<帳號>-<環境>-history.json` | 累積檔，架構同用量檔，供儀表板使用。每次 `scan` 以日期＋模型併入：新的加入、token 相同或變多就更新、變少則保留舊值。不要刪除，歷史只由這份檔案保留 |
| `run_log.md` | 執行紀錄，每次執行往下加一段 |

## 儀表板（本機網頁）

```
python scripts/build_dashboard_data.py
cd dashboard && python -m http.server 8787
```

`build_dashboard_data.py` 讀 `scan` 產出的累積檔 `output/<帳號>-<環境>-history.json`（若有，也會一併列出 `~/claude-usage-report` 的公司 skill 產出檔），寫出 `dashboard/data/usage_rows.json`、`dashboard/data/source_files.json`、`dashboard/data/pricing.json`（只含資料出現過的模型費率，給頁面最下方「Token 類型說明與計價」顯示用）。三個檔案每次都依累積檔完整重建。接著用 `python -m http.server` 在 `dashboard/` 資料夾開一個本機伺服器，瀏覽器開 `http://localhost:8787/` 看「Claude Code 每日用量」折線圖、「每週模型 Token 用量占比與增加量」、「模型用量與金額明細」。**不要直接雙擊 `dashboard/index.html`**：瀏覽器會擋 `file://` 底下的 fetch，頁面讀不到資料。純本機，不連網、不上傳；`dashboard/data/` 內容含帳號與本機路徑，已列入 `.gitignore`。

## 流程

1. 先嘗試重新產出公司內部用量回報 skill（`.env` 的 `COMPANY_SKILL`）的用量檔：只執行它「產出 JSON」的步驟（確認帳號、判斷環境、建立輸出資料夾、確認 Node.js、下載 ccusage、輸出 `<帳號>-<環境>.json`、檢查檔案），**不要**做它「交給 IT」的上傳或寄信步驟。
   - 這台沒裝該 skill、沒有 Node.js、或 npm 連不上時：停下來，照實告訴使用者原因，問要不要在沒有重新產出公司檔案的情況下繼續跑 `scan`。
2. 執行 `scan`，回報期間、各模型 token 與金額、合計（每日用量檔），以及累積檔的合計。
3. 看輸出的兩行「公司 skill」比對結果，把結論告訴使用者。
4. 出現以下訊息時：

| 訊息 | 處理 |
|---|---|
| `※ 缺價格` | 新模型不在 `references/pricing.json`。向使用者確認官方價格後補上再重跑，不要猜價格 |
| `公司 skill 設定…有不符` | 公司 skill 改版了。看 `run_log.md` 是哪一項，告訴使用者，確認後再調整本 skill |
| `公司 skill 產出檔…有不符` | 看 `run_log.md` 列出的日期。公司檔案若有缺價格、或舊紀錄已被清掉，都可能造成差異 |
| `未比對` | 這台沒有安裝公司 skill，或還沒產生過公司檔案，照實說明即可 |
| 累積檔 `保留 N`（N 大於 0） | 正常。本機舊紀錄已被清掉，累積檔保留先前存下的數字，所以合計會比每日用量檔高 |
| `累積檔無法讀取` | 停下來告訴使用者，不要刪除或覆寫該檔。可從備份還原；沒有備份時，把它改名後重跑，會用既有的每日用量檔重建 |

## 執行公司 skill 的限制

重新產出公司 skill 的用量檔，或額外做位元組級比對測試時：
- 絕對不可以把任何檔案或資料（用量檔、run_log、本機路徑等）傳到其他電腦或上傳到任何網路服務；公司 skill 本身若有連網/上傳行為（如交給 IT 的步驟），一律不要觸發。
- 只能照它「產出用量檔」的步驟執行，不要修改公司 skill 本身的檔案。
- 比對過程與結果留在本機的 `run_log.md`。

## 規則

- 用量檔的 JSON 架構必須與公司 skill 相同，不要加欄位；其他資訊一律寫進 `run_log.md`。
- 只能照公司 skill「產出用量檔」的步驟執行它，不做它的上傳/寄信步驟，也不修改它的檔案。
- 金額是 API 牌價換算，不是實際帳單；回報時要說明。
- 不要自行上傳或寄出用量檔，由使用者決定。`run_log.md` 含本機路徑，不要一起交出去。
- 不論是本 skill 或公司 skill，任何測試、比對或執行都不可以把資料傳到其他電腦或上傳到網路。
