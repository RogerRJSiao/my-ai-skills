---
name: mail-write
description: 在使用者公司 Outlook 建立郵件草稿（唯建草稿，不寄出）。當使用者要「幫我寫一封信」「建一個草稿」「寫信給某某」時使用；寄出一律由使用者自己在 Outlook 裡按，本 skill 不呼叫 Send()。需要引用某封舊信內容時，先呼叫 10-mail-read 讀出來再放進新信內文；其他編號 10-19（1 字頭）的電郵 skill 子專案需要建草稿時也呼叫這個 skill。
---

# 建立 Outlook 郵件草稿（不寄出）

## 能做 / 做不到

| 能做 | 做不到 |
|---|---|
| 建立新郵件草稿：收件者／副本／密件副本、主旨、純文字或 HTML 內文、附件（限定副檔名與大小） | 寄出（本 skill 完全不呼叫 `Mail.Send()`） |
| 存草稿用指定寄件帳號（`.env` 的 `MAIL_ACCOUNT`） | 回信／轉寄既有信件（保留原信串）——留給之後的 skill |
| 先 `--dry-run` 預覽，確認無誤再真的建立 | — |

## 用法

```
python scripts/write_mail.py --to a@x.com [--to b@y.com] [--cc ...] [--bcc ...]
                              --subject "主旨" (--body "內文" | --body-file path.txt | --html-body-file path.html)
                              [--attach path1] [--attach path2]
                              [--dry-run]
```

### 通用範本腳本（任意 `{{...}}` 範本）

`draft_default_mail.py` 是預設款（標準格式）的電郵，不用 `--template` 時預設套
`templates/temp_default_mail.txt`：

```
python scripts/draft_default_mail.py --to a@x.com --subject "主旨" \
       --var 收件人="王小明" --var 事項說明="…" --var 寄件人="資訊部" --dry-run

python scripts/draft_default_mail.py --template templates/其他範本.html --to a@x.com --subject "主旨" \
       --var 標題="…" --dry-run
```

- `--var 名稱=值` 可重複，名稱要跟範本裡的 `{{名稱}}` 一致；範本還有沒代換到的佔位符會直接報錯中止，不建立草稿。
- 範本副檔名是 `.html` 就當 HTML 內文、`.txt` 就當純文字內文。
- 同樣是 `write_mail.py` 的薄包裝，只建草稿不寄出。

### 數位開箱日 Office Hour 專用腳本

這封信是定期發送的活動通知（對應 `10-mail-read` 的 `kd01_info_dx_by_workshop` 類別），已經固定成兩個專用腳本，
只需要填每次會變的欄位（日期、影片標題、講者等），收件者群組、主旨格式、信件骨架都是預設值：

```
python scripts/draft_dx_promotion_v1.py --date 2026-12-25 --topic-intro "…" --video-title "…" \
       --speaker "…" --speaker-bio "…" --video-desc "…" --tags "#…" --dry-run
python scripts/draft_dx_promotion_v2.py --date 2026-12-25 --topic-intro "…" --video-title "…" \
       --speaker "…" --speaker-bio "…" --video-desc "…" --tags "#…" --dry-run
```

- v1：HTML 表格／綠色主題，版面對應 2026/11/20 實際寄出的「📢【數位開箱日 Office Hour】…」那封信，含講者／tags（`templates/temp_dx_promnotion_v1.html`）。
- v2：HTML 深藍橫幅／色塊卡片／圓角，版面完全採用「RE 測試電郵_數位開箱日報名通知 gemini HTML版本」那封信的設計，含講者／tags，文末含資源連結與年度（`templates/temp_dx_promnotion_v2.html`）。
- 收件者／副本與活動時間地點等固定不變的基本資訊維護在 `jobs/dx_promotion_basic.json`，v1/v2 共用；要調整改這個檔案就好，不用改程式碼。各參數仍可用 `--to`／`--cc`／`--time`／`--location`／`--signup-url` 等覆蓋，`--subject` 覆蓋預設主旨；其餘參數見 `--help`。
- 這兩個腳本是 `write_mail.py` 的薄包裝：實際建草稿／記錄／讀取 `.env` 帳號都呼叫 `write_mail.py` 裡的函式，不重複邏輯。

#### 定期跑：用設定檔批次建草稿

每次要發新一集時，不用自己組一長串參數：編輯 `jobs/dx_promotion_v1.json`／`v2.json` 的 `params`
（date／topic_intro／video_title／speaker／speaker_bio／video_desc／tags），存檔後執行：

```
python scripts/run_jobs.py              # 跑 jobs/ 下所有設定檔
python scripts/run_jobs.py --dry-run     # 只預覽，不建草稿
```

`required` 列的欄位都有填才真的呼叫對應的 `script`（`draft_dx_promotion_v1.py`／`v2.py`／`draft_default_mail.py`）
建草稿；每次執行都會建立新草稿，不會跟上次內容比對。`params.subject` 裡可以寫 `{{date}}`，會自動換成
`params.date` 格式化後的日期，不用手動跟著 `date` 同步改第二次；整個留空則沿用腳本自己算的預設主旨格式。
`params` 的值可以是陣列（轉成多個同名參數，例如多個收件者）；`vars` 這個 key 是物件，轉成多個 `--var`
給 `draft_default_mail.py`（見 `jobs/default_mail.json`）。同樣只建草稿，不寄出。

本機執行時，`python` 一律用本 skill 的虛擬環境：`poetry run python scripts/...`（或 `.venv\Scripts\python.exe`）。
沒有 `.venv` 時先執行 `poetry install`（見 README「環境建置」）。

| 參數 | 說明 |
|---|---|
| `--to` / `--cc` / `--bcc` | 收件者 email，可重複；`--to` 至少一個 |
| `--subject` | 主旨（必填） |
| `--body` / `--body-file` | 純文字內文，擇一必填；`--body-file` 讀 UTF-8 檔案 |
| `--attach` | 附件路徑，可重複；只接受 `.docx .pptx .xlsx .pdf .jpg .jpeg .png`，單檔上限 15MB，超過或副檔名不符會直接報錯、不建立任何草稿 |
| `--dry-run` | 只印出將建立的內容（帳號／收件者／主旨／內文／附件），不呼叫 Outlook、不建草稿 |

## 寄件帳號

讀 skill 資料夾的 `.env`（複製 `.env.example`，已被根目錄 `.gitignore` 排除，不進版控）：

```
MAIL_ACCOUNT=you@example.com
```

對應 Outlook 設定檔裡已加好的帳號（依 SMTP 位址比對，大小寫不分）；`.env` 沒設定或找不到對應帳號時：
- 沒設定 `MAIL_ACCOUNT`：用 Outlook 預設帳號建草稿。
- 設定了但在這台 Outlook 的設定檔裡找不到：直接報錯中止，不建立草稿（避免寄錯帳號）。

## 流程

1. 整理收件者／副本／主旨／內文／附件，先加 `--dry-run` 印出完整預覽給使用者看。
2. 使用者確認無誤後，去掉 `--dry-run` 真的建立草稿。
3. 回覆使用者：草稿已建立在哪個資料夾、哪個帳號，請自行到 Outlook 檢查後按寄出——**不要宣稱「已經寄出」**。
4. 要引用舊信內容（回覆對象的原文、附件清單等）時，先呼叫 `10-mail-read` 讀出來，再整理進這封新信的內文；不要重寫讀信邏輯。
5. 有現成格式可套用時，先看 `templates/` 有沒有合適的範本：讀出內容、把所有 `{{...}}` 佔位符代換成實際文字後再使用；範本本身沒有程式邏輯，純文字檔。

## 注意

- 本 skill 任何情況下都不呼叫 `Mail.Send()`；如果使用者要求「直接寄出」，說明目前只能建草稿，請使用者自己到 Outlook 按寄送。
- 附件白名單與 15MB 上限是寫死的安全限制，不要為了通過而繞過（例如改副檔名）。
- 信件內容、收件者是使用者資料，不要存進 memory；`output/_logs/` 只記時間／帳號／收件者／主旨／附件檔名，不記內文。
- Outlook 沒開時會在背景啟動；跳出程式存取提示時，請使用者自己在 Outlook 允許，不要代按。
