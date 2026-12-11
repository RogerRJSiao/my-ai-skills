# 10-mail-read

讀取公司 Outlook 信箱中特定主旨的郵件（唯讀）。1 字頭（10–19）的 skill 都是電郵處理，草稿、文案等 skill 需要讀信時呼叫這個。

| 順序 | 來源 | 說明 |
|---|---|---|
| 1 | 本機 Outlook（`scripts/read_mail.py`，COM） | 這台電腦有 Outlook 桌面版時用 |
| 2 | Microsoft 365 連接器（`outlook_email_search`） | 腳本不能用時，由 Claude 在對話中呼叫；需先在 claude.ai 設定 → Connectors 連接 |

## 需求

- Windows + Outlook 桌面版（已設定帳號）
- `pip install pywin32`

## 用法

```powershell
# 先切到這個 skill 的目錄，腳本路徑才對得上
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
| `--subject` | 主旨關鍵字（必填） | — |
| `--exact` | 主旨完全相同 | 包含 |
| `--folder` | `inbox` / `sent` / `drafts` / `deleted` / `all`（整個信箱，預設跳過下表的資料夾） | `inbox` |
| `--include-all` | 搭配 `--folder all`：連下表跳過的資料夾也搜（例如找誤刪的信） | 否 |
| `--days` | 最近 N 天 | 30 |
| `--limit` | 最多幾封 | 20 |
| `--exclude` | 排除主旨含此文字的信（可重複） | 不排除 |
| `--body` | 附純文字內文 | 否 |
| `--json` | JSON 輸出 | 否 |
| `--out` | 寫到檔案：相對路徑放在 `output/`（不進版控），`{date}`＝讀取日期 yyyymmdd、`{time}`＝讀取時間 hhMMss，`.md`／`.json`／其他決定格式，不覆寫 | 印在終端機 |

## `--folder` 對應的系統資料夾代號

指定單一資料夾時只搜該資料夾本身，不含子資料夾；要連子資料夾一起搜，用 `--folder all`。

| `--folder` 值 | 代號 | 電郵信箱中的目錄名稱（中文顯示） |
|---|---|---|
| `inbox` | 6 | 收件匣 |
| `sent` | 5 | 寄件備份 |
| `drafts` | 16 | 草稿 |
| `deleted` | 3 | 已刪除的項目 |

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
