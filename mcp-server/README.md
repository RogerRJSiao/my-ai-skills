# kd-mcp — my-ai-skills 的 MCP Servers

把 `skills/` 裡需要「確定性執行」的部分（讀檔、計分、寫結果檔、跑既有腳本）包成 MCP tools，讓 Claude Code / Claude Desktop 等 MCP 客戶端直接呼叫，不必每次讓模型重新推導解析與計分邏輯，或手動在終端機跑腳本。

**內容導覽：** [1. Servers 與快速啟用](#1-servers-與快速啟用) ·
[2. Tools 清單](#2-tools-清單) ·
[3. 開發環境建立](#3-開發環境建立git-clone-之後) ·
[進階內容](#進階內容)

## 1. Servers 與快速啟用

一個套件裡有多個 server，依 **domain** 區分，各自部署到不同主機：

| Server | Domain | Tool 前綴 | 預設 port | 部署主機 | 目前的 skills |
|---|---|---|---|---|---|
| `kd-grading-internal` | `training_internal`（內訓） | `gi_` | 8101 | 主機 A | 04-excel-grading |
| `kd-mail-read` | — | `mail_` | 8103 | 本機限定（需連本機 Outlook） | 10-mail-read |
| `kd-mail-write` | — | `mail_` | 8104 | 本機限定（需連本機 Outlook） | 15-mail-write |
| `kd-dx-copywriter` | — | `dx_` | 8105 | 本機限定（建草稿要連本機 Outlook） | 90-dx-copywriter（建草稿借用 15-mail-write） |
| `kd-background-check` | — | `background_person_` | 8106 | 本機限定（Bing 搜尋會開 Chrome 視窗，驗證碼要人處理） | 80-background-check |

**在本 repo 用 Claude Code 開發時：** 根目錄的 `.mcp.json` 已經設定好這五個 server，開啟這個 repo 就會自動載入。
python 路徑是 `${KD_MCP_REPO}/mcp-server/.venv/Scripts/python.exe`（用絕對路徑，session 開在子資料夾也連得上）。
每台電腦第一次使用前，先把使用者環境變數 `KD_MCP_REPO` 設成 repo 根目錄（用 `/` 分隔），再重新啟動 Claude；
沒設定時五個 server 都連不上：

```powershell
[Environment]::SetEnvironmentVariable("KD_MCP_REPO", "<repo 根目錄，用 / 分隔>", "User")
```

**手動啟動單一 server**（例如要用 streamable-http，或在其他專案／主機上跑）：

```bash
# stdio（給 Claude Code / Desktop）
python -m kd_mcp.servers.grading_internal
# streamable-http：http://127.0.0.1:8101/mcp；放在 IIS 後面時加 --allowed-host <網站主機名稱>
python -m kd_mcp.servers.grading_internal --transport streamable-http --port 8101
# 安裝後的 entry point，參數相同
kd-grading-internal --help
```

`kd-mail-read`、`kd-mail-write`、`kd-dx-copywriter` 只能在裝了傳統版 Outlook 的本機執行，沒有雲端／HTTP 部署的情境。
`kd-background-check` 也只在本機執行：Bing 搜尋會開 Chrome 視窗，出現驗證碼時要使用者在視窗裡處理。

## 2. Tools 清單

### kd-grading-internal（`gi_` 前綴）

所有 grading server 共用同一組 tools，只有前綴不同。每個 tool 都要帶 `skill` 參數。
傳入不屬於該 server domain 的 skill 會被拒絕。

| Tool | 用途 | 會寫檔？ |
|---|---|---|
| `gi_list_skills` | 列出本 server 可評分的 skill、接受的格式、預設課程代碼／實作項目、engine 是否可用；`issues` 列出 skill.toml 的問題 | 否 |
| `gi_get_rubric` | 讀評閱標準；`diffs_from_scorer` 非空代表配分已異動 | 否 |
| `gi_list_submissions` | 列出資料夾內符合該 skill 格式的檔案，並解析「部門代號-工號-姓名」；`filename_valid=false` 需向使用者確認 | 否 |
| `gi_inspect_submission` | 萃取客觀事實（04：樞紐表、圖表、凍結窗格、框線、排序/篩選…） | 否 |
| `gi_grade_submission` | 計分：各小項得分＋評閱結果說明、`needs_review`、`warnings`、`draft_summary` | 否 |
| `gi_write_results` | 批改並寫入『單科評分結果』活頁簿（由 skill 的 `engine/results.py` 寫入）；帶 `batch` 且梯次資料夾存在時存到 `<課程代碼>_<梯次>/03_results/`，否則存到 output，可追加到既有結果檔；`meta_sources` 標示課程代碼／實作項目的來源 | 是 |

操作建議流程：

1. `gi_list_skills`、`gi_list_submissions`（04 請指向梯次的 `02_work/Excel/`，例如 `S06_202609/02_work/Excel`）。
2. 每個檔案呼叫 `gi_grade_submission`。
3. 處理 `needs_review`：人工確認後用 `overrides` 帶入。
4. 撰寫 150 字簡述。
5. `gi_write_results`。

建立梯次、複製到 02_work、三科彙總沒有對應的 tool，請在終端機執行 skill 的
`scripts/`（`init_batch.py`、`check_batch.py`、`copy_to_work.py`、`build_all_report.py`）。

**04-excel-grading（engine `xlsx_s06`）計分重點：** 評分規則（連坐規則、needs_review 清單、
SUMIFS 分數加總）見 `skills/04-excel-grading/SKILL.md`——這個 skill 觸發時本來就會載入給
AI，不在這裡重複。以下是 `SKILL.md` 沒提到、純 tool API 層級的行為：

- **寫檔保護：** `gi_write_results` 不覆寫既有輸出（除非 `overwrite=true`）。同一學生已在結果檔時預設報錯，可用 `on_duplicate="replace"` 取代舊資料。

### kd-mail-read（`mail_` 前綴）

跟 grading toolkit 不同：`10-mail-read` 沒有 engine，這組 tool 只是在它自己的 `.venv`
裡用子行程跑它既有的腳本（`core/skill_runner.py`），不接受任意 `read_mail.py` 參數。

| Tool | 用途 | 會寫檔？ |
|---|---|---|
| `mail_run_daily` | 跑 `jobs/daily.json`（`scripts/run_jobs.py`），同步執行到所有 job 跑完 | 是（寫 `output/` 底下的信件與 `_logs/` 的 log，由 `read_mail.py`／`run_jobs.py` 本身負責） |
| `mail_run_weekly` | 同上，跑 `jobs/weekly.json` | 是（同上） |

兩者都回傳 `{"config", "exit_code"（= `failed_jobs`，0 代表全部成功）, "log_path", "output_tail"}`。

### kd-mail-write（`mail_` 前綴）

`15-mail-write` 沒有 engine，這組 tool 只是在它自己的
`.venv` 裡用子行程跑它既有的 `scripts/run_jobs.py`，不接受任意
`draft_dx_promotion_v*.py` 參數——每次要發新一集公告，要先編輯 `jobs/*.json` 的
`params` 填好內容，再呼叫這個 tool。只會 `.Save()` 成 Outlook 草稿，不會 `.Send()`。

| Tool | 用途 | 會寫檔？ |
|---|---|---|
| `mail_run_draft` | 跑 `scripts/run_jobs.py` 其中**一個**設定檔；`job`（必填）給設定檔檔名（不含 `.json`，如 `"dx_promotion_v1"`），避免一次呼叫把 `jobs/*.json` 全部跑完、建出多封非預期草稿；`dry_run=true` 只預覽，不建草稿 | 是（`dry_run=false` 時建立 Outlook 草稿、寫 `output/_logs/` 的 log） |

回傳 `{"job", "dry_run", "exit_code"（= `failed_count`，0 代表成功或被略過）, "log_path", "output_tail"}`。
`required` 欄位沒填的設定檔會被略過（不算失敗）；每次執行都會建立新草稿，不會跟上次內容比對。

### kd-dx-copywriter（`dx_` 前綴）

在 `90-dx-copywriter` 自己的 `.venv`（先在該 skill 執行
`poetry install`）裡跑它的 `scripts/dx_mail_copy.py prepare`／`publish`，結果以 JSON 回傳；
文案欄位用 stdin 傳給腳本。建草稿那一步再由 `publish` 用 `15-mail-write` 的 `.venv`
跑它的 `scripts/run_jobs.py`（只 `.Save()`，不 `.Send()`）。文案由呼叫端的 Claude 撰寫，
server 不呼叫任何 AI 服務。

| Tool | 用途 | 會寫檔？ |
|---|---|---|
| `dx_copywriting_prepare` | 檢查來源 → 今天沒有歷次摘要就產生 → 沒有文案 JSON 就建立 → 寫入傳入的 `video_desc`／`tags`／`topic_intro_v1`／`topic_intro_v2`（已有內容的欄位不覆蓋，`overwrite=true` 才覆蓋；`speaker`／`speaker_bio` 一律從 `speaker.example.json` 帶入）→ 產生電郵內文預覽。還有欄位沒寫時，`materials` 附上風格指南、逐字稿、講義、講者與最近幾集範例 | 是（`output/history_*.md`、`copy_*.json`、`copy_*.md`；規劃表「原檔檢查次數」每次呼叫 +1） |
| `dx_copywriting_publish` | 文案不完整、有字數／標籤警告、來源檢查失敗或該場已備存時擋下（`stage="blocked"`）；否則產生 15 的 `jobs/generated/dx_copywriter_v1/v2.json` → 一封一封建草稿 → **兩封都建好才備存**到 `output/dx_copy_<時戳>/`。一封失敗就停、不備存（`stage="draft_failed"`，`archive.drafts_created` 列出已建好的），重試用 `only="v1"`／`"v2"` 只建缺的那封。`dry_run=true`（預設）整個流程預覽一遍，不建草稿、不寫 job、不搬檔 | 是（`dry_run=false` 時：Outlook 草稿、generated job、規劃表「文案生成次數」+1 與「文案歸檔位置」、搬檔） |

`dx_copywriting_prepare` 回傳 `stage`：`archived`（該場已備存，什麼都不改）／`checks_failed` → `need_fields` → `has_errors`／`has_warnings` → `ready`；
`dx_copywriting_publish` 回傳 `stage`：`blocked`／`draft_failed`／`dry_run_ok`／`published`。

### kd-background-check（`background_person_` 前綴）

在 `80-background-check` 自己的 `.venv`（先在該 skill 執行
`poetry install`）裡跑它的 `scripts/bg_check.py`，結果以 JSON 回傳。判斷是不是同一個人、挑關鍵詞、寫摘要與 profile
由呼叫端的 Claude 做，server 不呼叫任何 AI 服務。查詢名單是該 skill 的 `src/input_people.csv`，`item` 是它的「項次」。

| Tool | 用途 | 會寫檔？ |
|---|---|---|
| `background_person_check` | 不給 `item`：列出名單與每人的 `next_step`。給 `item`：先存 `keywords`／`records`／`profile`（有給才存，全部檢查過才寫入），再看資料夾做到哪裡、往下走一步：stage1 → 挑關鍵詞 → stage2 → 公司登記與專利 → init → 判定 → profile → render。會開 Chrome 的 stage1／stage2 要 `run_search=true` 才執行；`redo` 可明確重跑某一步 | 是（各步驟的 `bg_*` 檔、`output/.browser_profile/`、render 時加一筆到 `output/bg_profiles_fetched.json`） |

回傳的 `stage`：`confirm_search`（先告訴使用者會開 Chrome、驗證碼要手動處理，再以 `run_search=true` 呼叫）→ `need_keywords`
→ `stage2_done` → `need_verdicts`（`materials.evidence` 是還沒判定的網址與網頁內文，可分批回填）→ `need_profile`
→ `has_errors`（依 `errors` 修正再呼叫）→ `rendered`；報告已存在時是 `done`，什麼都不做。
`redo="init"` 會清掉已填的判定、`redo="render"` 會在 `bg_profiles_fetched.json` 多一筆，兩者都要先問使用者。
撰寫規則與不可寫的敏感資訊見 `skills/80-background-check/SKILL.md`。

## 3. 開發環境建立（git clone 之後）

```bash
cd mcp-server
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[office]"   # macOS/Linux：.venv/bin/python
```

需求：Python ≥ 3.11、`mcp` 2.x。

`[office]` 是一個 **extra（選用依賴組）**：預設安裝只裝 server 本身必要的 `mcp` 套件，
各評分 engine 專用的套件要另外選裝：

| Extra | 內容 |
|---|---|
| `office` | `openpyxl`（`xlsx_s06` engine 需要） |

如果沒裝某個 engine 需要的 extra，server 仍會啟動，但 `*_list_skills` 會把該 skill 標成
`engine_available: false`。

---

## 進階內容

### 設定與安全

| 環境變數 | CLI 參數 | 說明 | 預設 |
|---|---|---|---|
| `KD_MCP_DATA_ROOT` | `--data-root` | 學生檔案的根目錄；tool 的相對路徑以它為基準 | 目前工作目錄 |
| `KD_MCP_OUTPUT_DIR` | `--output-dir` | 可寫入的目錄（另外各梯次的 `03_results/` 也可寫入） | `<data_root>/outputs` |
| `KD_MCP_SKILLS_DIR` | `--skills-dir` | skills 目錄（部署時指向複製過去的 skills） | repo 的 `skills/` |
| `KD_MCP_ALLOWED_DIRS` | — | 額外的唯讀目錄（Windows 用 `;` 分隔） | 無 |
| `KD_MCP_AUDIT_LOG` | — | 稽核 log 檔；設為空字串則關閉 | `<output_dir>/_audit/<server>.jsonl` |

- **讀檔：** 只允許 data_root、skills、output 和額外唯讀目錄。
- **寫檔：** 只允許 output，以及 data_root 底下各梯次的 `03_results/`（`00_input`、`01_template`、`02_work` 不可寫）。
- **路徑解析：** 檢查前會先解析 `..` 與 symlink。
- **稽核 log：** 每次 tool 呼叫記一行 JSON（時間、server、tool、user、狀態、耗時）。只記檔名，不記內容、簡述或 overrides。
- **HTTP 模式：** 只綁 127.0.0.1，並只接受白名單內的 Host 標頭。目前**沒有使用者驗證**，見 Roadmap。

### 架構

```
mcp-server/
├─ pyproject.toml                  # extras: office；每個 server 一個 entry point
├─ src/kd_mcp/
│  ├─ core/                        # ① 不依賴 MCP
│  │  ├─ config.py                 #   Settings（環境變數 / CLI）
│  │  ├─ security.py               #   PathPolicy：讀／寫白名單
│  │  ├─ logging.py                #   稽核 log（JSON Lines）
│  │  ├─ registry.py               #   掃描 skills/*/skill.toml，依 domain 篩選
│  │  ├─ grading/
│  │  │  ├─ models.py              #   ItemScore/GradeResult、檔名解析、overrides、簡述草稿
│  │  │  └─ engines/               #   依 skill.toml 的 engine_path 載入 skill 的 engine/
│  │  │     ├─ base.py             #   Engine 介面：inspect / score / rubric / results
│  │  │     └─ __init__.py         #   依 engine_path 從 skill 資料夾載入
│  │  │                            #   （04-excel-grading 的 xlsx_s06 放在 skills/04-excel-grading/engine/）
│  │  └─ skill_runner.py           #   純 script、無 engine 的 skill：在它自己的 .venv 裡跑它的腳本
│  ├─ runtime/                     # ② 啟動與傳輸
│  │  ├─ transport.py              #   CLI、stdio / streamable-http、Host 白名單
│  │  └─ tooling.py                #   tool 包裝：稽核 log＋可預期錯誤轉 ToolError
│  ├─ toolkits/                    # ③ 可重用的 tool 組
│  │  ├─ grading.py                #   register(mcp, *, domain, prefix, data_root, output, ...)
│  │  ├─ mail_read.py              #   register(mcp, *, prefix, skill_dir, ...)（包 skill_runner）
│  │  ├─ mail_write.py             #   register(mcp, *, prefix, skill_dir, ...)（包 skill_runner）
│  │  ├─ dx_copywriter.py          #   register(mcp, *, prefix, skill_dir, ...)（包 skill_runner）
│  │  └─ background_check.py       #   register(mcp, *, prefix, skill_dir, ...)（包 skill_runner，一個 background_person_check）
│  └─ servers/                     # ④ 實際啟動的 server
│     ├─ grading_internal/         #   kd-grading-internal（內訓）→ 主機 A
│     ├─ mail_read/                #   kd-mail-read（讀信排程）→ 本機限定
│     ├─ mail_write/               #   kd-mail-write（建草稿排程）→ 本機限定
│     ├─ dx_copywriter/            #   kd-dx-copywriter（數位開箱日文案）→ 本機限定
│     └─ background_check/         #   kd-background-check（背景調查）→ 本機限定
```

相依方向：`servers → toolkits → core`、`runtime → core`。`core/` 不 import `mcp`。

依 server 對照專屬與共用檔案：

| 分類 | 檔案 |
|---|---|
| `kd-grading-internal` 專屬 | `core/registry.py`、`core/grading/`、`toolkits/grading.py`、`servers/grading_internal/` |
| `kd-mail-read` 專屬 | `toolkits/mail_read.py`、`servers/mail_read/` |
| `kd-mail-write` 專屬 | `toolkits/mail_write.py`、`servers/mail_write/` |
| `kd-dx-copywriter` 專屬 | `toolkits/dx_copywriter.py`、`servers/dx_copywriter/` |
| `kd-background-check` 專屬 | `toolkits/background_check.py`、`servers/background_check/` |
| 純 script server 共用（mail-read、mail-write、dx-copywriter、background-check） | `core/skill_runner.py` |
| 全部共用 | `core/config.py`、`core/security.py`、`core/logging.py`、`runtime/` |

### skill.toml

每個要給 MCP 用的 skill，在資料夾根目錄放一個 `skill.toml`。沒有 `skill.toml` 的 skill 會被略過。

```toml
[skill]
id = "04-excel-grading"        # 必須等於資料夾名稱
title = "S06 Excel實作 評分"
domain = "training_internal"   # 決定由哪個 server 提供
format = "xlsx"                # 多種格式用 | 分隔，例如 "pbix|pbip"
course_code = "S06"            # 寫結果檔的預設值（選填）
practice_item = "Excel實作"     # 同上（選填）

[grading]
engine = "xlsx_s06"            # engine 名稱
engine_path = "engine"         # 必填：skill 資料夾內的 engine 套件
pass_score = 60

[assets]                       # 相對於 skill 資料夾，engine 依名稱取用
rubric = "assets/..."
question = "assets/..."
result_template = "assets/..."
```

### 擴充指南（新增 skill／新增 server）

#### 新增一個評分 skill（例如 05-word-grading）

1. 在 `skills/05-word-grading/` 寫好 `SKILL.md` 和 assets，再加一份 `skill.toml`（`domain`、`format = "docx"`、`engine`、`engine_path`）。
2. 在 skill 資料夾新增 `engine/` 套件，並在 `skill.toml` 設 `engine_path = "engine"`：
   - 實作 `base.Engine`，在 `__init__.py` 提供 `ENGINE`；共用的資料結構從 `kd_mcp.core.grading.models` import。
   - `ENGINE.results` 是寫單科評分結果活頁簿的模組（`Meta`、`default_output_name`、`meta_from_existing`、`write_results`）；
     格式和 04 相同時，可以複製 `skills/04-excel-grading/engine/results.py`。
   - 需要的第三方套件加進 `pyproject.toml` 的 extras。
3. 檔名解析、overrides、簡述草稿，直接沿用 `core/grading/`。

只要 domain 已經有對應的 server，就**不用改任何 server 或 toolkit 程式**。

#### 新增一個 server（新 domain）

複製 `servers/grading_internal/`，改 `NAME`、`DOMAIN`、`PREFIX`、`DEFAULT_PORT`，
並在 `pyproject.toml` 加 entry point。

#### 新增一個「純 script、無 engine」的 skill（例如 10-mail-read）

這種 skill 沒有 grading 那種可以在 MCP server 行程內直接呼叫的 Engine，只有
`scripts/`，而且往往需要該 skill 自己 `.venv` 裡的套件（例如 `pywin32`）才能跑，
所以不能像 grading 一樣用 `core/registry.py` 掃描 `skill.toml`，而是直接用
`core/skill_runner.py` 開子行程執行：

1. 在 `toolkits/` 新增一個小檔案（參考 `toolkits/mail_read.py`），寫
   `register(mcp, *, prefix, skill_dir, audit=None)`，裡面用
   `skill_runner.run_script(skill_dir, "scripts/xxx.py", [...])` 包成一個或多個 MCP tool。
2. 比照「新增一個 server」複製 `servers/grading_internal/`（或直接比照
   `servers/mail_read/`），改成呼叫這個新 toolkit，`skill_dir` 指到該 skill 的資料夾。
3. 在 `.mcp.json` 與 `pyproject.toml` 加上這個新 server。

這種 skill 的 toolkit 不需要 `core/registry.py`（沒有 `skill.toml` 掃描）或
`core/security.py`（PathPolicy 任意路徑讀寫）——只固定呼叫該 skill 已知的腳本與設定檔，
不開放任意路徑參數。

### 未來方向 (尚未實作)：多節點 Workflow 架構

尚未實作，先記錄設計方向。目標：把電郵收集整理、文案產出、Teams 訊息建立、節點狀態檢查
這類可重複使用的工作，各自做成一個節點，供不同流程組合引用。

#### 三種專案架構的選擇

| 架構 | 做法 | 取捨 |
|---|---|---|
| ① 各自 venv | 每個節點是一個 skill，依賴重的（`pywin32`、Graph SDK）用自己的 `.venv`，比照 `10-mail-read` 走 `skill_runner.py` 開子行程 | 依賴互相隔離，不怕衝突；但每次呼叫要開子行程，節點間資料只能靠 JSON／檔案傳遞 |
| ② 共用一個 venv | 所有節點都是 `mcp-server` 自己 venv 裡的函式 | 呼叫快、可直接傳物件；但節點一多，依賴集合會像 04-excel-grading 那樣擠在一起，版本衝突風險上升 |
| ③（建議）① + 共用節點協定 | 節點照①各自是 skill，依賴重的獨立 venv、輕量的 in-process；統一一套 JSON in/out 的「節點協定」 | 兼顧隔離與開發彈性，延續現有 grading／mail_read 並存的模式，不用重寫架構 |

#### 兩種 workflow 建置方式

| 情境 | 適用時機 | 建置方式 |
|---|---|---|
| A. 固定排程 | 流程順序固定，不需要 Claude 臨場判斷（例如每天收信→整理→發 Teams） | 新增 `workflows/<name>/workflow.json`（列出步驟：哪個 skill、哪支腳本、什麼參數）＋通用的 `run_workflow.py`，依序呼叫 `skill_runner.run_script()`。比照 `10-mail-read/jobs/daily.json` 的模式，只是從「單一 skill 內的多個 job」升級成「跨 skill 的多個步驟」 |
| B. 對話觸發 | 使用者直接說「跑一次每日摘要」，或需要 Claude 臨場決定下一步 | 比照 `mail_read` 新增 `toolkits/workflow.py` ＋ `servers/workflow/`，把 `workflow.json` 包成一個 MCP tool（例如 `wf_run_daily_digest`），內部呼叫情境 A 的 `run_workflow.py` |

兩者可以並存：A 是流程定義＋執行引擎，B 只是在外面包一層 MCP tool。

### Roadmap（尚未實作）

| 模組 | 用途 | 何時做 |
|---|---|---|
| `runtime/auth.py` | HTTP token → 使用者 ID，寫入稽核 log 的 `user` 欄位 | IIS 對外開放前（目前只綁 127.0.0.1） |
| `core/masking.py` | log 與回傳內容的姓名／工號遮罩 | 外訓 server 上線前 |
| `core/jobs.py` + `toolkits/jobs.py` | 批次評分佇列：job_submit / job_status | 一次評分量超過 MCP 逾時時 |
| 05–07 各自的 `engine/`（docx／pptx／pbix），extras `powerbi` / `http` | 05–07 評分 | 05–07 開發時 |
