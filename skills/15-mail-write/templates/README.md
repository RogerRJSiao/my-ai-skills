# 電郵內文範本

存放常用信件的內文範本，純文字範本給 `--body-file` 使用、HTML 範本給 `--html-body-file` 使用（見
[../SKILL.md](../SKILL.md)），或由 Claude 讀取後代入變數再傳入。

## 命名與格式

- 純文字範本：`<用途>.txt`，UTF-8。
- HTML 範本（有加粗、色彩、表格、emoji 等排版時用）：`<用途>.html`，UTF-8，單一 `<html><body>...</body></html>`，
  用 inline `style="..."` 排版，不要帶 Word 另存新檔產生的 `mso-*`、`@font-face`、`xmlns:o` 等雜訊。
- 佔位符一律用雙大括號：`{{收件人}}`、`{{日期}}`、`{{講者}}` 這類，使用時找出所有 `{{...}}` 代入實際內容。
- 範本只給「內文骨架」，實際寄送前一定要通讀一次、把所有 `{{...}}` 都代換掉——不要把沒填完的佔位符存成草稿。

## 使用方式

目前 `write_mail.py` 不做自動代入（避免過度設計），流程是：

1. Claude 挑選對應的範本檔，讀出內容。
2. 依這次要寄的對象，把 `{{...}}` 佔位符換成實際文字。
3. 代入完成的內文存成暫存檔：純文字範本用 `--body-file` 傳入（或直接用 `--body` 帶文字）；
   HTML 範本用 `--html-body-file` 傳入。一律先 `--dry-run` 給使用者確認，HTML 範本建議再實際建一次草稿、
   到 Outlook 草稿匣檢查排版無誤後才算完成。

## 範例

- `example_notice.txt`：純文字範本的最小範例。
- `temp_dx_promnotion_v1.html`／`temp_dx_promnotion_v2.html`：對應 10-mail-read 的 `kd01_info_dx_by_workshop` 類別
  （數位開箱日 Office Hour 定期活動通知）的兩種 HTML 排版，分別對應兩封實際寄出信件的版面，
  由 `scripts/draft_dx_promotion_v1.py` / `v2.py` 固定套用，見 [SKILL.md](../SKILL.md)。

```
{{收件人}} 您好：

{{事項說明}}

如有問題歡迎回信。

{{寄件人}}
```

## 新增範本

本資料夾沒有程式邏輯，純粹是檔案集合；要新增範本，直接加一個 `.txt`（純文字）或 `.html`（排版內文）檔即可，
不用改 `write_mail.py`。

## 從既有信件建立範本

要把一封已經寄過的信固定成範本時：

1. 用 Outlook 把該信另存成 `.msg`，或請使用者提供。
2. 用 `win32com`（`ns.OpenSharedItem(絕對路徑)`）讀出 `Subject`／`Body`／`HTMLBody`，整理出共通結構。
3. 把會隨每次發送而變的部分換成 `{{佔位符}}`，固定不變的部分照抄；HTML 要去掉 Word 產生的雜訊樣式。
4. 存成這個資料夾裡的範本檔後，原始 `.msg` 不要留在這裡、也不要進版控（可能含完整收件者名單等內部資訊）。
