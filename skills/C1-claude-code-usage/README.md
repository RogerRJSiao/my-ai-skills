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
├─ <帳號>-win-history.json ← 累積檔，每次執行都併入最新統計；儀表板讀這一份
└─ C1_20261223/
   └─ <帳號>-win.json      ← 每日用量檔（只統計當下讀得到的本機紀錄），同一天重跑會覆蓋
```

累積檔的 JSON 架構與每日用量檔相同，以「日期＋模型」合併：新的列加入，token 數相同或變多就更新，變少（本機紀錄被清掉）則保留舊值。
每日用量檔不沿用舊資料，歷史只由累積檔保留。第一次產出時，會先併入 `output/C1_*/` 既有的每日用量檔；累積檔壞掉時 `scan` 會停下來，不覆寫任何檔案。

同一天重跑時，前一次的產出不會消失：會先依它原本的產出時間，留存成 `<帳號>-win_yyyymmdd_hhMMss.json` 再寫入新檔。

用量檔只有日期、模型、token 數與金額，不含對話、專案名稱、路徑或電腦名稱。

## 執行紀錄

`output/run_log.md` 每次記錄：

- **資料來源**：讀取的資料夾、檔案數、去重前後筆數、期間
- **累積檔**：位置與 sha256、期間、合計，以及這次新增、更新、不變、保留的筆數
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

## 儀表板（本機網頁）

```powershell
python scripts/build_dashboard_data.py
cd dashboard
python -m http.server 8787
```

開瀏覽器到 `http://localhost:8787/`，可看「Claude Code 每日用量」折線圖（依模型分色、可切換金額/Tokens）、最新 4 完整週的「每週模型 Token 用量占比與增加量」（含週對週 WoW）、可排序與篩選的「模型用量與金額明細」。

- `build_dashboard_data.py` 讀 `scan` 產出的累積檔 `output/<帳號>-<環境>-history.json`，寫到 `dashboard/data/usage_rows.json`、`dashboard/data/source_files.json`、`dashboard/data/pricing.json`；每次重跑 `scan` 後要重跑這支腳本，網頁才會看到新資料。
- 三個檔案每次都依累積檔完整重建，刪掉也能重新產生；歷史由累積檔保留。
- 純靜態頁面＋本機伺服器，不連網、不上傳。**不要直接雙擊 `dashboard/index.html`**——瀏覽器會擋 `file://` 底下的 fetch，頁面會讀不到資料，要用 `python -m http.server` 開。
- `python -m http.server` 是最簡易的靜態檔案伺服器，單純把 `dashboard/` 資料夾的檔案原封不動送給瀏覽器，沒有任何後端邏輯；真正的用量計算都在 `build_dashboard_data.py` 離線先算好、寫成 JSON，網頁只是用 `fetch()` 讀這些 JSON 再畫圖。
- `dashboard/data/` 內容含帳號與本機路徑，已列入 `.gitignore`，不會進版控。

**資料集**：執行產出的累積檔、計價檔，預計用於儀表板

![累積檔 rjsiao-win-history.json、dashboard/data 下的 usage_rows.json／source_files.json，以及 references/pricing.json](images/claude_code_usage_10.PNG)

### 實際執行畫面

#### 版面 1：用量累計卡片 + 每日用量折線圖
儀表板最上方是 3 張卡片，包括期間金額、期間使用量、有使用天數，緊接著試著折線圖，根據 AI 模型區分顏色，顯示每日的實際用量的換算費用。

![Claude Code 用量儀表板首頁，含期間金額、期間使用量、有使用天數與每日用量折線圖](images/claude_code_usage_11.PNG)

#### 版面 2：每週 Token 占比與增加量 + 模型用量明細
往下捲動儀表板頁面，可以先看到最新 4 週完整週各 AI 模型的用量比重，以及週對週 WoW 成長率；接著，會是一張列表，能依日期、年週、模型篩選的表格。

![每週模型 Token 用量占比與增加量的甜甜圈圖，以及模型用量與金額明細表格](images/claude_code_usage_12.PNG)

#### 版面 3：計算公式與資料來源
儀表板最下方的有「Token 類型說明與計價」，定義這個報表用到的輸入／輸出／快取建立／快取讀取四種 token，以及當前 AI 模型的 API 牌價。

![Token 類型說明與計價：四種 token 定義與各模型 API 牌價表](images/claude_code_usage_13.PNG)

#### 日期區間檢視，搭配「金額/Tokens」切換
「每日用量」能切換成「Tokens」檢視，並用選取日期如「最近 1 個月」(如圖 2026-12-24 查詢，區間是 2026-11-25 ~ 2026-12-24 )，此時折線圖改以 token 數、指定日期區間呈現，並同步更新下方的摘要文字。

![切換為 Tokens 檢視並篩選最近1個月的每日用量折線圖](images/claude_code_usage_14.PNG)

#### 日期區間檢視，搭配「單一模型」選取

在「模型用量與金額明細」，可用「使用模型」篩選單一模型 (如圖 claude-opus-5-6，2026 年 12 月下旬推出)，從下拉選單選出 AI 模型名稱之後，表格內與合計列資料顯示該 AI 模型的用量資料。

![依使用模型篩選後，只顯示單一模型明細與合計的表格](images/claude_code_usage_15.PNG)

## 流程圖

### 執行 skill：資料更新與 ETL

```mermaid
flowchart TD
    A["scan_usage.py scan"] --> B["讀取 Claude 設定資料夾下的\n projects/**/*.jsonl"]
    B --> C["只取有 message.usage 的紀錄\n 跳過 synthetic"]
    C --> D["以 message.id + requestId 去重"]
    D --> E["依本機時區分日\n 再依模型加總"]
    E --> F["套用 references/pricing.json\n 算出各日各模型金額"]
    F --> G["寫入 output/C1_&lt;日期&gt;/&lt;帳號&gt;-win.json"]
    F --> N["以日期＋模型併入累積檔\n output/&lt;帳號&gt;-win-history.json"]
    G --> H["output/run_log.md\n 追加本次執行紀錄"]

    I["build_dashboard_data.py"] --> J["讀累積檔\n output/&lt;帳號&gt;-win-history.json"]
    J --> K["dashboard/data/usage_rows.json"]
    J --> L["dashboard/data/source_files.json"]
    J --> M["dashboard/data/pricing.json"]
    N -.-> J
```

### 開啟網頁：「Claude Code 用量儀表板」的資料流

```mermaid
flowchart TD
    S["python -m http.server 8787\n（純靜態檔案伺服器）"] --> P["瀏覽器開啟 http://localhost:8787/\n 載入 dashboard/index.html"]
    P --> Q["頁面 JS 用 fetch() 向同一台伺服器要資料"]
    Q --> R1["data/usage_rows.json"]
    Q --> R2["data/source_files.json"]
    Q --> R3["data/pricing.json"]
    R1 --> T["瀏覽器端用 D3／JS\n 運算、篩選、排序、畫圖"]
    R2 --> T
    R3 --> T
    T --> U["渲染出 token 用量與計價資訊，包括每日用量折線圖、每週模型 Token 用量占比與增加量、模型用量與金額明細、有效使用日數"]
```

> 重跑 `scan` 或 `build_dashboard_data.py` 產生新資料後，瀏覽器可能還在用快取（cache）裡的舊 `index.html`／JSON，單純整理（F5）不一定會抓到新資料。要看到最新資料，請用**強制重新整理（hard refresh，Windows/Linux 按 `Ctrl+F5`、Mac 按 `Cmd+Shift+R`）**，讓瀏覽器略過快取、重新向伺服器要一次所有檔案。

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
- **Claude Code 會清理舊紀錄，這才是日期範圍的真正限制。** 本 skill 與公司 skill 都沒有設定日期區間，會統計讀得到的全部紀錄，但只讀得到還留在本機的部分。
  - 預設保留 30 天，由 `~/.claude/settings.json` 的 `cleanupPeriodDays` 決定；設定檔裡沒有這一項，就是用預設值。
  - 清理看的是紀錄檔最後更新的時間，不是每筆用量的日期，所以舊資料可能零散缺漏，不是從某一天整齊切斷。
  - 第一次執行 `scan` 之前就被清掉的用量，兩種 skill 都補不回來。
- 因此建議定期執行 `scan`，並保留累積檔 `<帳號>-<環境>-history.json`（不進版控，需自行備份）。每日用量檔會隨本機紀錄被清掉而變少，要看完整歷史請用累積檔。
- 累積檔裡本機紀錄已消失的資料，會保留當時算出的金額，改價格後重跑 `scan` 不會重算這些列。

計算規則參考 [ccusage](https://github.com/ccusage/ccusage)（MIT 授權）的輸出結果推得，腳本為獨立撰寫，未使用其程式碼。
