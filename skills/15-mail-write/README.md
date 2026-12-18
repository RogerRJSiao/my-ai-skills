# 15-mail-write

在公司 Outlook 建立郵件草稿（唯建草稿，不寄出）。1 字頭（10–19）的 skill 都是電郵處理；
讀信請用 [10-mail-read](../10-mail-read)，本 skill 只負責建草稿。

## 需求

- Windows + **傳統版** Outlook 桌面版（已設定帳號）；新版 Outlook（Outlook for Windows）不支援 COM，腳本無法使用
- Python 3.11 以上、[Poetry](https://python-poetry.org/docs/) 2.x

### 沒有傳統版 Outlook 時要安裝什麼

安裝**含傳統版 Outlook 的 Office**（例如用公司帳號從 office.com 安裝 Microsoft 365 Apps）。
新版 Outlook 不支援 COM，Office 家用版（Home and Student）不含 Outlook，兩者都不能用。

裝完後開啟傳統版 Outlook、加入 `.env` 的 `MAIL_ACCOUNT` 帳號，「試用新版 Outlook」保持關閉。
在那之前只能用 `--dry-run` 預覽，本 skill 沒有備援。

## 環境建置

本 skill 用 Poetry 管理虛擬環境，依賴（`pywin32`、`python-dotenv`）記在 `pyproject.toml`，確切版本鎖在 `poetry.lock`。
`poetry.toml` 設定 `virtualenvs.in-project = true`，虛擬環境建在本資料夾的 `.venv`（不進版控）。

```powershell
cd skills/15-mail-write
poetry install                 # 依 poetry.lock 建立 .venv 並安裝
poetry env info --path         # 確認指向 ...\skills\15-mail-write\.venv
```

複製 `.env.example` 成 `.env`，填入要用來寄信的 Outlook 帳號（`.env` 已被根目錄 `.gitignore` 排除，不進版控）：

```
MAIL_ACCOUNT=you@example.com
```

## 用法

```powershell
cd skills/15-mail-write

# 先預覽，不建草稿
poetry run python scripts/write_mail.py --to a@x.com --subject "主旨" --body "內文" --dry-run

# 確認無誤後，真的建立草稿
poetry run python scripts/write_mail.py --to a@x.com --cc b@y.com --subject "主旨" --body "內文"

# 內文讀檔、附件（只接受 docx/pptx/xlsx/pdf/jpg/png，單檔 15MB 內）
poetry run python scripts/write_mail.py --to a@x.com --subject "主旨" --body-file note.txt --attach report.pdf --attach chart.png

# HTML 排版內文（例如套用 templates/ 下的範本）
poetry run python scripts/write_mail.py --to a@x.com --subject "主旨" --html-body-file templates/temp_dx_promnotion_v2.html
```

| 參數 | 說明 | 預設 |
|---|---|---|
| `--to` | 收件者 email，可重複，至少一個 | — |
| `--cc` / `--bcc` | 副本／密件副本 email，可重複 | 無 |
| `--subject` | 主旨 | — |
| `--body` / `--body-file` / `--html-body-file` | 內文，三選一；前兩個是純文字，後者是 HTML（排版範本用） | — |
| `--attach` | 附件路徑，可重複；副檔名限 `.docx .pptx .xlsx .pdf .jpg .jpeg .png`，單檔上限 15MB | 無附件 |
| `--dry-run` | 只印出預覽，不呼叫 Outlook | 否 |

## 電郵內文範本

`templates/` 放常用信件的內文範本（純文字 `.txt` 或 HTML `.html`，`{{...}}` 佔位符），詳見 [templates/README.md](templates/README.md)。

### 通用範本腳本

`draft_default_mail.py` 是預設款（標準格式）的電郵，沒給 `--template` 時預設套
[templates/temp_default_mail.txt](templates/temp_default_mail.txt)：

```powershell
poetry run python scripts/draft_default_mail.py --to a@x.com --subject "主旨" `
    --var 收件人="王小明" --var 事項說明="…" --var 寄件人="資訊部" --dry-run
```

`--var 名稱=值` 可重複，名稱要跟範本裡的 `{{名稱}}` 一致；還有沒代換到的佔位符會直接報錯、不建立草稿。
範本副檔名是 `.html` 當 HTML 內文、`.txt` 當純文字內文，同樣只建草稿不寄出。

### 數位開箱日 Office Hour 專用腳本

這封定期活動通知已經固定成兩個專用腳本，不用每次重新拼內文，只填會變的欄位：

```powershell
poetry run python scripts/draft_dx_promotion_v1.py --date 2026-12-25 `
    --topic-intro "這一集我們要……" --video-title "…" `
    --speaker "…" --speaker-bio "…" --video-desc "…" --tags "#…" --dry-run

poetry run python scripts/draft_dx_promotion_v2.py --date 2026-12-25 `
    --topic-intro "這週將放映……" --video-title "…" `
    --speaker "…" --speaker-bio "…" --video-desc "…" --tags "#…" --dry-run
```

- v1：HTML 表格／綠色主題，版面對應 2026/11/20 實際寄出的「📢【數位開箱日 Office Hour】…」那封信，含講者／tags（`templates/temp_dx_promnotion_v1.html`）。
- v2：HTML 深藍橫幅／色塊卡片／圓角，版面完全採用「RE 測試電郵_數位開箱日報名通知 gemini HTML版本」那封信的設計，含講者／tags，文末含資源連結與年度（`templates/temp_dx_promnotion_v2.html`）。
- 兩者都是 HTML 內文，收件者／副本與活動時間地點等基本資訊維護在 [jobs/dx_promotion_basic.json](jobs/dx_promotion_basic.json)（v1/v2 共用），可用 `--to`／`--cc`／`--time`／`--location`／`--signup-url` 等個別覆蓋。
- 兩者都只是 `write_mail.py` 的薄包裝，共用同一套建草稿／記錄／帳號邏輯，詳細參數見 `--help` 或 [SKILL.md](SKILL.md)。

#### 用設定檔建草稿：jobs/ + run_jobs.py

不想每次都打一長串參數，可以改用 `jobs/` 設定檔 + `run_jobs.py`：編輯
`jobs/dx_promotion_v1.json`／`dx_promotion_v2.json` 的 `params`（新一集的日期、影片標題、講者等），
存檔後執行：

```powershell
poetry run python scripts/run_jobs.py              # 跑 jobs/ 下所有設定檔
poetry run python scripts/run_jobs.py --dry-run     # 只預覽，不建草稿
poetry run python scripts/run_jobs.py jobs/dx_promotion_v1.json   # 只跑指定的
```

`required` 列的必填欄位都有填才會建草稿；每次執行都會建立新草稿，不會比對上次內容。
`params.subject` 可以用 `{{date}}` 當日期的活變數（會自動換成 `params.date` 格式化後的值，
不用手動跟著 `date` 同步改第二次），整個留空則沿用腳本自己算的預設主旨格式。
`params` 的值可以是陣列（轉成多個同名參數，例如多個收件者）；`vars` 是物件，轉成多個 `--var`
傳給 `draft_default_mail.py`（範例見 [jobs/default_mail.json](jobs/default_mail.json)）。
log 寫到 `output/_logs/promotion_jobs_yyyymmdd_hhMMss.log`。

## 安全設計

- **只建草稿，絕不寄出**：腳本只呼叫 `Mail.Save()`，完全不呼叫 `Mail.Send()`；寄出一律由使用者自己到 Outlook 按。
- **附件白名單＋大小上限**：只接受 `docx / pptx / xlsx / pdf / jpg / png`，單檔不得超過 15MB；不符合就直接報錯、不建立任何草稿。
- **寄件帳號防呆**：`.env` 設定的 `MAIL_ACCOUNT` 在這台 Outlook 設定檔裡找不到對應帳號時直接報錯中止，不會用錯帳號建草稿。
- **不留內文紀錄**：`output/_logs/draft_yyyymmdd.log` 只記時間、帳號、收件者、主旨、附件檔名，不記內文；內文與收件者也不存進 Claude 的 memory。

## 透過 MCP 執行（kd-mail-write）

### 執行時的呼叫鏈
```mermaid
flowchart TD
    U["Claude 呼叫 mail_run_draft"] --> S["kd-mail-write server<br/>（由 mcp-server/.venv 啟動，常駐等待）"]
    S --> T["toolkits/mail_write.py：run_draft()"]
    T --> K["core/skill_runner.run_script()"]
    K --> V["子行程（每次呼叫才新開 venv）<br/>15-mail-write/.venv/Scripts/python.exe<br/>scripts/run_jobs.py [jobs/&lt;job&gt;.json] [--dry-run]"]
    V --> RJ["run_jobs.py 依設定檔呼叫對應的 draft_*.py"]
    RJ --> O[("本機傳統版 Outlook（COM，只 Save()，不 Send()）")]
    RJ --> LOG[("output/_logs/promotion_jobs_*.log")]
    T --> RESP(["回傳 {exit_code, failed_count,<br/>log_path, output_tail}"])
```

### 建置過程

1. `core/skill_runner.py`：通用的 `venv_python()`＋`run_script()`（跟 `kd-mail-read` 共用）。
2. `toolkits/mail_write.py`：`register()` → `mail_run_draft`。
3. `servers/mail_write/`：組裝成獨立的 `kd-mail-write` server（prefix `mail`，port 8104）。
4. `.mcp.json` ＋ `pyproject.toml`：註冊 `kd-mail-write`，Claude 才連得到。

### 執行機制
- 兩個獨立的 venv：`mcp-server/.venv`（只跑 server 本身，裝 `mcp`）啟動一次、常駐；
  `skills/15-mail-write/.venv`（已安裝 `pywin32`、`python-dotenv`）每次呼叫才新開子行程、跑完即結束，兩者不能混用。
- `mail_run_draft` 只是多一條「隨選」的呼叫路徑，設定檔用法（`params`、`required`、`{{date}}` 等）跟本機直接執行 `scripts/run_jobs.py` 完全相同（見上方設定檔說明）；`job`（必填）給設定檔檔名（不含 `.json`，如 `"dx_promotion_v2"`），一次呼叫只跑這一個，避免不小心把 `jobs/*.json` 全部跑完、建出多封非預期草稿（省略 job、一次跑全部，仍可在本機直接執行 `scripts/run_jobs.py` 做到，見上方）；`dry_run=true` 只預覽，不建草稿。
- 跟本機執行一樣，**只建草稿、絕不寄出**；本機限定，需要連得到本機傳統版 Outlook，不支援雲端／HTTP 部署。
- 詳見 `mcp-server/README.md`（server 清單、tools、架構）。

### 實際畫面

在 Claude Desktop 對話中詢問目前與 mail 有關的 MCP，以及 `mail_run_draft` 能跑哪些 job：

![對話中詢問 mail 相關 MCP 與 mail_run_draft 的 job 清單](images/mail_write_01.PNG)

呼叫 `mail_run_draft job=dx_promotion_v1` 建出的 Outlook 草稿（HTML 表格／綠色主題）：

![dx_promotion_v1 建出的草稿，草稿清單與內文](images/mail_write_dx_v1_01.PNG)

![dx_promotion_v1 草稿內文放大檢視](images/mail_write_dx_v1_02.PNG)

呼叫 `mail_run_draft job=dx_promotion_v2` 建出的 Outlook 草稿（HTML 深藍橫幅／色塊卡片）：

![dx_promotion_v2 建出的草稿，草稿清單與內文](images/mail_write_dx_v2_01.PNG)

![dx_promotion_v2 草稿內文放大檢視](images/mail_write_dx_v2_02.PNG)

## 專案目錄架構

```
15-mail-write/
├─ SKILL.md
├─ README.md
├─ pyproject.toml           ← Poetry 專案設定（依賴：pywin32、python-dotenv）
├─ poetry.lock              ← 鎖定的確切版本
├─ poetry.toml              ← 虛擬環境建在本資料夾的 .venv
├─ .venv/                   ← 虛擬環境（poetry install 產生，不進版控）
├─ .env.example             ← 複製成 .env，填入 MAIL_ACCOUNT
├─ .env                     ← 實際設定（不進版控）
├─ scripts/
│   ├─ write_mail.py                      ← 建草稿（唯建草稿，不寄出）
│   ├─ draft_default_mail.py               ← 通用範本＋{{...}} 變數建草稿（預設套 temp_default_mail.txt）
│   ├─ draft_dx_promotion_v1.py            ← 數位開箱日通知（v1 HTML 表格／綠色主題）
│   ├─ draft_dx_promotion_v2.py            ← 數位開箱日通知（v2 HTML 深藍橫幅／色塊卡片）
│   └─ run_jobs.py               ← 跑 jobs/*.json 建草稿
├─ jobs/                     ← 活動通知的設定檔（params 填這一集內容，見上方「用設定檔建草稿」）
│   ├─ default_mail.json              ← draft_default_mail.py 的設定檔範例（預設停用）
│   ├─ dx_promotion_v1.json
│   ├─ dx_promotion_v2.json
│   └─ dx_promotion_basic.json        ← v1/v2 共用的基本資訊（收件者／副本、活動時間地點、報名連結）
├─ templates/                ← 電郵內文範本（.txt 純文字／.html 排版，{{...}} 佔位符）
│   ├─ README.md
│   ├─ temp_default_mail.txt           ← draft_default_mail.py 的預設範本
│   ├─ temp_dx_promnotion_v1.html
│   └─ temp_dx_promnotion_v2.html
└─ output/
    └─ _logs/                ← 建草稿／job 執行紀錄（不記內文，不進版控）
```
