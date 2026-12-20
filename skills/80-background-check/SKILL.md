---
name: background-check
description: 講者/外部顧問/合作廠商負責人的公開資料背景調查，用 Bing (Playwright) 以中英文姓名找出最常出現的關鍵詞，再以「姓名+專業領域/現職/學歷/經歷」搜尋並讀網頁，加上經濟部商工登記開放資料 (公司負責人) 與專利檢索 (發明人)，由 Claude 判斷同名同姓、寫 100-200 字摘要，產出查詢紀錄 bg_6-2_report.md 與彙整 bg_5-1_profile.json，並累積到給其他 skill 讀取的 output/bg_profiles_fetched.json。當使用者說「幫我查這位講者的背景」「做背景調查」「查一下某某人的現職學歷經歷」「查某某人有沒有公司/專利」「整理 input_people.csv 裡的人」時使用。
---

# 80-background-check: 講者/合作對象公開資料背景調查

只查**公開的專業資訊** (專業領域、現職、學歷、經歷、公司職務、專利或著作)，用途是評估講者或合作對象。
**不寫**健康、家庭、婚姻、宗教、政治立場等資訊: 即使搜尋結果裡有 (例如名人的病史新聞)，也不寫進摘要或 profile。`bg_03_report.py render` 會擋下常見的敏感詞。

腳本不呼叫任何 AI 服務: 腳本負責搜尋、抓網頁、存原文與檢查格式；**判斷是不是同一個人、寫摘要、填 profile 由 Claude 做**。

## 一次查一個人 (預設做法)

使用者要查 `src/input_people.csv` 裡的某個人時，一路做完第 1-6 步，只在需要使用者處理驗證碼時停下來:

```powershell
cd skills/80-background-check
```

1. **stage1**: `.venv\Scripts\python scripts/bg_01_search.py stage1 --item <項次>`
   會開 Chrome 視窗，用中文名、英文名各查一次 Bing (各前 10 筆) 存進 `bg_1-1_bing_stage1.jsonl`，把出現最多的 20 個詞寫進 `bg_1-2_keywords.json` 的 `top20`。
2. **挑關鍵詞**: 依 `input_people.csv` 的「已知線索」與 stage1 的結果 (`bg_1-1_bing_stage1.jsonl`)，把 `bg_1-2_keywords.json` 的 `selected` 四類各填 1-3 個詞:
   - 優先從 `top20` 挑；`top20` 沒有合適的詞時，可以用已知線索裡的詞，或直接用類別名稱本身 (例如學歷填 `["學歷"]`)。
   - 挑**能把這個人跟同名者區分開**的詞 (公司名、機構名、職稱)，不要挑「台灣」「社會」這種泛用詞。
   - 不要挑健康、家庭等詞 (例如「病危」「支架」)。
3. **stage2**: `.venv\Scripts\python scripts/bg_01_search.py stage2 --item <項次>`
   每類組成「姓名+詞」查 Bing 前 10 筆，並讀每個網頁前 3,000 字到 `bg_3-2_bing_stage2.jsonl` (約 5 分鐘)。
4. **公司登記與專利**: `.venv\Scripts\python scripts/bg_02_registry.py --item <項次>`
   - 公司登記: 開放資料 API 以姓名查「公司負責人」，每家公司附狀態與本人職稱 → `bg_4-1_gcis.jsonl`
   - 專利: TIPO 表格檢索的「發明人」→ `bg_4-2_tipo.jsonl` (含申請人，用來判斷同名)
   - 兩個來源各自執行，一個失敗 (API 沒有回傳、斷線、逾時、改版) 另一個照查；結果記在 `bg_4_status.json`。
     `stage="registry_partial"` 時，依輸出的 `status` 回報哪個來源失敗與原因，報告的「未自動查詢」也會註明。
     只用不需申請的開放資料 API: 原因是「商工登記 API 沒有回傳資料」(例如「非授權介接之IP」) 時，**不要建議去申請授權**。
5. **建骨架並填寫**: `.venv\Scripts\python scripts/bg_03_report.py init --item <項次>`，接著編輯:
   - `bg_5-1_records.json`: 每個網址一筆，填 `判定` (`相符`/`不確定`/`他人`)。
     `相符` 的要寫 `摘要` (100-200 字，只根據該網頁的 `page_text`/snippet，或公司登記、專利的資料)；
     `不確定`、`他人` 填 `理由` (例如「申請人是餐飲公司，與已知線索不符」)。
     公司登記一家公司就是一筆: 負責人同名的情況很常見，**對不上已知線索的公司一律判「他人」或「不確定」**。
     第三方公司資料網站 (常是舊資料) 說此人是某公司負責人，但公司登記查不到時，以公司登記為準 (已廢止的公司負責人欄是空白)，沒有其他證據就判「不確定」。
   - `bg_5-1_profile.json`: `別名`、`專業領域`、`現職`、`學歷`、`經歷`、`專利或著作` 都是字串清單，**只能用判定「相符」的資料**；
     查無資料就留空清單。公司狀態不是「核准設立」(例如解散、廢止) 的職務寫進「經歷」，不寫進「現職」。
     `查詢日期時刻` 已由 init 帶入 stage1 的時間，不要改。
   - **撰寫規則** (讓每次產出的格式一致):
     - 中文與英文、數字之間加半形空格 (例如「生成式 AI」「2021 年」)，括號用半形 ` (…)`；`摘要` 與 profile 都適用。
     - `專業領域`: 3-4 項，每項一個領域名稱，具體方法或主題寫在括號內 (例如「零售數據與會員經營 (NAPL、DCIU)」)。
     - `現職`: 一項一個職務，寫成「組織 職稱」，組織有正式名稱時括號補上 (例如「星辰科技 (星辰數位股份有限公司) 產品長 (CPO)」)；
       兼任的業師、顧問、董事也列。部落格、電子報、專欄不列在這裡。
     - `經歷`: 依時間先後排列，有來源提到第一份工作就列；寫成「組織 職稱 (起-迄年)」，年份不明就不加括號。
       部落格、電子報、專欄不列在這裡。
     - `專利或著作`: 先列專利，一件一行，依公告年由新到舊，寫成「類別 公告號 名稱 (公告年，申請人)」；
       類別看公告號開頭: I 是發明專利、M 是新型專利、D 是設計專利，沒有英文字首的早期案件寫「專利」；案件狀態「消滅」的在括號內加「已消滅」。
       `bg_4_status.json` 的專利 `total` 大於 `records` 時，加一行「專利共 N 件，只存第一頁 M 件」。
       專利之後是書籍著作、部落格/電子報、媒體專欄，一類一行。
   - 已經 init 之後才重跑第 3 或第 4 步，新結果不會自動進 `bg_5-1_records.json`；要 `init --overwrite` 重建，
     但這會清掉已填的判定與摘要，先告訴使用者再做。
6. **檢查並產出**: `.venv\Scripts\python scripts/bg_03_report.py render --item <項次>`
   `stage="has_errors"` 時依 `errors` 修改再跑，直到 `stage="rendered"`。
   完成後會寫 `bg_6-2_report.md`，並把這次的 profile 加一筆到 `output/bg_profiles_fetched.json` (舊的筆數保留，每筆開頭的 `寫入時刻` 區分新舊)。
   `has_errors` 不會寫入；已經 `rendered` 之後為了修改內容再跑 render，會再多一筆 (舊那筆不會自動刪)，跑之前先告訴使用者。

回報時列出: 相符/不確定/他人各幾筆、profile 的重點、被排除的同名者是誰 (一句話)，以及 `bg_6-2_report.md` 的路徑。
第 4 步有來源失敗 (`registry_partial`) 時，一併回報哪個來源沒查到與原因。
另外提醒使用者: 董事/監察人/經理人以姓名反查要自己到 findbiz 手動查 (`bg_6-2_report.md` 的「未自動查詢」有步驟)。

### 用 bg_check.py 一步一步走 (MCP 或沒有檔案編輯權時)

`scripts/bg_check.py` (MCP 工具 `background_person_check`) 把上面 6 步包成一個入口: 每次呼叫先存入傳進來的 `keywords`/`records`/`profile`，
再依資料夾裡已有的檔案執行下一步，回傳 `stage` 與下一步需要的 `materials`。規則與上面相同，只是不用自己挑腳本:

- `confirm_search`: 下一步會開 Chrome；先告訴使用者驗證碼要手動處理，再加 `--run-search` (MCP: `run_search=true`) 呼叫。
- `need_keywords` → 傳 `keywords`；`stage2_done` → 再呼叫一次 (查公司登記、專利並 init)；
  `need_verdicts` → 依 `materials.evidence` 傳 `records` (可分批)；`need_profile` → 傳 `profile`；
  `has_errors` → 依 `errors` 修正再傳；`rendered`/`done` → 回報。
- `--redo init` 會清掉已填的判定、`--redo render` 會在 `bg_profiles_fetched.json` 多一筆: 都要先問使用者。

```powershell
.venv\Scripts\python scripts/bg_check.py                                # 名單與每人的 next_step
.venv\Scripts\python scripts/bg_check.py --item 1 --run-search
.venv\Scripts\python scripts/bg_check.py --item 1 --data - < filled.json  # {"keywords"?, "records"?, "profile"?}
```

## 遇到驗證碼或封鎖

- 腳本偵測到驗證碼會在終端機印出「[暫停]」，請使用者在開啟的 Chrome 視窗手動完成，最多等 5 分鐘。**不要嘗試繞過或破解驗證。**
- 驗證一直出現，就停下來回報，隔一段時間再跑；不要連續重跑。
- Bing 一律從首頁搜尋框輸入 (直接開搜尋網址會被當成自動化，回傳不相關的結果)；這部分已寫在腳本裡，不要改成組網址。
- stage1/stage2 印出「`[WARN] … 重查 N 次仍是無關結果，這次查詢不存`」時，那個查詢就沒有結果 (腳本已換過字串重查):
  stage1 只回報使用者，用另一個名字 (中文名或英文名) 的結果繼續；stage2 回報使用者，並在 `bg_1-2_keywords.json` 換一個詞再跑 stage2 (已有結果的其他類會一起重查)。

## 輸出

```
output/<yyyymmdd>_<項次>_<姓名>/
├─ bg_1-1_bing_stage1.jsonl   ← stage1 搜尋結果 (原始證據)
├─ bg_1-2_keywords.json       ← top20 與 selected
├─ bg_3-2_bing_stage2.jsonl   ← stage2 搜尋結果與網頁內文 (原始證據)
├─ bg_4-1_gcis.jsonl          ← 公司登記 (原始證據)
├─ bg_4-2_tipo.jsonl          ← 專利 (原始證據)
├─ bg_4_status.json           ← 公司登記、專利各自的查詢結果 (ok/error/skipped)
├─ bg_5-1_profile.json        ← 項次、姓名、別名、專業領域、現職、學歷、經歷、專利或著作、查詢日期時刻
├─ bg_5-1_records.json        ← 每個網址的判定、摘要、理由
└─ bg_6-2_report.md           ← 查詢紀錄: 項次、姓名、搭配關鍵詞、摘要、網址、查詢日期 (只列「相符」) + 排除的結果
output/bg_profiles_fetched.json   ← 每次 render 加一筆 profile，開頭是寫入時刻
```

同一項次會沿用最新的資料夾；要重新查一次，把舊資料夾改名 (例如加上 `_test01`) 或移走再從 stage1 開始。
改過名的資料夾視為封存，不會再被沿用；它之前寫進 `bg_profiles_fetched.json` 的那筆仍會保留。

`bg_profiles_fetched.json` 會被其他 skill 讀取 (讀法見 README「給其他 skill 讀取」): 不要改檔名、欄位名稱或欄位順序；真的要改，先告訴使用者，因為讀取它的 skill 也要跟著改。
