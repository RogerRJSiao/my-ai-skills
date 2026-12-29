# 🤖 My AI Skills Hub

> 集中管理所有 AI 自動化技能小專案的 GitHub 倉庫。
> 每個 Skill 專案皆為獨立資料夾，可單獨複製指令交給 AI 一鍵執行。

---

## 📂 Skill 清單

| # | 資料夾 | 說明 | 觸發關鍵字（範例） | 狀態 |
|---|--------|------|------------------|------|
| 01 | [01-credit-card-rewards-xlsx](./skills/01-credit-card-rewards-xlsx/) | 信用卡優惠 PDF → Excel 整理工具，萃取商家回饋資訊並輸出統一格式 `.xlsx` | 信用卡優惠、回饋整理 | ✅ 可用 |
| 02 | [02-pbi-version-management](./skills/02-pbi-version-management/) | Power BI (`.pbix`) 版號判斷、檔名規則與 CHANGELOG 維護，含常見疏漏檢查清單 | pbix 版控、更新 changelog | ✅ 可用 |
| 03 | [03-improvement-proposal-draft](./skills/03-improvement-proposal-draft/) | 「改善提案表」撰寫與檢查，將技術素材轉為非技術主管看得懂的四段式提案 | 改善提案、現狀缺失、改善內容 | ✅ 可用 |
| 04 | [04-excel-grading](./skills/04-excel-grading/) | 「S06 Excel實作」評分 SOP，批改學員作答檔（4 大題 18 小項）並寫入評分結果活頁簿 | S06、Excel實作、評分/批改 | ✅ 可用 |
| 30 | [30-slide-capture-pdf](./skills/30-slide-capture-pdf/) | 開啟簡報網址，本機 Selenium 自動逐頁截圖並用 Pillow 合併成 A4 PDF；網址由使用者提供，無預設值 | 簡報截圖、簡報轉 PDF、自動翻頁截圖 | ✅ 可用 |
| 31 | [31-file-pdf-read](./skills/31-file-pdf-read/) | 多頁 PDF 逐頁轉成 Markdown，本機 pypdf/pdfplumber 執行；每頁檔頭標註檔名、來源路徑與頁碼，供文案素材或 RAG 向量資料庫前驅文件使用；圖表/圖片頁預設用本機 OCR（RapidOCR）自動判讀，必要時再由 Claude 直接讀圖覆核 | 讀 PDF、PDF 轉逐頁文字、PDF 圖表讀成文字、PDF 放進向量資料庫 | ✅ 可用 |
| 10 | [10-mail-read](./skills/10-mail-read/) | 唯讀讀取公司 Outlook 信箱特定主旨的郵件，本機 COM 腳本為主、M365 連接器為備援；10–19 留給電郵處理 skill | 讀取郵件，未來可設為排程 | ✅ 可用 |
| 15 | [15-mail-write](./skills/15-mail-write/) | 在公司 Outlook 建立郵件草稿（只建草稿，不寄出），其他電郵 skill 要建草稿時也呼叫它 | 單次撰寫電郵、建立草稿 | ✅ 可用 |
| 41 | [41-audio-transcribe](./skills/41-audio-transcribe/) | 音訊轉逐字稿，本機 faster-whisper 離線執行；來源可直接用絕對路徑指定或放進 `input/`，逐字稿存 `output/` | 音訊轉逐字稿、聽打錄音 | ✅ 可用 |
| 51 | [51-video-transcribe](./skills/51-video-transcribe/) | 影片／音訊轉逐字稿，本機 faster-whisper 離線執行；影片放 `input/`，逐字稿存 `output/` | 影片轉逐字稿、聽打錄影／錄音 | ✅ 可用 |
| 80 | [80-background-check](./skills/80-background-check/) | 講者/合作對象的公開資料背景調查：Bing 搜尋、商工登記與專利檢索，由 Claude 判斷同名同姓並寫摘要，產出查詢紀錄與 profile | 公眾人物背景調查、講者經歷文字整理 | ✅ 可用 |
| 90 | [90-dx-copywriter](./skills/90-dx-copywriter/) | 數位開箱日 Office Hour 文案產生器：摘要歷次通知信，依場次規劃表與逐字稿寫新一集文案，套 15 的兩種模板建 Outlook 草稿 | 開箱日活動文案生成、電郵草稿建立 | ✅ 可用 |
| C1 | [C1-claude-code-usage](./skills/C1-claude-code-usage/) | 統計單一電腦 Claude Code 各模型的 token 用量、API 牌價換算金額，歸檔到歷史檔，並留下執行紀錄。另外，也能產出「Claude Code 用量儀表板」，直接在本地端瀏覽器讓用量歷史檔、計價檔變得可視化 | Claude Code 用量、token 統計、歷史檔整理 | ✅ 可用 |

---

## 🔌 MCP Server（`mcp-server/`）

部分 Skill 的確定性步驟（讀檔、計分、寫結果檔）另外包成 MCP tools，放在獨立的
Python 套件 [`mcp-server/`](./mcp-server/)，不會被打包進 `.skill`。評分規則本身（engine）放在各 skill 的
`engine/`，server 依 `skill.toml` 的 `engine_path` 載入。

Skill 只要在資料夾放一份 `skill.toml`（宣告 domain、檔案格式、評分 engine 與 `engine_path`），
對應 domain 的 server 就會自動提供它，不必改 server 程式。另有「純 script、無 engine」的 server：
不走 domain/`skill.toml` 自動掛載，而是整個 skill 的腳本直接包成固定的 tools。

| Server | 模式 | Domain | Tools | 目前的 skills |
|---|---|---|---|---|
| `kd-grading-internal` | domain-based | 內訓 | `gi_list_skills`、`gi_get_rubric`、`gi_list_submissions`、`gi_inspect_submission`、`gi_grade_submission`、`gi_write_results` | 04-excel-grading（05-word-grading、06-ppt-grading 規劃中，資料夾已建立尚無內容） |
| `kd-mail-read` | 純 script | — | `mail_run_daily`、`mail_run_weekly` | 10-mail-read |
| `kd-mail-write` | 純 script | — | `mail_run_draft` | 15-mail-write |
| `kd-dx-copywriter` | 純 script | — | `dx_copywriting_prepare`、`dx_copywriting_publish` | 90-dx-copywriter |
| `kd-background-check` | 純 script | — | `background_person_check` | 80-background-check |

在本 repo 用 Claude Code 開發時，根目錄的 `.mcp.json` 會自動載入上表五個 server（需先設定環境變數 `KD_MCP_REPO`）。
兩種模式的差異、安裝與使用方式見 [`mcp-server/README.md`](./mcp-server/README.md)。

```
my-ai-skills/
├─ skills/            ← 只放 skill（評分類各有 skill.toml）
├─ mcp-server/        ← 獨立的 Python 套件（kd_mcp）
│  └─ src/kd_mcp/  ← core / runtime / toolkits / servers
├─ tools/build_skill.py ← 把一個 skill 打包成 .skill
├─ .mcp.json          ← Claude Code 自動載入 mcp-server 的五個 server
└─ .gitlab-ci.yml     ← skills/ 有變更時，用 build_skill.py 打包各 skill
```

---

## 🚀 快速開始

1. 進入任一 Skill 資料夾，閱讀該資料夾的 `README.md`
2. 依需求選擇使用方式：
   - **Claude.ai**：用 `python tools/build_skill.py <編號>`（例如 `04`）打包成 `dist/<name>.skill` 後上傳（Settings → Features → Skills）。
     打包後也會把 skill 檔案複製到另一個做版本管理的 git repo：預設目的地寫在該 skill 的
     `skill.toml` `[publish] copy_to`（例如 04 是 `D:\【git_rjsiao】\git_skill\s06_evaluation\excel_eval`），
     可用 `--copy-to <資料夾>` 或 `tools/local_config.json`（本機設定，不進版控，
     `{"copy_to": {"<skill 資料夾名>": "<目的地>"}}`）改掉；目的地在這台機器上不存在（例如 CI）時只打包，
     `--no-copy` 也只打包
   - **Claude Code**：將資料夾複製到 `~/.claude/skills/` 或專案的 `.claude/skills/`
   - **其他 AI**：把 `SKILL.md` 全文貼給 AI，並附上指令「請依照此 Skill 執行」
3. 在本機執行含 Python 腳本的 Skill（01、04、10、15、30、31、41、51、80、90）前，依該 Skill README 的「環境建置」在 Skill 資料夾建立 `.venv` 並安裝依賴（01、04 用 `requirements.txt`，10、15、30、31、41、51、80、90 用 Poetry）
4. 提供素材（PDF、pbix 截圖、技術資料、學生 `.xlsx` 等），AI 即依 Skill 流程產出結果

---

## 📂 各類檔案在 AI 提示詞中的角色對照

| 檔案 / 資料夾 | 在 AI 提示詞（Prompt）中扮演的角色 | 範例 |
|--------------|----------------------------------|------|
| `SKILL.md` | **System Prompt（系統設定）**。定義 AI 的專家身份、觸發條件、核心工作流（Pipeline）與思考邏輯。 | 所有 Skill |
| `references/*.md` | **Knowledge Base / Data Constraints（知識庫與資料約束）**。欄位規則、同義詞對照、檢查細則等，限制 AI 不可瞎編。 | `column_rules.md`、`merchant_normalize.md`、`changelog_template.md`、`scoring_checks.md` |
| `assets/` | **Templates / Fixed Inputs（輸出範本與固定資產）**。輸出格式範本、評分標準、標準解答等。 | `template_spec.md`、04 的 `01_template/S06_excel_scoring_criteria_v1.xlsx`、`03_results/temp_S06_單科_評分結果yyyymm_v1.xlsx` |
| `scripts/` | **Tools（可執行工具）**。讓 AI 呼叫的腳本，負責產出檔案或整理資料夾。 | `build_xlsx.py`、`init_batch.py` |
| `engine/` | **評分引擎**。萃取客觀事實、計分、寫單科評分結果；skill 與 MCP server 共用。 | 04 的 `extract_submission.py`、`score_submission.py` |
| `skill.toml` | **中繼資料**。domain、課程代碼、engine、assets 路徑；MCP server 與 04 的 scripts 會讀取。 | 04 |
| `examples/` | **Few-Shot（範例）**。真實案例，作為 AI 歸納寫法與規則的依據。 | 03 的歷年改善提案 |
| `docs/` | **給人讀的操作手冊**，不直接餵給 AI。 | 03 的 `改善提案撰寫操作建議.md` |

---

## 📋 專案規範

- 每個 Skill 必須包含：`README.md`、`SKILL.md`
- 選配：`references/`、`scripts/`、`assets/`、`sample-data/`、`examples/`、`docs/`
- 輸出的 `.xlsx` 不納入版控（`outputs/` 已加入 `.gitignore`）
- `assets/*.xlsx` 為輸出範本，**納入版控**（`.gitignore` 已豁免）；assets 子資料夾的規則寫在該 skill 自己的 `.gitignore`（例如 04）
- `sample-data/*.pdf` 不納入版控（避免上傳銀行原始資料）
- 有 Python 腳本的 Skill，依賴管理方式自選，但都要鎖住版本：
  - `requirements.txt`：每個套件寫版本範圍（例如 `openpyxl>=3.1,<4`），用 `python -m venv .venv` 建環境
  - Poetry：`pyproject.toml` + `poetry.lock` + `poetry.toml`（`virtualenvs.in-project = true`），三個都進版控
- 虛擬環境一律建在該 Skill 資料夾的 `.venv`（不進版控，打包時排除），不要把套件裝進系統 Python
- 建置步驟寫在該 Skill README 的「環境建置」段落；`SKILL.md` 的指令寫 `python …`，並註明本機執行時用該 Skill 的 `.venv`
- 資料夾命名：`{兩位數編號}-{skill-name}`，`SKILL.md` 一律放在 Skill 資料夾根目錄

---

## 🗂️ 版控規則說明

```
納入版控   ✅  skills/**/assets/*.xlsx              （輸出範本、評分標準等固定資產）
納入版控   ✅  所有 .md、.py、.txt、.png
納入版控   ✅  skills/**/sample-data/bank_*.pdf      （公開優惠頁，無個資）
納入版控   ✅  skills/**/references/*.pdf            （AI 對話紀錄等參考文件）
排除版控   ❌  outputs/*.xlsx、sample-data/*.pdf      （本地產出、原始資料；bank_ 開頭除外）
排除版控   ❌  skills/**/scripts/local_config.json    （本機資料根目錄設定）
排除版控   ❌  各 skill 內含個資或本機產出的資料夾     （如 input/、output/、src/、assets/02_work/ 等，只留範例檔與 .gitkeep）
```

個別 skill 的例外規則（哪些資料夾要排除、哪些範例檔要保留）寫在該 skill 自己的 `.gitignore`，不在此重複列舉。

---

## 🔧 疑難排解

### SSL 憑證錯誤 (開發階段、部署階段)

在公司網路（有 SSL 攔截的 proxy）下執行 `pip install` 或 `poetry install`，可能出現：

```
SSLError(SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate in certificate chain'))
```

主因是公司內網的 proxy 用了自簽憑證，置換來自外部機構的憑證 (如 pypi.org)，造成 Python/Poetry 預設的憑證清單不認得自簽憑證而 SSL 報錯。

解法是取得公司的根憑證，設定這 2 個環境變數指向它：
> - `REQUESTS_CA_BUNDLE`
> - `SSL_CERT_FILE`

這兩個是 Python 生態系的慣例變數，不是某個特定腳本寫死去讀的，而是很多工具的底層 HTTP/SSL 函式庫（如 `requests`、標準 `ssl` 模組）會自動檢查它們，`pip`、`poetry` 等工具因此也會受惠。

**設成 Windows 使用者環境變數（只設定一次，對所有專案、終端機都永久有效）：**

PowerShell（不需系統管理員權限）：

```powershell
[Environment]::SetEnvironmentVariable("REQUESTS_CA_BUNDLE", "<你的 CA 憑證檔路徑>", "User")
[Environment]::SetEnvironmentVariable("SSL_CERT_FILE", "<你的 CA 憑證檔路徑>", "User")
```

或用 GUI：「設定」→ 搜尋「編輯系統環境變數」→「環境變數」→ 在「使用者變數」區塊按「新增」，依序新增上面兩個變數。

設定後，**務必重開終端機**（含 VS Code 內建終端機）才會生效。

若只是想測一次、不想永久設定，也可以只在單次指令前加上：

```powershell
$env:REQUESTS_CA_BUNDLE = "<你的 CA 憑證檔路徑>"
$env:SSL_CERT_FILE = "<你的 CA 憑證檔路徑>"
poetry install
```
