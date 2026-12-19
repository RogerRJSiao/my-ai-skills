# src：場次規劃表與這一集的素材

| 檔案 | 必有 | 說明 |
|---|---|---|
| `plan_workshops.csv` | 是 | 場次規劃表，一列一場，**一直留在這裡**跨集使用 |
| `speaker.example.json` | 是 | 這一集的主講者，只存一位；**每集直接改這份**，`archive` 不搬走，只在備存資料夾放一份副本 |
| 影片逐字稿 | 是 | 檔名填在該場的「逐字稿檔名」；空白時用 `transcript.md` |
| 影片講義文字 | 選填 | 檔名填在該場的「講義文字檔名」；空白時用 `handout.md` |

第一次使用時，把範例 `plan_workshops.example.csv`（會進版控）複製成 `plan_workshops.csv` 再改：

```powershell
Copy-Item src/plan_workshops.example.csv src/plan_workshops.csv
```

範例有一場（`Y26_99`），逐字稿、講義檔名填 `transcript.md`、`handout.md`；這兩欄留空時也是用這兩個預設檔名，要自訂檔名就填在這兩欄。

`plan_workshops.csv` 的欄位（第一列是欄名，順序不拘）：

`場次, 預定日期, 活動種類, 活動全名, 地點, 線上同步, 主辦者, 影片全名, 逐字稿檔名, 講義文字檔名, 歷次電郵檔名, 原檔檢查次數, 文案生成次數, 文案歸檔位置`

- 必填：場次、預定日期、活動種類、活動全名、地點、主辦者、影片全名。預定日期寫 `2026-12-25` 或 `2026/12/25` 都可以。
- 線上同步：有線上同步填 `Y`，沒有留空。
- 歷次電郵檔名：由 `dx_source_check.py --session` 回寫第 0 步（`context`）產生的 history 檔名，例如 `history_20261219_204538.md`；`output/` 有好幾份時取最新的一份。新增場次時留空即可。
- 「歷次電郵檔名」「原檔檢查次數」「文案生成次數」「文案歸檔位置」由腳本回寫：新增場次時兩個次數都填 `0`（留空也當 0）；原檔檢查次數在每次執行 `dx_source_check.py --session` 且找到該場時 +1，文案生成次數在每次 `apply` +1；歸檔位置留空，`archive` 完成後寫入備存資料夾名稱（例如 `dx_copy_20261231_103000`，位於 `output/` 底下）。
- 可以用 Excel 編輯，存成「CSV UTF-8」或一般 CSV（Big5）都讀得到；執行 `apply`、`archive` 前要先在 Excel 關閉檔案。
- 用 `python scripts/dx_source_check.py --session 3` 檢查某一場的資料與檔案。

主講者直接寫在 `speaker.example.json`（不用再複製成 `speaker.json`；舊的 `speaker.json` 已不再讀取，可以刪掉）。文案的 `speaker`、`speaker_bio` 由程式從這份帶入：

- `speaker`：有暱稱寫成「`full_name` (`nick_name`)」，沒有就只寫 `full_name`
- `speaker_bio`：`job_title`，接 `experiences` 的前兩項，以「、」串成一行。**最想寫進簡介的經歷請排在前面。**

| 欄位 | 必填 | 型別 | 說明 |
|---|---|---|---|
| `full_name` | 是 | 字串 | 全名 |
| `nick_name` | 否 | 字串 | 暱稱；沒有就填 `""` 或省略 |
| `job_title` | 是 | 字串 | 職稱 |
| `experiences` | 否 | 字串清單 | 經歷，一項一個字串；沒有就填 `[]` 或省略 |

最外層是一個物件（不是清單），只放一位主講者。用 UTF-8 存檔。

其他檔案（例如圖片）算「其他素材」，Claude 也會讀。

- 一次只放一集的逐字稿與講義。草稿確認後執行 `python scripts/dx_mail_copy.py archive --session 3`，逐字稿、講義等素材會搬到 `output/dx_copy_<時戳>/src/`；`plan_workshops.csv`、`speaker.example.json` 留在這裡（備存資料夾各放一份副本）。
- 這個資料夾裡只有本說明檔、`plan_workshops.example.csv`、`speaker.example.json` 會進版控，其他檔案（含 `plan_workshops.csv`）都不會。`speaker.example.json` 每集都會改，commit 前留意不要把不該公開的講者資料推上去。
