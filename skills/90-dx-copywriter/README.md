# 90-dx-copywriter

數位開箱日 Office Hour 的文案產生器，做兩件事：

1. **摘要**：讀 [10-mail-read](../10-mail-read) 抓下來的歷次活動通知信，整理出每一集放映過的影片、講者、簡介和標籤。
2. **生成**：依 `src/plan_workshops.csv` 該場的資料與影片逐字稿、講義，寫出新一集的文案，再套 [15-mail-write](../15-mail-write) 的兩種 HTML 模板，各建一封 Outlook 草稿：
   - v1：綠色表格版，`templates/temp_dx_promnotion_v1.html`
   - v2：深藍橫幅版，`templates/temp_dx_promnotion_v2.html`

文案由 Claude 撰寫，規則寫在 [SKILL.md](SKILL.md)。兩支腳本本身不呼叫 Outlook（只有 `dx_mail_copy.py publish` 會透過 15-mail-write 的 `run_jobs.py` 建草稿）：

- `scripts/dx_source_check.py`：驗證資料來源（郵件檔、場次規劃表與該場的逐字稿／講義、主講者 `speaker.json`、15 的範本 job 與 HTML 模板、文案 JSON），可單獨執行。
- `scripts/dx_mail_copy.py`：整理歷次信件，以及以 15-mail-write 的 jobs 為範本產生這一集的 job 檔；執行前會先呼叫上面的驗證。

15-mail-write 原本的 `jobs/dx_promotion_v1.json`／`v2.json` 只當範本讀取，不會被修改；產生的 job 放在 `15-mail-write/jobs/generated/`（不進版控），所以 MCP 的 `mail_run_draft` 可以直接用。

## 需求

- Python 3.11 以上、[Poetry](https://python-poetry.org/docs/) 2.x。目前只用標準函式庫，但跟 10、15 一樣用 Poetry 建自己的 `.venv`：MCP server `kd-dx-copywriter` 用這個 `.venv` 執行腳本；之後要加第三方套件時用 `poetry add`，只裝進本 skill，不影響 mcp-server 與其他 skill。

  ```powershell
  cd skills/90-dx-copywriter
  poetry install                 # 依 poetry.lock 建立 .venv
  poetry env info --path         # 確認指向 ...\skills\90-dx-copywriter\.venv
  ```

  在已啟用其他虛擬環境的終端機（例如 mcp-server 的 `.venv`）執行時，Poetry 會沿用那個環境；先 `deactivate`，或開新的終端機再執行。
  只用標準函式庫時，下面的指令直接用 `python scripts/...` 執行也可以。
- 讀信與建草稿需要 10-mail-read、15-mail-write 的環境都已建好（各自的 `.venv`、傳統版 Outlook）。

## 流程

```mermaid
flowchart TD
    A["10-mail-read<br/>mail_run_weekly"] --> B[("output/kd01_info_dx_by_workshop/**/*.md<br/>取最新一份")]
    B --> C["dx_mail_copy.py context"]
    C --> H[("output/history_*.md<br/>歷次摘要")]
    H --> K{"dx_source_check.py --session<br/>來源都在、格式正確？"}
    S[("src/plan_workshops.csv<br/>＋speaker.json、逐字稿、講義")] --> K
    K -->|"否：印出原因後停止"| X(["補齊來源後重跑"])
    K -->|"是"| W["Claude 撰寫文案"]
    W --> J[("output/copy_yyyymmdd.json")]
    J -->|"使用者確認"| P["dx_mail_copy.py apply"]
    T[("15-mail-write<br/>jobs/dx_promotion_v1/v2.json<br/>範本，只讀")] --> P
    P --> V1[("15-mail-write<br/>jobs/generated/dx_copywriter_v1.json")]
    P --> V2[("15-mail-write<br/>jobs/generated/dx_copywriter_v2.json")]
    V1 --> D["mail_run_draft / run_jobs.py<br/>先 dry-run，確認後建草稿"]
    V2 --> D
    D --> O(["Outlook 草稿匣：兩封草稿（不寄出）"])
    O -->|"使用者確認草稿"| AR["dx_mail_copy.py archive"]
    AR --> R[("output/dx_copy_yyyymmdd_hhMMss/<br/>src/、history.md、copy.json、jobs/、metadata.json")]
```

## 用法

```powershell
cd skills/90-dx-copywriter

# 0. 歷次摘要 + 下一集建議日期 + 該場資料與 src/ 素材清單
python scripts/dx_mail_copy.py context --session 3

# 1. 檢查資料來源（結束代碼 = 失敗項目數；原檔檢查次數 +1；建立文案草稿 output/copy_<yyyymmdd>.json；加 --copy 一併檢查文案 JSON）
python scripts/dx_source_check.py --session 3
python scripts/dx_source_check.py --session 3 --copy output/copy_20261225.json

# 2. 在 plan_workshops.csv 填好該場、改好 speaker.json、放入逐字稿（與講義），請 Claude 把文案填進 output/copy_<yyyymmdd>.json
#    寫法見 references/copy_style.md；寫好後產生電郵內文預覽 output/copy_<yyyymmdd>.md（含字數檢查）
#    新一集還不在規劃表時，用 add-session 加一列（先 --dry-run 看會新增什麼）
python scripts/dx_mail_copy.py add-session --session Y27_01 --date 2027-01-07 --title "活動全名" --video "影片全名" --dry-run
#    講者查過 80-background-check 時，可先產生 speaker.json 的草稿（只印 JSON，不寫檔），確認後再改
python scripts/dx_mail_copy.py speaker-from-bg --name "Sam Altman"
python scripts/dx_mail_copy.py preview output/copy_20261225.json --session 3

# 3. 產生 15-mail-write 的 jobs/generated/dx_copywriter_v1/v2.json
python scripts/dx_mail_copy.py apply output/copy_20261225.json --session 3 --dry-run
python scripts/dx_mail_copy.py apply output/copy_20261225.json --session 3   # 文案生成次數 +1

# 4. 建草稿（先 dry-run）：在 Claude 用 MCP
#    mail_run_draft(job="generated/dx_copywriter_v1", dry_run=true)，v2 同理；或本機：
cd ../15-mail-write
poetry run python scripts/run_jobs.py jobs/generated/dx_copywriter_v1.json --dry-run
poetry run python scripts/run_jobs.py jobs/generated/dx_copywriter_v2.json --dry-run

# 5. 草稿確認沒問題後備存：素材、history、copy 搬進 output/dx_copy_<時戳>/，並寫回文案歸檔位置
cd ../90-dx-copywriter
python scripts/dx_mail_copy.py archive --session 3 --dry-run
python scripts/dx_mail_copy.py archive --session 3
```

也可以用 MCP server `kd-dx-copywriter`（設定在 repo 根目錄的 `.mcp.json`，見 [mcp-server/README.md](../../mcp-server/README.md)）的兩個 tool 完成整個流程：

- `dx_copywriting_prepare`：檢查來源、寫入文案欄位、產生電郵內文預覽（= 第 0～3 步＋preview）
- `dx_copywriting_publish`：文案完整且沒有字數／標籤警告才建兩封草稿，兩封都建好才備存（= 第 3～5 步）；預設 dry-run

本機一樣可以用指令跑這兩步，結果以 JSON 印出：

```powershell
python scripts/dx_mail_copy.py prepare --session 3                 # 欄位 JSON 用 --fields 檔案 或 --fields -（stdin）
python scripts/dx_mail_copy.py publish --session 3 --dry-run
python scripts/dx_mail_copy.py publish --session 3                 # 建草稿＋備存
```

### 範例 1：MCP 呼叫範例（Claude 桌面版）

![MCP servers 清單：kd-dx-copywriter 與其他三個 server 都已連線](images/dx_copywriter_00.png)

![dx_copywriting_prepare 回傳 ready，dx_copywriting_publish dry-run 兩封都通過，等使用者確認才建草稿](images/dx_copywriter_02.png)

![確認後建出兩封草稿並備存：v2 深藍橫幅版草稿](images/dx_copywriter_03.png)

![v1 綠色表格版草稿，活動說明、影片簡介、標籤都來自 copy JSON](images/dx_copywriter_04.png)

### 範例 2：更新活動的主講人（可叫用 80-background-check 查詢最新資訊）

> 當要更換主講人時，新的講者資料有兩種來源：
> - 先用 80-background-check 查詢新講者 (MCP 的 `background_person_check`)，再用 `speaker-from-bg` 產生講者草稿，確認後寫入；
> - 直接在 Claude 提供姓名、職稱。

![換主講人會用到的 MCP 工具](images/dx_copywriter_10.png)

![改好講者與影片簡介，dry-run 通過後等使用者確認](images/dx_copywriter_11.png)

![兩封草稿建好並備存](images/dx_copywriter_12.png)

![v2 深藍橫幅版草稿](images/dx_copywriter_13.png)

![v1 綠色表格版草稿](images/dx_copywriter_14.png)

最簡單的用法是在 Claude Code 直接說：「寫 Y26_99 場的文案」（或「把 copy JSON 的欄位補上」）。Claude 會一路做完摘要、來源檢查、填 `video_desc`／`tags`／`topic_intro_v1`／`topic_intro_v2`、字數檢查與 `preview`，中間不停下來問；已經有內容的欄位不會覆蓋。做完會停在產生 job 之前，等你確認文案後才 `apply`、建草稿。

欄位由 Claude Code 對話中的 Claude 撰寫，腳本本身不呼叫任何 AI 服務，不需要 API key。

## 文案 JSON 欄位

| 欄位 | 填到產生的 job 的 | 說明 |
|---|---|---|
| `date` | `params.date` | 活動日期 `yyyy-mm-dd` |
| `video_title` | `params.video_title` | 影片標題 |
| `speaker` | `params.speaker` | 講者 |
| `speaker_bio` | `params.speaker_bio` | 講者簡介（`job_title` 接 `experiences` 前兩項，程式帶入） |
| `video_desc` | `params.video_desc` | 影片簡介，約 200 字 |
| `tags` | `params.tags` | hashtag 列，3–5 個 |
| `topic_intro_v1` | v1 的 `params.topic_intro` | 綠色表格版的活動說明（C 期風格，約 34 字） |
| `topic_intro_v2` | v2 的 `params.topic_intro` | 深藍橫幅版的活動說明（B 期風格，「這週將放映……」，約 34 字） |
| `subject` | `params.subject` | 選填。留空就沿用範本的主旨 |

## 待補

- 圖檔：格式晚點提供，之後再決定是改模板加圖片欄位，還是以附件方式加入。

## 專案目錄架構

```
90-dx-copywriter/
├─ SKILL.md               ← Claude 的操作流程與寫作規則
├─ references/
│   └─ copy_style.md       ← 文案風格指南：四步結構、字數目標與依據、範例
├─ README.md
├─ pyproject.toml         ← Poetry 設定（目前沒有第三方依賴）
├─ poetry.toml            ← virtualenvs.in-project = true，.venv 建在本資料夾（不進版控）
├─ poetry.lock
├─ .gitignore             ← src/、output/ 的內容不進版控
├─ scripts/
│   ├─ dx_source_check.py  ← 資料來源驗證（也被 dx_mail_copy.py import）
│   └─ dx_mail_copy.py     ← context（歷次摘要）／preview（電郵內文 MD）／apply（產生 jobs/generated/）／archive（備存）
├─ src/                   ← plan_workshops.csv（跨集保留）＋這一集的逐字稿、講義；archive 搬走素材
│   └─ plan_workshops.example.csv  ← 規劃表範例（進版控），複製成 plan_workshops.csv 使用
│   ├─ speaker.example.json        ← 主講者格式範本（進版控，不改）
│   └─ speaker.json                ← 這一集的主講者（不進版控），每集改這份；speaker／speaker_bio 由此帶入
│   └─ README.md
└─ output/                ← 本機產出，不進版控
    ├─ history_*.md、copy_*.json、copy_*.md   ← 製作中的檔案
    └─ dx_copy_yyyymmdd_hhMMss/    ← archive 備存，一集一個資料夾
        ├─ src/                    ← 這一集的素材＋plan_workshops.csv 副本
        ├─ history.md              ← 當時參考的歷次摘要
        ├─ copy.json               ← 最後的文案
        ├─ copy.md                 ← preview 的電郵內文（有才有）
        ├─ jobs/                   ← 當時產生的 dx_copywriter_v1/v2.json 副本
        └─ metadata.json           ← 備存時間、日期／影片／講者、檔案清單、來源檢查結果
```
