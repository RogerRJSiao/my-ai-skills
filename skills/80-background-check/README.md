# 80-background-check: 講者/合作對象公開資料背景調查

邀請講者、外部顧問或評估合作廠商之前，用公開資料整理對方的專業背景，每人產出兩份檔案:

- `bg_6-2_report.md`: 查詢紀錄，欄位為 項次、姓名、搭配關鍵詞、摘要 (100-200 字)、網址、查詢日期
- `bg_5-1_profile.json`: 彙整，欄位為 項次、姓名、別名、專業領域、現職、學歷、經歷、專利或著作、查詢日期時刻

每次 render 也會把這次的 profile 加一筆到 `output/bg_profiles_fetched.json`，舊的筆數保留，方便一次匯入或比較新舊查詢；每筆開頭的 `寫入時刻` 區分新舊 (只重跑 render 時 `查詢日期時刻` 不變，所以另外記)。

資料來源有三個:

| 來源 | 方式 | 查什麼 |
|---|---|---|
| Bing | Playwright 開 Chrome 視窗，從首頁搜尋框輸入 | 中英文姓名 → 前 10 筆的 20 個高頻關鍵詞；姓名+專業領域/現職/學歷/經歷 → 各前 10 筆並讀網頁 |
| [經濟部商工登記開放資料 API (免申請)](https://data.gcis.nat.gov.tw/od/rule) | HTTPS，不開瀏覽器 | 以姓名 (須完全相同) 找出此人擔任負責人的公司，最多 50 家；每家附公司狀態、所在地、設立日期與本人職稱 |
| [中華民國專利資訊檢索系統](https://tiponet.tipo.gov.tw/twpat1/) | Playwright (不開視窗) | 表格檢索的「發明人」欄位，含申請人 |

判斷是不是同一個人、寫摘要、填 profile 由 Claude 負責 (規則在 [SKILL.md](SKILL.md))；腳本只負責搜尋、存原文與檢查格式，不呼叫任何 AI 服務，不需要 API key。

## 使用範圍與個資

- 只查**公開的專業資訊**，用途限於講者/合作對象評估；不查健康、家庭、婚姻、宗教、政治立場等資訊。`bg_03_report.py render` 會擋下摘要裡常見的敏感詞。
- `src/` (查詢名單) 與 `output/` (查詢結果) 都含個人資料，不進版控 (見 `.gitignore`)。
- 建議活動或合作評估結束後 6 個月內刪除 `output/` 底下該人的資料夾，並刪掉 `output/bg_profiles_fetched.json` 裡該人的筆數。
- 遇到驗證碼一律暫停，由人手動完成，不嘗試破解；每次查詢間隔 3-8 秒，不平行查詢。

## 需求

- Python 3.11 以上、[Poetry](https://python-poetry.org/docs/) 2.x、本機安裝的 Google Chrome (沒有的話會改用 Playwright 內建的 Chromium)。

  ```powershell
  cd skills/80-background-check
  poetry install                                  # 依 poetry.lock 建立 .venv (playwright、jieba)
  .venv\Scripts\python -m playwright install chromium
  ```

  在已啟用其他虛擬環境的終端機執行時，Poetry 會沿用那個環境；先 `deactivate`，或開新的終端機再執行。

## 查詢名單

把 `src/input_people.example.csv` 複製成 `src/input_people.csv`，一人一列:

| 欄位 | 說明 |
|---|---|
| 項次 | 1、2、3…，指令用 `--item` 指定 |
| 中文名、英文名 | 至少填一個；公司登記與專利用中文名查，沒有中文名才改用英文名 (多半查不到) |
| 已知線索 | 公司、職稱、領域等已知資訊，用來排除同名同姓的人 |

## 流程

```mermaid
flowchart TD
    A["src/input_people.csv<br/>項次、中文名、英文名、已知線索"] --> B

    subgraph S1["1. stage1: bg_01_search.py stage1"]
        B["1-1. Bing 首頁搜尋框<br/>中文名、英文名各查前 10 筆<br/>→ bg_1-1_bing_stage1.jsonl"] --> C["1-2. 統計出現最多的 20 個詞<br/>→ bg_1-2_keywords.json 的 top20"]
    end

    C --> D["2. Claude 挑關鍵詞<br/>依已知線索，四類各 1-3 個詞<br/>專業領域/現職/學歷/經歷<br/>→ bg_1-2_keywords.json 的 selected"]

    subgraph S2["3. stage2: bg_01_search.py stage2"]
        E["3-1. 每類查「姓名+詞」，Bing 前 10 筆"] --> F{"前 10 筆裡<br/>至少 3 筆提到姓名？"}
        F -- "否，換字串最多重查 2 次" --> E
        F -- 是 --> G["3-2. 讀每個網頁前 3,000 字<br/>→ bg_3-2_bing_stage2.jsonl"]
        F -- 重查後仍不足 --> W["[WARN] 這類不存<br/>Claude 換詞再跑 stage2"]
    end

    D --> E
    W -.-> D

    subgraph S3["4. 公司登記與專利: bg_02_registry.py"]
        H["4-1. 商工登記開放資料 API (免申請)<br/>以姓名查擔任負責人的公司<br/>→ bg_4-1_gcis.jsonl"]
        I["4-2. TIPO 專利表格檢索<br/>發明人=姓名<br/>→ bg_4-2_tipo.jsonl"]
        H -- "API 沒有回傳資料" --> J["記錄失敗原因 → bg_4_status.json<br/>照樣查專利，回報使用者"]
    end

    G --> H
    H -- 成功 --> I
    J -.-> I
    I --> K

    subgraph S5["5. 整理: bg_03_report.py init + Claude"]
        K["5-1. 建 bg_5-1_records.json、bg_5-1_profile.json 骨架"] --> L["5-2. Claude 逐筆判定<br/>相符/不確定/他人"]
        L --> M["5-3. 相符: 寫 100-200 字摘要<br/>不確定、他人: 寫理由"]
        M --> N["5-4. 只用相符資料填 bg_5-1_profile.json<br/>非核准設立的公司職務放經歷"]
    end

    subgraph S6["6. 檢查與產出: bg_03_report.py render"]
        O{"6-1. 檢查<br/>stage？"}
        O -- has_errors --> P["依 errors 修改<br/>(字數、敏感詞、欄位)"]
        P --> O
        O -- rendered --> Q["6-2. 寫 bg_6-2_report.md<br/>output/bg_profiles_fetched.json 加一筆"]
    end

    N --> O
    Q --> R["回報使用者<br/>判定筆數、profile 重點、排除的同名者<br/>第 4 步失敗的來源與原因<br/>提醒 findbiz 手動查董監事/經理人"]

    X["遇到驗證碼: 暫停最多 5 分鐘<br/>使用者在 Chrome 視窗手動完成"] -.-> S1
    X -.-> S2
```

圖中 1-1、3-2 這類編號對應腳本裡的步驟註解 (例如 `#--1-1.`)。虛線是例外狀況: stage2 某類結果不相關時回去換詞；公司登記 API 沒有回傳資料時記錄原因、照樣查專利；遇到驗證碼時暫停等人處理。

```powershell
cd skills/80-background-check
.venv\Scripts\python scripts/bg_01_search.py stage1 --item 1     # Bing: 中英文姓名 → bg_1-2_keywords.json 的 top20
# Claude 依已知線索挑出四類關鍵詞，寫進 bg_1-2_keywords.json 的 selected
.venv\Scripts\python scripts/bg_01_search.py stage2 --item 1     # Bing: 姓名+關鍵詞，讀網頁 (約 5 分鐘)
.venv\Scripts\python scripts/bg_02_registry.py --item 1          # 公司登記、專利
.venv\Scripts\python scripts/bg_03_report.py init --item 1       # 建 bg_5-1_records.json、bg_5-1_profile.json 骨架
# Claude 判定每筆結果是否為本人、寫摘要、填 profile
.venv\Scripts\python scripts/bg_03_report.py render --item 1     # 檢查 → bg_6-2_report.md，並加一筆到 output/bg_profiles_fetched.json
```

最簡單的用法是在 Claude Code 直接說: 「幫我查 input_people.csv 第 1 位的背景」，Claude 會一路做完，只有出現驗證碼時需要你在瀏覽器視窗處理。

這些步驟也包成 MCP server `kd-background-check` 的一個工具 `background_person_check` (見 `mcp-server/README.md`)，給 Claude Desktop 等沒有終端機的客戶端用。
它背後是 `scripts/bg_check.py`: 先存入 Claude 填的關鍵詞、判定或 profile (只能改 Claude 該填的欄位)，再依資料夾裡已有的檔案往下執行一步，
並回傳下一步需要的資料；會開 Chrome 的 stage1/stage2 要加 `--run-search` 才執行。

透過 MCP 呼叫的流程 (每次呼叫依回傳的 `stage` 決定下一步帶什麼參數)。MCP 端的檔案都在 `mcp-server/src/kd_mcp/` 底下:

| 檔案 | 作用 |
|---|---|
| `servers/background_check/server.py` | 建立 `kd-background-check` server，工具前綴 `background_person`，指到本 skill 資料夾 |
| `servers/background_check/__main__.py` | 啟動入口 (`python -m kd_mcp.servers.background_check`) |
| `toolkits/background_check.py` | 定義工具 `background_person_check`，把參數轉成 `bg_check.py` 的命令列，`keywords`/`records`/`profile` 用 stdin 傳 |
| `core/skill_runner.py` | 用本 skill 的 `.venv` 開子行程執行 `scripts/bg_check.py`，讀回 JSON |

每次呼叫經過的檔案:

```mermaid
flowchart LR
    S["Claude<br/>(MCP 客戶端)"] -- "background_person_check" --> T["servers/background_check/server.py<br/>toolkits/background_check.py"]
    T -- "core/skill_runner.py<br/>本 skill 的 .venv" --> U["scripts/bg_check.py<br/>呼叫 bg_01/02/03 的步驟"]
    U -. "JSON: stage、materials" .-> S
```

依回傳的 `stage` 往下走:

```mermaid
flowchart TD
    A["background_person_check()<br/>列出名單與每人的 next_step"] --> B["background_person_check(item, ...)<br/>先存入帶來的參數，再往下走一步"]
    B --> C{"回傳的 stage"}
    C -- confirm_search --> D["告知使用者會開 Chrome、驗證碼要手動處理<br/>→ 帶 run_search=true 呼叫"]
    C -- need_keywords --> E["依 top20 與已知線索，四類各挑 1-3 個詞<br/>→ 帶 keywords 呼叫"]
    C -- stage2_done --> F["再呼叫一次<br/>查公司登記與專利，建立 records 骨架"]
    C -- need_verdicts --> G["依 materials.evidence 逐筆判定與寫摘要<br/>→ 帶 records 呼叫 (可分批)"]
    C -- need_profile --> H["只用相符資料整理 profile<br/>→ 帶 profile 呼叫"]
    C -- has_errors --> I["依 errors 修正<br/>→ 帶 records / profile 再呼叫"]
    D & E & F & G & H & I --> B
    C -- "rendered / done" --> J["回報判定筆數、profile 重點、報告路徑"]
```

`redo` 可以重跑某一步；`redo="init"` 會清掉已填的判定、`redo="render"` 會在 `bg_profiles_fetched.json` 多一筆，都要先問使用者。

### 範例: 新增一位並查詢

以「姓名: 施小榮、職稱: 星辰科技 產品長」為例:

1. 在 `src/input_people.csv` 加一列 (欄位只有 4 個，結尾不要多逗號):

   ```csv
   2,施小榮,Xiaorong Shih,星辰科技產品長
   ```

   英文名不知道可以留空，但有填的話 stage1 多查一次，常能找到 LinkedIn、個人網站等資料；「已知線索」寫越具體 (公司、職稱)，越容易排除同名同姓的人。
2. 在 Claude Code 說「幫我查 input_people.csv 第 2 位的背景」，或照上面的指令把 `--item` 換成 `2` 自己跑。
3. 結果在 `output/<yyyymmdd>_2_施小榮/bg_6-2_report.md`。

實際執行時常見的情況，供參考:

- 某一類的查詢一直被判為無關結果 (`[WARN]`) 時，在 `bg_1-2_keywords.json` 換一次詞再跑 stage2；仍不行就略過，靠其他類與英文名的結果，不要連續重跑。
- 產品長、總監這類職務多半登記為經理人，不是公司負責人，所以公司登記常查無資料；要到 findbiz 手動查經理人。
- 專利的申請人 (公司) 對得上已知線索，就能確認發明人是本人。

### 實際測試

2026-12-20 用兩位公眾人物各跑一次完整流程。

#### 測試 1: 施振榮 (項次 1)

![名單與 bg_profiles_fetched.json 裡的 profile](images/bg_check_11.png)

stage1 統計出 top20 關鍵詞，stage2 依挑出的關鍵詞分四類搜尋:

![stage1、top20 關鍵詞、stage2 搜尋結果](images/bg_check_12.png)

公司登記 7 家、專利 6 筆；公司登記會混進同名的人，只有相符的公司寫進 profile:

![公司登記與專利結果](images/bg_check_13.png)

![profile、records 與報告](images/bg_check_14.png)

#### 測試 2: Sam Altman (項次 3)

在 Claude 桌面版透過 MCP 查詢: 25 筆紀錄判定為 24 筆相符、1 筆不確定；第一次存檔因摘要不到 100 字被擋下，補長後通過:

![Claude 桌面版對話](images/bg_check_01.png)

![stage1、top20 關鍵詞、stage2 搜尋結果](images/bg_check_02.png)

公司登記與專利都是 0 筆 (不在台灣登記，屬正常):

![公司登記與專利結果](images/bg_check_03.png)

![profile、records 與報告](images/bg_check_04.png)

![bg_profiles_fetched.json 新增的一筆與 Claude 的結果回報](images/bg_check_05.png)

## 已知限制

- **董事/監察人/經理人以姓名反查**只有 findbiz 網頁提供，而 findbiz 的 Cloudflare 防火牆會封鎖自動化查詢 (實測: 送出查詢就被擋，而且之後同一個瀏覽器設定檔也會被擋)。所以只自動查「公司負責人」，其餘請手動到 [findbiz](https://findbiz.nat.gov.tw/fts/query/QueryBar/queryInit.do) 選「公司董事或監察人或經理人」查詢；`bg_6-2_report.md` 的「未自動查詢」會列出步驟。
- 商工登記開放資料 API 只用不需申請的三項 (公司負責人資料查詢、公司登記基本資料、公司登記董監事資料)；清單裡標「(測試)」的項目 (例如分公司經理人查詢) 要先申請 IP 授權，這裡不用。
  公司登記與專利各自執行，其中一個失敗 (例如 API 改成需要授權、斷線、TIPO 改版) 另一個照查；失敗原因記在 `bg_4_status.json`，報告的「未自動查詢」會註明「不代表查無資料」。API 要授權時不去申請。
- **Bing 直接開搜尋網址會回傳不相關的結果** (自動化瀏覽器被識別)，所以一律從首頁搜尋框輸入，而且要開視窗。
  即使這樣，某些查詢字串仍會固定拿到無關結果 (例如「姓名 公司 集團」只回傳姓氏單字的字典頁，拿掉「集團」就正常)。
  腳本會檢查前 10 筆有沒有至少 3 筆提到姓名，不夠就換字串重查，最多 2 次，不送重複的字串；換法依序是只留姓名+第一個詞、詞序反過來、整串加引號、加上已知線索的第一個詞
  (以上面的範例，只查姓名的 stage1 會改查 `"施小榮"`、`施小榮 星辰科技產品長`)；
  仍不行就不存並印出 `[WARN]`。結果裡的 `query_sent` 記實際送出的字串。
- **TIPO 的網址帶 session 代碼**，過一段時間就失效；腳本每次從首頁取得「表格檢索」的連結，不使用固定網址。專利只存第一頁 (10 筆)，總筆數記在輸出的 `tipo.total` 與 `bg_4_status.json` 的專利 `total`。
- 已廢止、解散的公司在商工登記開放資料裡負責人欄是空白，以姓名查不到；第三方公司資料網站可能還顯示舊的負責人，兩者不一致時以商工登記為準。
- 需要登入的網頁 (Facebook、LinkedIn 等) 讀不到內文，只會留下搜尋結果的標題與摘要。
- Python 3.13 起預設的 X509 嚴格檢查會拒絕商工登記 API 的憑證 (缺 Subject Key Identifier)，腳本只關掉這項嚴格檢查，一般憑證驗證照常進行。

## 檔案結構

```
80-background-check/
├─ SKILL.md / README.md
├─ pyproject.toml / poetry.toml / poetry.lock       ← playwright、jieba；.venv 建在本資料夾 (不進版控)
├─ .gitignore                                       ← src/、output/ 的內容不進版控
├─ src/input_people.example.csv                     ← 查詢名單範例 (實際名單 input_people.csv 不進版控)
├─ references/stopwords.txt                         ← 關鍵詞統計時略過的詞
├─ references/jieba_dict.txt.big                    ← jieba 繁體詞庫 (官方 extra_dict)
├─ scripts/
│   ├─ bg_common.py                                 ← 路徑、名單、限速、瀏覽器、驗證碼偵測
│   ├─ bg_01_search.py                              ← Bing stage1/stage2
│   ├─ bg_02_registry.py                            ← 商工登記 API、TIPO 專利
│   ├─ bg_03_report.py                              ← bg_5-1_records.json/bg_5-1_profile.json 骨架、檢查、bg_6-2_report.md
│   ├─ bg_files.py                                  ← 列出名單與進度、讀寫各步驟的 JSON
│   └─ bg_check.py                                  ← 存入 Claude 填的內容並往下走一步 (MCP 的 background_person_check 用)
└─ output/
    ├─ <yyyymmdd>_<項次>_<姓名>/                    ← bg_1-1_… 到 bg_6-2_…，檔名的步驟編號就是執行順序
    ├─ bg_profiles_fetched.json                     ← 每次 render 加一筆 profile，開頭是寫入時刻 (舊的保留)
    └─ .browser_profile/                            ← Bing 用的瀏覽器設定檔
```

同一項次會沿用最新的 `<yyyymmdd>_<項次>_<姓名>/` 資料夾。要重新查一次，把舊資料夾改名 (例如加上 `_test01`) 再從 stage1 開始；
改過名的資料夾視為封存，不會再被沿用；它當時 render 寫進 `bg_profiles_fetched.json` 的那筆仍會保留。
render 有錯誤 (`has_errors`) 時不會寫入；同一人 render 成功後再跑一次會多一筆，不要的舊筆數請手動刪除。

## 給其他 skill 讀取

其他 skill 要用這個 skill 的結果，只讀 `output/bg_profiles_fetched.json`，不要讀各人資料夾裡的 `bg_*` 檔 (那些檔名帶步驟編號，流程改了就會變)。

- 格式: JSON 陣列，每筆是一次 render 的 profile，欄位依序為 `寫入時刻`、`項次`、`姓名`、`別名`、`專業領域`、`現職`、`學歷`、`經歷`、`專利或著作`、`查詢日期時刻`；
  `別名` 到 `專利或著作` 是字串清單，查無資料為空清單。
- 同一人可能有多筆 (重新查詢或重跑 render)。取最新結果: 以 **`項次`+`姓名`** 找出符合的筆數，取 `寫入時刻` 最大的那筆。
  - 用 `寫入時刻` 比新舊，不用 `查詢日期時刻` (只重跑 render 修正內容時，`查詢日期時刻` 不變)。兩者都是含時區的 ISO 8601，可以直接比字串。
  - 不要只用 `姓名` 找: 不同場次可能有同名的不同人。只能用姓名時，同一姓名出現在多個 `項次` 就要提醒使用者確認。
- 檔案含個人資料，讀取它的 skill 也不能把內容放進版本控制或公開位置。

```python
import json
from pathlib import Path

def latest_profile(path: Path, item, name: str) -> dict | None:
    rows = [p for p in json.loads(path.read_text(encoding="utf-8"))
            if str(p["項次"]) == str(item) and p["姓名"] == name]
    return max(rows, key=lambda p: p["寫入時刻"], default=None)
```
