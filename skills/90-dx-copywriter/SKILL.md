---
name: dx-copywriter
description: 數位開箱日 Office Hour 的文案產生器：讀 10-mail-read 抓下來的歷次活動通知信做摘要，再依 src/ 的場次規劃表（plan_workshops.csv）與該場的影片逐字稿、講義寫出新一集的文案，套 15-mail-write 的 v1、v2 兩種 HTML 模板各建一封 Outlook 草稿（只建草稿，不寄出）。當使用者說「寫這週開箱日的文案」「寫 Y26_99 場的文案」「把文案 JSON 的欄位補上」「幫我寫數位開箱日的信」「整理歷次放映過的影片」「用這份資料寫開箱日公告」時使用。
---

# 90-dx-copywriter：數位開箱日文案摘要與生成

本 skill 只負責**文案**（摘要＋撰寫）。讀信交給 `10-mail-read`，建草稿交給 `15-mail-write`；不要在這裡重寫讀信或建草稿的邏輯。

## 用 MCP（kd-dx-copywriter）

有 `dx_copywriting_prepare`／`dx_copywriting_publish` 兩個 tool 時（例如在 Claude Desktop），用它們取代下面的指令；規則一樣照本檔與 [references/copy_style.md](references/copy_style.md)：

1. `dx_copywriting_prepare(session)`：`stage="need_fields"` 時，依回傳的 `materials`（風格指南、逐字稿、講義、講者、最近幾集範例）寫四個欄位。
2. `dx_copywriting_prepare(session, video_desc=…, tags=…, topic_intro_v1=…, topic_intro_v2=…)`：有 `warnings`／`errors` 就改好，帶 `overwrite=true` 再呼叫，直到 `stage="ready"`；把 `preview_md` 給使用者確認。
3. `dx_copywriting_publish(session, dry_run=true)`：`stage="dry_run_ok"` 才給使用者看結果，**使用者確認後**才 `dx_copywriting_publish(session, dry_run=false)`。
4. `stage="draft_failed"` 時不會備存；看 `archive.drafts_created`，只用 `only="v1"`／`"v2"` 重試缺的那封，不要整個重跑（會多建一封重複草稿）。

`dx_copywriting_publish` 會在文案不完整、有字數／標籤警告時直接擋下，兩封草稿都建好才備存；建草稿與備存是同一步，備存後要改文案得從 `output/dx_copy_<時戳>/` 把素材搬回 `src/`，並清空規劃表的「文案歸檔位置」。

## 一鍵寫文案（預設做法）

使用者要「寫某一場的文案」或「把 copy JSON 的欄位補上」時，**一路做完第 0–3 步，中間不停下來問**，做完才回報：

1. 決定場次：使用者有說就用；沒說時，規劃表裡「文案歸檔位置」空白的場次只有一場就用那場，有好幾場才問。
2. 第 0 步 `context --session <場次>`：`output/` 已經有 history 檔、而且是今天產生的就略過，不要重複產生。
3. 第 1 步 `dx_source_check.py --session <場次>`：有 `[FAIL]` 才停下來，請使用者補檔；只有 `[WARN]` 照常往下。
4. 第 2 步讀素材、第 3 步填 `output/copy_<yyyymmdd>.json` 的空欄位（`video_desc`、`tags`、`topic_intro_v1`、`topic_intro_v2`）。
   **已經有內容的欄位不要覆蓋**；使用者說「重寫」才整份重寫。`speaker`、`speaker_bio` 空白時重跑第 1 步不會補（檔案已存在），改用 `format_speaker` 的規則照 `speaker.json` 填。
5. `dx_source_check.py --copy output/copy_<yyyymmdd>.json`（不加 `--session`，避免檢查次數多加）：有 `[WARN]` 就自己改到沒有警告，最多改兩輪。
6. `dx_mail_copy.py preview output/copy_<yyyymmdd>.json --session <場次>`，產生電郵內文 MD。
7. 回報：四個欄位的內容與字數、素材之間說法不一致而沒寫進去的地方、MD 的路徑。**到這裡停下來**，等使用者確認後才做第 4 步 `apply`、第 5 步建草稿。

## 流程

### 0. 取得歷次信件並做摘要

```powershell
cd skills/90-dx-copywriter
python scripts/dx_mail_copy.py context --session 3
```

- 自動找 `skills/10-mail-read/output/kd01_info_dx_by_workshop/` 底下**最新**的 `.md`（依修改時間），
  排除測試信（`[TEST]`、`【測試文件】`），同一集的原信與轉寄合併，整理成
  `output/history_<yyyymmdd_hhMMss>.md`（每集的日期、影片、講者、簡介、標籤、活動說明）。
- 同時印出「下一集建議日期」（最近一集 +7 天）、該場在規劃表的整列資料、主講者、逐字稿／講義在不在，以及 `src/` 的檔案清單。
  `--session` 是 `src/plan_workshops.csv` 的「場次」，不知道是哪一場時先問使用者；規劃表還沒準備好時可以先不加 `--session`，只做摘要。
- 找不到郵件檔時會直接中止，先請使用者讀信：呼叫 MCP `mail_run_weekly`，
  或在 `skills/10-mail-read` 執行 `poetry run python scripts/run_weekly.py`。

使用者只要「摘要」時，讀 history 檔回答即可（例如「列出今年放映過的 AI Agent 主題」），不用往下做；要寫文案才接著做第 1 步。

### 1. 檢查資料來源

```powershell
python scripts/dx_source_check.py --session 3
```

`--session` 用第 0 步的同一場。逐項列出 `[OK]`／`[FAIL]`／`[SKIP]`，結束代碼是失敗項目數：

| 項目 | 失敗時 |
|---|---|
| 10-mail-read 的郵件檔（kd01 底下最新的 `.md`） | 一份都沒有（取資料夾裡最新的一份，不檢查新舊） |
| 第 0 步的歷次摘要（加 `--session` 才檢查；`output/` 最新的 `history_*.md`） | 一份都沒有（請先做第 0 步） |
| 場次規劃表 `src/plan_workshops.csv` | 不存在、不是 UTF-8／Big5、缺欄位 |
| 主講者 `src/speaker.json`（不需要 `--session`） | 不存在、JSON 壞掉、最外層不是物件、`full_name`／`job_title` 空白、`nick_name` 不是字串、`experiences` 不是字串清單 |
| 該場（加 `--session` 才檢查） | 找不到或重複、必填欄位空白、預定日期看不懂、線上同步不是 `Y` 或空白 |
| 該場的逐字稿、講義（見第 2 步） | 逐字稿不存在；講義有填檔名卻不存在（沒填檔名又沒有 `handout.md` 只算略過） |
| 15-mail-write 的範本 job（`dx_promotion_v1/v2.json`） | 不存在、JSON 壞掉、沒有 `params`、`script` 指到的腳本不存在 |
| 15-mail-write 的 HTML 模板（`templates/temp_dx_promnotion_v1/v2.html`） | 不存在、不是 UTF-8、沒有 `<html>`、沒有任何 `{{...}}` 佔位符 |
| 文案 JSON（加 `--copy output/copy_xxx.json` 才檢查） | 缺必填欄位、`date` 不是 `yyyy-mm-dd`、和該場的預定日期不同、`speaker` 沒有包含 `speaker.json` 的 `full_name`、`speaker_bio` 沒有包含 `job_title` |

有指定 `--session` 且找到該場時，回寫規劃表該場：「原檔檢查次數」+1；「歷次電郵檔名」填入第 0 步產生的 history 檔名（`output/` 有好幾份時取最新的一份，和原本的值不同才改）。
同時建立文案草稿 `output/copy_<預定日期 yyyymmdd>.json`（給第 4 步 `apply` 用，再交給 15-mail-write）：`date`、`video_title`、`speaker`、`speaker_bio`（`job_title` 接 `experiences` 前兩項）由規劃表與 `speaker.json` 帶入，其他欄位留空；檔案已存在就不覆蓋。
`dx_mail_copy.py` 的 `apply`／`archive` 也會呼叫同一套檢查，失敗時只印出原因，不會產出任何檔案。

### 2. 讀這次的場次資料與素材（`src/`）

| 檔案 | 必有 | 內容與用途 |
|---|---|---|
| `plan_workshops.csv` | 是 | 場次規劃表（沒有時請使用者從 `plan_workshops.example.csv` 複製一份來填），一列一場，跨集共用（archive 不會搬走）。欄位：場次、預定日期、活動種類、活動全名、地點、線上同步、主辦者、影片全名、逐字稿檔名、講義文字檔名、歷次電郵檔名、原檔檢查次數、文案生成次數、文案歸檔位置。日期、地點、影片名稱以這份為準 |
| `speaker.json` | 是 | 這一集的主講者，只有一位，每集改這份（不進版控；沒有時請使用者從 `speaker.example.json` 複製一份來填，範本本身不改）。欄位：`full_name`、`nick_name`（可空）、`job_title`、`experiences`（字串清單，最重要的排前面）。`speaker`／`speaker_bio` 以這份為準 |
| 影片逐字稿 | 是 | 檔名看該場的「逐字稿檔名」，空白時是 `transcript.md`。影片簡介、標籤、活動說明的主要依據 |
| 影片講義文字 | 選填 | 檔名看該場的「講義文字檔名」，空白時是 `handout.md`。補充重點與用詞 |

- 讀該場那一列、逐字稿、講義；`src/` 其他檔案列為「其他素材」，一樣要讀（PDF、PPTX、DOCX、XLSX 用對應的 skill 讀，圖片直接看）。
- 第 1 步有失敗就停下來，請使用者補檔或改規劃表。不要自己上網找主題。
- 「歷次電郵檔名」「原檔檢查次數」「文案生成次數」「文案歸檔位置」由腳本回寫，不要手動改，也不要拿來寫文案。
- 規劃表與逐字稿說法不一致時（例如影片名稱），以規劃表為準，並提醒使用者。

#### 新增場次

新一集還不在規劃表時（第 1 步回報「找不到場次」），用 `add-session` 加一列，不要手動編輯 CSV：

```powershell
python scripts/dx_mail_copy.py add-session --session Y27_01 --date 2027-01-07 --title "活動全名" --video "影片全名" --dry-run
python scripts/dx_mail_copy.py add-session --session Y27_01 --date 2027-01-07 --title "活動全名" --video "影片全名"
```

- 場次、預定日期、活動全名、影片全名向使用者確認，不要自己編；活動種類、地點、線上同步、主辦者沒說就沿用最後一場（`--kind`、`--place`、`--online Y|N`、`--host` 可改）。
- 先 `--dry-run` 給使用者看會新增的那一列，確認後才寫入。場次已存在時不會新增。
- `plan_workshops.csv` 不存在時會照範例的欄位建一份（這時活動種類、地點、主辦者要給）。
- 講者也要換時，接著做下面的「從背景調查帶入主講者」或請使用者改 `speaker.json`，再跑第 1 步。

#### 從背景調查帶入主講者（使用者要求時才做）

使用者說「講者用背景調查的資料」時，從 80-background-check 的 `output/bg_profiles_fetched.json` 產生 `speaker.json` 的草稿：

```powershell
python scripts/dx_mail_copy.py speaker-from-bg --name "Sam Altman"   # 省略 --name 時用 speaker.json 目前的 full_name
```

- 以姓名比對 profile 的「姓名」與「別名」，取最新一筆；同一姓名對到多個項次時會報錯，請使用者確認是哪一位，不要自己挑。
- 回傳的 `draft` 只是照欄位搬過來：`job_title` 是現職第一項，`experiences` 是其餘現職、經歷、學歷。依下列規則整理後，**和 `current` 並列給使用者確認，確認後才寫入 `speaker.json`**（`speaker.example.json` 是範本，不要改）：
  - `job_title` 縮成一個職稱（例如「OpenAI 共同創辦人暨執行長（2019年起…）」→「OpenAI 執行長」），只刪字，不加 profile 沒有的內容。
  - `experiences` 挑和這一集主題相關的排前面（`speaker_bio` 只取前兩項），括號裡的年份細節可刪；背景調查回報要再確認的項目不要放。
  - `full_name` 用 `--name` 給的寫法；profile 沒有暱稱，`nick_name` 保留 `current` 的值或留空。
- 寫入後重跑第 1 步檢查。已經建立的 `output/copy_<yyyymmdd>.json` 不會自動更新講者欄位，`speaker` 不含新的 `full_name` 時 `apply` 會擋下，請使用者決定是否覆蓋。

### 3. 寫文案

填寫第 1 步建立的 `output/copy_<yyyymmdd>.json`（`<yyyymmdd>` 是活動日期；檔案不在時重跑第 1 步，或照下面格式自己建）。已帶入的欄位先核對，留空的欄位照規則寫：`video_desc`、`tags`、`topic_intro_v1`、`topic_intro_v2`（`apply` 時兩個 topic_intro 各填進 15-mail-write v1／v2 job 的 `params.topic_intro`）；`speaker`、`speaker_bio` 已由程式帶入，不要改寫：

```json
{
  "date": "2026-12-25",
  "video_title": "影片標題（照素材原文，不要改寫）",
  "speaker": "講者姓名（有暱稱照原信寫法，例如「曾明賢 (海總理)」）",
  "speaker_bio": "講者職稱／經歷，一行",
  "video_desc": "影片簡介",
  "tags": "#標籤1 #標籤2 #標籤3 #標籤4 #標籤5",
  "topic_intro_v1": "v1 綠色表格版的活動說明",
  "topic_intro_v2": "v2 深藍橫幅版的活動說明",
  "subject": ""
}
```

寫作規則（從歷次信件歸納，以 B、C 兩期為基礎）：寫之前先讀 [references/copy_style.md](references/copy_style.md)（四步結構、字數依據、範例），再看 history 檔裡最近 3–5 集的寫法。

| 欄位 | 規則 |
|---|---|
| `date` | 該場的「預定日期」，轉成 `yyyy-mm-dd`；`apply` 會檢查兩者相同 |
| `video_title` | 該場的「影片全名」，照原文 |
| `speaker` | 程式從 `src/speaker.json` 自動帶入（`format_speaker`）：有 `nick_name` 寫成「`full_name` (`nick_name`)」，沒有就只寫 `full_name`；`apply` 會檢查有包含 `full_name`。不要手動改寫 |
| `speaker_bio` | 程式從 `src/speaker.json` 自動帶入：`job_title`，接 `experiences` 前兩項，以「、」串成一行；要換哪幾項，請使用者調整 `experiences` 的順序，不要自己改寫或美化。`apply` 會檢查有包含 `job_title` |
| `video_desc` | 約 200 字（180–220），繁體中文、台灣用語，只取材自逐字稿與講義。四步：開頭（痛點或提問）→ 講者做了什麼（具體做法、工具名）→ 整理成框架或數字 → 收尾（讓人想報名、想看）。可以像 2026-12-18 那集一樣加 2–4 個 emoji 小標條列，但不要每集都這樣 |
| `tags` | 3–5 個，`#` 開頭、空白分隔、標籤內不留空白；要有影片中提到的主題詞與技術詞，中英混用沒關係，盡量沿用歷次已出現過的標籤（例如 `#VibeCoding`、`#AIAgent`），方便同仁搜尋 |
| `topic_intro_v1` | C 期風格，一句話約 34 字（30–40）：痛點提問，接「這次的影片／這集帶你看…」，不用「這週將放映」開頭 |
| `topic_intro_v2` | B 期風格，一句話約 34 字（30–40），固定以「這週將放映」開頭，例如「這週將放映……，帶大家看……」 |
| `subject` | 留空：沿用 15-mail-write jobs 裡現有的主旨格式（含 `{{date}}`）。要改主旨才填 |

- 不重複：比對 history 檔，`video_title` 已經放映過的話，提醒使用者。
- 兩個 `topic_intro` 要寫成不同的句子，不要只差開頭幾個字。
- 字數、標籤數、v2 開頭不符合規則時，`dx_source_check.py --copy`、`preview`、`apply` 會印 `[WARN]`（不擋流程）；寫完先自己修到沒有警告，真的要保留時跟使用者說明。
- 寫好後執行 `python scripts/dx_mail_copy.py preview output/copy_<yyyymmdd>.json --session <場次>`，產生電郵內文 `output/copy_<yyyymmdd>.md`（含字數檢查表），把內容給使用者看，請使用者確認或修改。**使用者確認前不要進到下一步。**

### 4. 產生 15-mail-write 的兩個 job

```powershell
python scripts/dx_source_check.py --session 3 --copy output/copy_20261225.json   # 可選：先檢查
python scripts/dx_mail_copy.py apply output/copy_20261225.json --session 3 --dry-run
python scripts/dx_mail_copy.py apply output/copy_20261225.json --session 3
```

- 以 `skills/15-mail-write/jobs/dx_promotion_v1.json`／`v2.json` 為範本（**只讀，不改**），把文案填進 `params`，
  另存成 `skills/15-mail-write/jobs/generated/dx_copywriter_v1.json`／`v2.json`。
- 共用欄位兩份相同，`topic_intro` 各用 v1／v2 的版本；範本的 `enabled`／`script`／`required`／`params.subject` 沿用。
- 每次 apply（不含 dry-run）都會把規劃表該場的「文案生成次數」+1。規劃表在 Excel 開著時會無法寫入，請使用者先關掉。
- `jobs/generated/` 已在 15 的 `.gitignore` 排除，每次 apply 都會覆寫。
- 本機不帶參數執行 `run_jobs.py` 時只讀 `jobs/*.json`，不會跑到 `generated/`，不會多建草稿。

### 5. 建立兩封草稿（交給 15-mail-write）

先 dry-run 預覽，使用者確認後再建草稿：

- MCP（kd-mail-write）：`mail_run_draft(job="generated/dx_copywriter_v1", dry_run=true)`、
  `mail_run_draft(job="generated/dx_copywriter_v2", dry_run=true)`，確認後去掉 `dry_run` 各呼叫一次。
- 或本機：

  ```powershell
  cd skills/15-mail-write
  poetry run python scripts/run_jobs.py jobs/generated/dx_copywriter_v1.json --dry-run
  poetry run python scripts/run_jobs.py jobs/generated/dx_copywriter_v2.json --dry-run
  # 確認後去掉 --dry-run
  ```

- 每執行一次就會多建一封草稿（不會判斷是否重複），所以兩個 job 各只跑一次。
- 跑完回覆使用者：兩封草稿已建在 Outlook 草稿匣，請自己檢查排版後再按寄出。**不要說「已寄出」。**

### 6. 備存這一集

使用者確認兩封草稿沒問題後（不是建好就馬上做），先 dry-run 給使用者看要搬哪些檔案，再執行：

```powershell
python scripts/dx_mail_copy.py archive --session 3 --dry-run
python scripts/dx_mail_copy.py archive --session 3
```

建立 `output/dx_copy_<yyyymmdd_hhMMss>/`，內容：

| 檔案 | 來源 | 方式 |
|---|---|---|
| `src/` | `src/` 裡的素材（保留子資料夾） | 搬移；`plan_workshops.csv` 留在 `src/`，這裡放回寫後的副本 |
| `history.md` | `output/` 最新的 `history_*.md` | 搬移 |
| `copy.json` | `output/` 最新的 `copy_*.json`（或 `--copy` 指定） | 搬移 |
| `copy.md` | 同檔名的 `copy_*.md`（`preview` 的產出，有才搬） | 搬移 |
| `jobs/` | 15 的 `jobs/generated/dx_copywriter_v1/v2.json` | 複製 |
| `metadata.json` | 備存時間、這一集的日期／影片／講者、規劃表該列、檔案清單、當時的來源檢查結果 | 新建 |

- 所有來源檢查都要通過、已經 `apply` 過、該場的「文案歸檔位置」還是空白，才會備存；否則只印出原因，不搬任何檔案。
- 備存後把資料夾名稱（例如 `dx_copy_20261225_103000`，位於 `output/` 底下）寫進該場的「文案歸檔位置」。
- 文案還要改時不要備存：備存後逐字稿、講義就搬走了，要改得從備存資料夾搬回來，並清空「文案歸檔位置」。
- 使用者問「上次那集寫了什麼」時，看規劃表的「文案歸檔位置」，或到 `output/dx_copy_*/` 的 `metadata.json` 找。

## 圖檔

信件圖檔的格式與放置方式待使用者提供，目前兩個模板都還沒有圖片欄位。拿到規格後再補這一節，並決定要改模板，還是用 `--attach` 附加。

## 注意

- 信件內容與收件者是公司內部資料，不要存進 memory。`src/`（含 `plan_workshops.csv`）與 `output/` 都不進版控；`src/` 只有 `README.md` 與兩個範例檔（`plan_workshops.example.csv`、`speaker.example.json`）進版控。
- 不要修改 15-mail-write 的 `jobs/dx_promotion_v1.json`／`v2.json`，它們是範本；本 skill 只寫 `jobs/generated/`。
