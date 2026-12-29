# T1-eng-docs-generation

把錄音逐字稿（[41-audio-transcribe](../41-audio-transcribe/) 的 `.md` 產出）轉成單字文字檔。目前只實作一種輸出格式（見下方「輸出格式」），未來可能依需求擴充其他整理方式。

## 腳本

| 檔案 | 用途 |
|---|---|
| `scripts/transcript_io.py` | 通用讀檔：去掉 41-audio-transcribe 固定的表頭，並確認檔案有這個表頭分隔線（`---`）；跟樣板無關，任何一份 41 的 `.md` 產出都能用。也提供 `resolve_transcript_path`，讓下面兩支 CLI 可以只輸入流水號（如 `AT0001`）取代完整的 hash 檔名 |
| `scripts/T1_50_eng_words/template.py` | 「單字清單」樣板專屬的解析模組：依序號抓單字與例句、拆回語音辨識黏在一起的標題（如 `21, overhaul.`）、英式拼寫轉美式、基本架構檢查 |
| `scripts/T1_50_eng_words/step_01_check_source.py` | CLI（第 1 步）：檢查逐字稿來源檔案是否可用（存在、非空、是 41-audio-transcribe 的輸出格式），在產生單字檔之前先跑 |
| `scripts/T1_50_eng_words/step_02_build.py` | CLI（第 2 步）：逐字稿 → 單字文字檔（預設檔名為逐字稿檔名 + 產生時間戳記） |

樣板專屬的腳本都放在 `scripts/T1_50_eng_words/` 這個子資料夾，子資料夾名稱已經帶樣板代號，檔名就不重複前綴，CLI 依執行順序編號（`step_01_check_source` → `step_02_build`，`step_` 前綴是為了讓檔名維持合法的 Python 識別字，不以數字開頭）；跨樣板共用、跟樣板無關的東西（目前只有 `transcript_io.py`）留在 `scripts/` 這一層。

### 架構：來源檢查／讀檔／解析／檢查／寫檔分層

1. **來源檢查**（`step_01_check_source.py`）：在解析之前先確認檔案存在、非空、格式正確，執行時若有問題會直接列出來，不往下走。
2. **讀檔**（`transcript_io.read_transcript_body`）：去掉 41-audio-transcribe 固定產生的表頭（第一條 `---` 之前）；若完全找不到這條表頭分隔線，代表不是 41 的產出，直接拋錯——跟逐字稿內容是不是單字錄音無關，所以獨立成跟樣板無關的模組，放在 `scripts/` 這一層。
3. **解析**（`template.parse_transcript`）：依「單字清單」這個樣板的規則（`Unit N` → `Basic/Advanced Words` → `序號. 單字` → 例句）去抓結構。餵進不是單字錄音的逐字稿（例如會議、簡報）不會出錯，只是抓不到任何區段；解析後也會檢查每個單字是否有例句，有問題就記進 `unit.warnings`（不強制要求 Basic/Advanced 兩個區段都要有，或每段剛好 30 個）。
4. **檢查基本架構**（`template.has_entries`）：解析後至少要有一個區段、一個單字，才算符合這個樣板。不符合就不往下走，直接印警告、不產生輸出檔（`step_02_build.py` 會在這裡中止並回傳非零結束碼）。
5. **寫檔**（`step_02_build.write_word_list_txt`，封裝函式）：只有通過第 4 步檢查才會被呼叫，依「單字清單」這個樣板把結果寫成 `.txt`。

目前只有「單字清單」這一種樣板，對應 `scripts/T1_50_eng_words/` 這一個子資料夾；未來若要支援其他整理方式，會是在 `scripts/` 下新增一個同樣命名方式的子資料夾（`template.py` + `step_01_check_source.py` + `step_02_build.py`），共用 `transcript_io.py` 的讀檔，而不是讓現有的樣板模組兼容多種格式。

## 用法

```powershell
cd skills/T1-eng-docs-generation

# 1. 檢查來源檔案（存在、非空、格式正確）——流水號可取代完整的 hash 檔名
python scripts/T1_50_eng_words/step_01_check_source.py AT0001

# 2. 產出單字檔（預設寫到 output/AT0001_99b4b848_generated_yyyymmdd_hhMMss.txt）
python scripts/T1_50_eng_words/step_02_build.py AT0001
```

也可以照舊輸入完整路徑（例如 `"..\41-audio-transcribe\output\AT0001_99b4b848.md"`）。

- 逐字稿有 `Unit N` 行時會自動偵測；沒有時也能產出（標題行會省略單元編號，警告訊息會提醒，可事後手動補到輸出檔的標題行）。
- 逐字稿若完全不符合「單字清單」樣板（例如餵進會議、簡報錄音），不會產生輸出檔，而是印出警告並以非零結束碼中止。

## 輸出格式

範例（Unit 3）：

```
Unit 3 Corporate Governance and Organizational Change

Basic Words

1. Accomplish
The aspiring entrepreneur has accomplished her goal of opening three more stores this year.

...

Advanced Words

1. Adjustment
...
```

輸出只有一種格式，不做版型變體。

## 已知限制

- 語音辨識會把專有名詞拼錯（例如 `Fintech` → `Finetech`），或漏掉念出的字（例如 `12th` → `12`）；目前的檢查都只驗證結構是否完整，抓不出這類拼字或內容錯誤，需要人工讀過一遍確認。
- 錄音若念錯或跳過例句，腳本無法判斷，只會依逐字稿輸出。
- 英式拼寫轉美式共用 `41-audio-transcribe/scripts/transcribe.py` 的對照表；找不到該檔時不做轉換。
