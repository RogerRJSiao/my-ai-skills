# 10-mail-read

讀取公司 Outlook 信箱中特定主旨的郵件（唯讀）。1 字頭（10–19）的 skill 都是電郵處理，草稿、文案等 skill 需要讀信時呼叫這個。

| 順序 | 來源 | 說明 |
|---|---|---|
| 1 | 本機 Outlook（`scripts/read_mail.py`，COM） | 這台電腦有 Outlook 桌面版時用 |
| 2 | Microsoft 365 連接器（`outlook_email_search`） | 腳本不能用時，由 Claude 在對話中呼叫；需先在 claude.ai 設定 → Connectors 連接 |

## 需求

- Windows + **傳統版** Outlook 桌面版（已設定帳號）；新版 Outlook（Outlook for Windows）不支援 COM，腳本無法使用
- Python 3.11 以上、[Poetry](https://python-poetry.org/docs/) 2.x

### 沒有傳統版 Outlook 時要安裝什麼

安裝**含傳統版 Outlook 的 Office**（例如用公司帳號從 office.com 安裝 Microsoft 365 Apps）。
新版 Outlook 不支援 COM，Office 家用版（Home and Student）不含 Outlook，兩者都不能用。

裝完後開啟傳統版 Outlook、加入公司帳號，「試用新版 Outlook」保持關閉。
在那之前只能用 Microsoft 365 連接器讀信。

### 不用先開 Outlook 也能讀信

執行前不必手動開啟 Outlook。腳本透過 COM 自動化取得 Outlook（`scripts/read_mail.py`）：

```python
ns = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
```

1. **啟動**：如果 Outlook 已經在執行，就直接連上；如果沒有，Windows 會依 COM 註冊，在背景啟動一個沒有視窗的 `OUTLOOK.EXE /embedding`。
2. **讀取**：`GetNamespace("MAPI")` 用預設的 Outlook 設定檔登入，沿用目前 Windows 和 Office 的登入身分，不需要輸入密碼。信件主要從本機的 `.ost` 快取讀取，必要時才連線 Exchange／M365。
3. **結束**：腳本結束後會放開 COM 連線。以 `/embedding` 啟動的 Outlook 沒有使用者開的視窗，最後一個連線放開後就會自動關閉。程式沒有呼叫 `Quit()`，所以如果是你自己開著的 Outlook，執行完不會被關掉。

一次執行通常只要幾秒，事後用 `Get-Process OUTLOOK` 查不到 Outlook 是正常的。想確認它確實有被啟動，可以在另一個視窗持續監看，然後執行腳本：

```powershell
while ($true) { Get-Process OUTLOOK -ErrorAction SilentlyContinue | Select-Object Id, StartTime; Start-Sleep 1 }
```

注意：

- 這台電腦必須裝有傳統版 Outlook，而且有可用的設定檔，否則腳本會停在「找不到傳統版 Outlook 桌面版」的錯誤。
- 只要是以你的 Windows 帳號執行的程式，都能用同樣的方式讀取你的信箱。這是 Outlook COM 本身的行為，不是本腳本另外取得的權限。

## 環境建置

本 skill 用 Poetry 管理虛擬環境，依賴（pywin32）記在 `pyproject.toml`，確切版本鎖在 `poetry.lock`。
`poetry.toml` 設定 `virtualenvs.in-project = true`，虛擬環境建在本資料夾的 `.venv`（不進版控）。

```powershell
cd skills/10-mail-read
poetry install                 # 依 poetry.lock 建立 .venv 並安裝
poetry env info --path         # 確認指向 ...\skills\10-mail-read\.venv
```

執行腳本有兩種方式，以下用法中的 `python` 都可以照這樣替換：

```powershell
poetry run python scripts/read_mail.py --subject "系統維護"   # 不用啟動環境
Invoke-Expression (poetry env activate)                       # 或先啟動環境，再直接打 python …；用 deactivate 離開
```

不想依賴 Poetry 在 PATH 上（例如工作排程器）時，直接用 `.venv\Scripts\python.exe`。

## 用法

```powershell
# 先切到這個 skill 的目錄，腳本路徑才對得上；python 用本 skill 的 .venv（見「環境建置」）
cd skills/10-mail-read

# 預設：收件匣、近 30 天、主旨包含，印在終端機（純文字）
python scripts/read_mail.py --subject "系統維護"

# 主旨完全相同，印在終端機（JSON）
python scripts/read_mail.py --subject "【訊息通知】INVZ14 - 刪除-派工入庫資料" --exact --json

# 近 90 天、最多 5 封、附內文，印在終端機（純文字）
python scripts/read_mail.py --subject "週報" --days 90 --limit 5 --body

# 全信箱、10 年內、排除自動回覆，寫成檔案（Markdown）
python scripts/read_mail.py --subject "【數位開箱日 Office Hour】活動說明及報名連結" `
    --folder all --days 3650 --limit 1000 --body `
    --exclude "自動回覆" --out "dx_mails_{date}_{time}.md"
```

| 參數 | 說明 | 預設 |
|---|---|---|
| `--subject` | 主旨關鍵字（必填）；可重複給多個，任一符合即算，結果合併成一份 | — |
| `--exact` | 主旨完全相同 | 包含 |
| `--folder` | `inbox` / `sent` / `drafts` / `deleted` / `all`（整個信箱，預設跳過下表的資料夾） | `inbox` |
| `--include-all` | 搭配 `--folder all`：連下表跳過的資料夾也搜（例如找誤刪的信） | 否 |
| `--days` | 最近 N 天 | 30 |
| `--limit` | 最多幾封 | 20 |
| `--exclude` | 排除主旨含此文字的信（可重複） | 不排除 |
| `--body` | 附純文字內文 | 否 |
| `--json` | JSON 輸出 | 否 |
| `--save` | 存成 Markdown，路徑依主旨類別與 `--folder` 自動決定（見下節）；不能與 `--out` 同時用 | 否 |
| `--period` | 搭配 `--save`，檔名標上 `daily` 或 `weekly`（例如 `kd60_daily_error_erp_platform`）；`run_daily.py`／`run_weekly.py` 會自動加 | 不加 |
| `--out` | 寫到檔案：相對路徑放在 `output/`（不進版控），`{date}`＝讀取日期 yyyymmdd、`{time}`＝讀取時間 hhMMss，`.md`／`.json`／其他決定格式，不覆寫 | 印在終端機 |

## `--folder` 對應的系統資料夾代號

指定單一資料夾時只搜該資料夾本身，不含子資料夾；要連子資料夾一起搜，用 `--folder all`。

| `--folder` 值 | 代號 | 電郵信箱中的目錄名稱（中文顯示） |
|---|---|---|
| `inbox` | 6 | 收件匣 |
| `sent` | 5 | 寄件備份 |
| `drafts` | 16 | 草稿 |
| `deleted` | 3 | 已刪除的項目 |

## `--save`：依主旨類別與資料夾分目錄

```powershell
python scripts/read_mail.py --subject "【數位開箱日 Office Hour】活動說明及報名連結" --folder all --days 3650 --limit 1000 --body --exclude "自動回覆" --save
```

→ `output/kd01_info_dx_by_workshop/all/mail_outlook_kd01_info_dx_by_workshop_3650d_1000l_20261211_132015.md`

同一類別有多個主旨時，重複 `--subject` 一次收集成一份：

```powershell
python scripts/read_mail.py --subject "程式錯誤通知" --subject "程式錯誤訊息" --folder all --days 7 --limit 200 --body --exclude "自動回覆" --save
```

→ `output/kd60_error_erp_platform/all/mail_outlook_kd60_error_erp_platform_7d_200l_20261211_133044.md`（兩種主旨依寄出時間排在一起）

- **路徑**：`output/<主旨類別>/<folder>/`，`<folder>` 是 `inbox`／`sent`／`drafts`／`deleted`／`all`。
  第一次存某個類別時，會在底下建好這五個資料夾。
- **檔名**：`mail_<來源信箱>_<主旨類別>_<查詢最大日數>d_<查詢最大信件數>l_<執行日期>_<執行時間>.md`
  - 來源信箱：`outlook`（本機 Outlook）；之後若有 Gmail 版就是 `gmail`。
  - `<days>`、`<limit>` 是這次的 `--days`、`--limit`；時間是讀取時間（到秒）。
- **主旨類別**寫在 `categories.json`，`--subject` 與清單任一項相同（空白正規化後比對）就歸到該類別：

  | 類別資料夾 | `--subject` |
  |---|---|
  | `kd01_info_dx_by_workshop` | 【數位開箱日 Office Hour】活動說明及報名連結 |
  | `kd60_error_erp_platform` | 程式錯誤通知、程式錯誤訊息 |
  | `kd61_info_inventory_settlement` | 月結、盤點 |
  | `z99_others` | 其他都不符合時 |

- 要新增類別或主旨，改 `categories.json` 就好，不用改程式。
- 多個 `--subject` 必須屬於同一類別；分屬不同類別時 `--save` 會直接報錯（不會先搜尋），請分開執行。
- 錯誤通知信會被規則移到「封存/◆◆◆ERP電郵--備存」，收件匣找不到，所以 kd60 要用 `--folder all`。
- `--out` 仍可用來自訂檔名（放在 `output/` 底下），但不會自動分目錄。

## `--folder all` 預設跳過的資料夾

只跳過下表這些，其餘目錄和它的子目錄都會遍歷。

| 跳過的資料夾 | 代號 | 電郵信箱中的目錄名稱（中文顯示） |
|---|---|---|
| 草稿 | 16 | 草稿（含子資料夾，例如「草稿/數位開箱」） |
| 已刪除的項目 | 3 | 已刪除的項目 |
| 垃圾郵件 | 23 | 垃圾郵件 |
| 寄件匣（還沒寄出） | 4 | 寄件匣 |
| 同步問題 | 20、19、21、22 | 同步問題，以及底下的衝突／本機失敗／伺服器失敗 |
| RSS 摘要 | 25 | RSS 摘要 |
| 非郵件資料夾 | 資料夾類型 `DefaultItemType` ≠ 郵件 | 行事曆、連絡人、工作、記事、日誌等 |

- **不靠資料夾名稱**：用 Outlook 的系統資料夾代號（`OlDefaultFolders`）向每個信箱取得這些資料夾的 `EntryID` 再比對，
  所以英文介面（Drafts、Deleted Items）一樣有效；你自己建的、剛好叫「草稿」的一般資料夾不會被誤跳過。
- 系統資料夾連同子資料夾一起跳過；非郵件資料夾本身跳過，但底下的子資料夾仍逐一判斷。
- 某個信箱沒有其中某些系統資料夾（例如 PST 檔）時，略過那一項，不會中斷。
- `--folder drafts`、`--folder deleted` 明確指定時照常搜尋，不受預設排除影響。
- `.md` 檔頭的「範圍」會寫出這次實際排除的資料夾，例如
  `all（已排除：已刪除的項目、寄件匣、垃圾郵件、草稿、同步問題、RSS 摘要；非郵件資料夾 15 個（連絡人、PeopleCentricConversation Buddies、Organizational Contacts、GAL Contacts、Companies等））`
  （非郵件資料夾只列前 5 個名稱，隱藏的 GUID 名稱資料夾不列）。

## 定期執行（每天／每週）

```powershell
poetry run python scripts/run_daily.py     # jobs/daily.json，預定每天 09:00
poetry run python scripts/run_weekly.py    # jobs/weekly.json，預定每週一 09:30
```

`run_jobs.py` 用同一個 python（`sys.executable`）呼叫 `read_mail.py`，所以子程序也在 `.venv` 裡。

```mermaid
flowchart TD
    S(["排程或手動執行<br/>每天 09:00／每週一 09:30"]) --> E["run_daily.py／run_weekly.py"]
    E -->|"指定設定檔"| C[("jobs/daily.json／weekly.json<br/>frequency + jobs 清單")]
    C --> R["run_jobs.py<br/>檢查格式、開 log"]
    R --> L{"還有下一項 job？"}
    L -->|"否"| DONE(["結束<br/>exit code = 失敗數"])
    L -->|"是"| EN{"enabled？"}
    EN -->|"false"| SKIP["log 記「略過」"] --> L
    EN -->|"true"| P["有 --save 就補上<br/>--period daily／weekly"]
    P --> M["read_mail.py（子程序，逾時 600 秒）"]

    subgraph RM ["read_mail.py"]
        direction TB
        M1["檢查參數<br/>--save／--out 擇一、--period 需 --save、主旨同一類別"] --> M2["連本機 Outlook（COM）"]
        M2 --> M3["走訪資料夾<br/>all 跳過草稿、已刪除、垃圾郵件等"]
        M3 --> M4["比對主旨：Outlook LIKE 粗篩<br/>→ Python 空白正規化確認、--exclude"]
        M4 --> M5["近 --days 天、依寄出時間新到舊、取 --limit 封"]
        M5 --> M6[("categories.json<br/>主旨 → 類別")]
        M6 --> M7["寫入 output/類別/資料夾/<br/>mail_outlook_kd60_daily_error_erp_platform_…md<br/>（已存在不覆寫）"]
    end

    M --> M1
    M7 --> LOG["log 記指令、封數、檔名、成功／失敗<br/>output/_logs/daily_….log"]
    LOG -->|"失敗也繼續下一項"| L
```

- 要收集哪些信寫在 `jobs/*.json`（`args` 就是 `read_mail.py` 的參數），兩個檔案各自的 job 不同。
- 目前的 job：數位開箱日（kd01_info_dx_by_workshop，每週）、程式錯誤通知／訊息（kd60，每天）、月結／盤點（kd61_info_inventory_settlement，每天）。
- 產出：job 用 `--save`，執行器自動加 `--period`，檔名標上週期，例如
  `output/kd60_error_erp_platform/all/mail_outlook_kd60_daily_error_erp_platform_7d_200l_yyyymmdd_hhMMss.md`；log：`output/_logs/<daily|weekly>_*.log`。
- 排程尚未建立。要排程時用本機排程（Windows 工作排程器選「只在使用者登入時執行」或 Claude 桌面版 scheduled tasks），雲端排程連不到本機 Outlook。
  程式填 `<本 skill 完整路徑>\.venv\Scripts\python.exe`，引數 `scripts\run_daily.py`，起始位置設為本 skill 資料夾。

## 透過 MCP 執行（kd-mail-read）

### 執行時的呼叫鏈
```mermaid
flowchart TD
    U["Claude 呼叫 mail_run_daily"] --> S["kd-mail-read server<br/>（由 mcp-server/.venv 啟動，常駐等待）"]
    S --> T["toolkits/mail_read.py：run_daily()"]
    T --> K["core/skill_runner.run_script()"]
    K --> V["子行程（每次呼叫才新開 venv）<br/>10-mail-read/.venv/Scripts/python.exe<br/>scripts/run_jobs.py jobs/daily.json"]
    V --> RJ["run_jobs.py 依序呼叫 read_mail.py"]
    RJ --> O[("本機傳統版 Outlook（COM）")]
    RJ --> LOG[("output/_logs/daily_*.log")]
    T --> RESP(["回傳 {exit_code, failed_jobs,<br/>log_path, output_tail}"])
```

### 建置過程

1. `core/skill_runner.py`：通用的 `venv_python()`＋`run_script()`。
2. `toolkits/mail_read.py`：`register()` → `mail_run_daily`／`mail_run_weekly`。
3. `servers/mail_read/`：組裝成獨立的 `kd-mail-read` server（prefix `mail`，port 8103）。
4. `.mcp.json` ＋ `pyproject.toml`：註冊 `kd-mail-read`，Claude 才連得到。

### 執行機制
- 兩個獨立的 venv：`mcp-server/.venv`（只跑 server 本身，裝 `mcp`）啟動一次、常駐；
  `skills/10-mail-read/.venv`（已安裝 `pywin32`）每次呼叫才新開子行程、跑完即結束，兩者不能混用。
- MCP tool 只是多一條「隨選」的呼叫路徑，不會取代本機排程（見 [定期執行（每天／每週）](#定期執行每天每週)）；排程仍直接呼叫 `run_daily.py`，跟 MCP 連線與否無關。
- 詳見 `mcp-server/README.md`（server 清單、tools、架構、如何為其他「純 script、無 engine」的 skill 新增 server）。

### 實際畫面

#### 用 Claude Code 呼叫

`kd-mail-read` 連線成功後，在 Claude Code 的 `/mcp` 清單裡會顯示為已連線，狀態是 2 個 tools：

![MCP servers 清單，kd-mail-read 已連線](images/mcp_kd_mail_read_01.png)

![/mcp list 看 kd-mail-read 詳情：Connected · 2 tools](images/mcp_kd_mail_read_02.png)

直接在對話中請 Claude 呼叫 `mail_run_weekly`，就能同步跑完 `jobs/weekly.json`，再用讀到的信件內容回答問題（例如摘要各季主題）：

![對話中呼叫 mail_run_weekly，摘要四個季度的主題](images/mcp_kd_mail_read_03.png)

![對話中呼叫 mail_run_weekly，只摘要 BI 相關場次](images/mcp_kd_mail_read_04.png)

#### 用 Claude Desktop 呼叫

除了在 Claude Code 的 `/mcp` 裡連線，也可以直接在 Claude 桌面版（Claude Desktop app）的對話視窗呼叫同一個 kd-mail-read server：

![Claude 桌面版 claude_desktop_config.json 設定與列出 mail 相關 MCP](images/mcp_kd_mail_read_10.png)

![Claude 桌面版對話中呼叫 mail_run_weekly，整理 2026 年 BI 課程清單](images/mcp_kd_mail_read_11.png)

> Claude Code 是終端機 CLI／編輯器擴充套件，給開發者在專案裡用，MCP 設定檔是專案層級的 `.mcp.json`；
> Claude Desktop 則是獨立的桌面聊天視窗程式，給一般對話使用，MCP 設定檔是帳號層級的 `claude_desktop_config.json`（MSIX 安裝時路徑在 `AppData\Local\Packages\Claude_<亂碼>\LocalCache\Roaming\Claude\` 底下）。
> 兩者是不同的用戶端，但能連到同一個 kd-mail-read server、呼叫同樣的 `mail_run_weekly` 等 tools。

## 專案目錄架構

```
10-mail-read/
├─ SKILL.md
├─ README.md
├─ pyproject.toml           ← Poetry 專案設定（依賴：pywin32）
├─ poetry.lock              ← 鎖定的確切版本
├─ poetry.toml              ← 虛擬環境建在本資料夾的 .venv
├─ .venv/                   ← 虛擬環境（poetry install 產生，不進版控）
├─ categories.json          ← 主旨類別（--save 用）
├─ jobs/
│   ├─ daily.json           ← 每天要跑的讀信工作
│   └─ weekly.json          ← 每週要跑的讀信工作
├─ scripts/
│   ├─ read_mail.py         ← 讀信
│   ├─ run_jobs.py          ← 依設定檔依序執行
│   ├─ run_daily.py         ← 等同 run_jobs.py jobs/daily.json
│   └─ run_weekly.py        ← 等同 run_jobs.py jobs/weekly.json
└─ output/                  ← 產出與 log（不進版控，.gitignore 只留 .gitkeep）
    ├─ <主旨類別>/           ← 例如 kd01_info_dx_by_workshop、kd60_error_erp_platform、z99_others（見 categories.json）
    │   └─ <folder>/         ← inbox／sent／drafts／deleted／all 五個都會建；只有這次 --folder 對應的那個會有檔案
    │       └─ mail_<來源>_<類別>_<查詢最大日數>d_<查詢最大信件數>l_<執行日期>_<執行時間>.md   ← --save 存成的檔案
    └─ _logs/                ← run_jobs.py 的執行紀錄：<daily|weekly>_yyyymmdd_hhMMss.log
```
