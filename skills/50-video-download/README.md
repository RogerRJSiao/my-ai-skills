# 50-video-download

把線上課程頁面中以 HLS 串流（`.m3u8`，Loopix 播放器、Teachify/GAIconf 等）播放的影片，用 [yt-dlp](https://github.com/yt-dlp/yt-dlp) + ffmpeg 下載並合併成一個 mp4。
適用環境：Windows、命令提示字元或 PowerShell、Chrome / Edge。

> **使用前提醒**：先確認課程平台或講者允許下載。若平台提供官方離線觀看或錄影檔，優先使用官方管道。若影片有 DRM（見〈判斷 DRM〉），此方法無法使用，也不應嘗試繞過。

---

## 狀態總覽

| 平台 | 網址特徵 | 狀態 |
|---|---|---|
| **Loopix** | `https://stream.loopix.net/v2/{影片識別碼}/{到期時間.簽章}/master.m3u8` | ✅ 已驗證可下載 |
| **Mux** | `https://stream.mux.com/{代碼}.m3u8?token=...` | ⚠️ 尚未成功，仍回傳 403（見〈待解決：Mux〉） |

---

## 一、事前準備（只需做一次）

1. 開啟 PowerShell，安裝工具：
   ```powershell
   winget install yt-dlp.yt-dlp
   winget install Gyan.FFmpeg
   ```
2. 關閉 PowerShell 再重新開啟，確認安裝成功：
   ```powershell
   yt-dlp --version
   ffmpeg -version
   ```
   - 顯示版本號 → 成功。
   - 顯示「not recognized」→ 重新開啟終端機或重開機（PATH 尚未更新）。
   - 可用 `winget list yt-dlp` 確認是否已安裝。
3. 把 `scripts/download_video.bat` 複製一份到要存影片的資料夾，例如 `D:\GenAI_2026\`（批次檔會把影片存在自己所在的資料夾，不要直接在本 skill 資料夾裡執行）。

---

## 二、取得正確的 m3u8 網址

1. 開啟課程影片頁面，按 **F12**，切到 **Network** 分頁。
2. 篩選框輸入 `m3u8`，按 **F5** 重新整理，然後**播放影片**。
3. 依平台找出**主清單**：

   **Loopix**
   | 名稱 | Status / Type | 用途 |
   |---|---|---|
   | `master.m3u8` | `(canceled)` / media | 瀏覽器原生嘗試，**忽略** |
   | `master.m3u8` | **200 / xhr** | ✅ **主清單，要複製這筆** |
   | `270p.m3u8`、`540p.m3u8` | 200 / xhr | 各畫質影像清單 |
   | `a_128k.m3u8` | 200 / xhr | 音訊清單 |

   **Mux**
   | 名稱 | 用途 |
   |---|---|
   | `{代碼}.m3u8?token=...` | ✅ **主清單** |
   | `rendition.m3u8?cdn=fastly&...` | 單一畫質或音訊，不要用 |
   | `subtitles.m3u8?...` | 字幕，不要用 |

4. 對主清單按**右鍵 → Copy → Copy URL**。
   - ❌ 不要從 Request Headers 的 `:path` 複製（只有路徑，沒有網域）。
   - ❌ 不要用 Elements 中的 `<video src="blob:...">`（記憶體中的位址，無法下載）。
   - ✅ Elements 中 `<source src="https://stream.loopix.net/...">` 也是可用的主清單網址，但仍須夠新。
5. **立刻下載**。網址含到期時間，且每次重新整理頁面都會產生新簽章。

---

## 三、下載

### 方法 A：使用批次檔（建議）

雙擊 `download_video.bat` → 貼上網址 → 輸入檔名（Enter 則自動以時間命名）。
影片存在 `.bat` 所在的資料夾，下載完可直接貼下一支。

### 方法 B：直接下指令（Loopix）

```
yt-dlp --no-check-certificates --referer "https://player.loopix.com/" --add-header "Origin: https://player.loopix.com" --user-agent "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36" "完整m3u8網址" -o "D:\GenAI_2026\檔名.mp4"
```

- 多支影片時可改用 `-P "D:\GenAI_2026" -o "檔名.mp4"`，每次只改檔名。
- 不指定路徑時，檔案存在**執行指令時所在的資料夾**（例如 `C:\Users\使用者\`）；可輸入 `explorer .` 開啟。
- 下載成功會顯示 `[download] xx.x% of ...`；yt-dlp 自動選最高畫質，並用 ffmpeg 合併影像與 `a_128k` 音訊。

---

## 四、關鍵設定與原因

| 設定 | 原因 |
|---|---|
| `--no-check-certificates` | 公司網路會做 SSL 檢查，換成自簽憑證，yt-dlp 不信任。**只在公司網路使用，不要在公共 Wi-Fi 習慣性加上。** |
| Referer / Origin = `https://player.loopix.com` | 影片嵌在 Loopix 播放器內，伺服器只接受來自播放器網域的請求。用課程網站 `live.gaiconf.com` 會被拒絕（403）。 |
| User-Agent | 模擬瀏覽器；版本號可依 DevTools 中 Request Headers 實際值調整。 |
| 新鮮的網址 | 網址中的到期時間為十六進位 Unix 時間（例如 `6ac3b42e`），約數小時後失效。 |

**如何確認來源網站**：在 Network 點選主清單 → Headers → Request Headers，看 `Referer` 與 `Origin` 的值，照填即可。

---

## 五、疑難排解

| 錯誤訊息 / 現象 | 原因 | 解法 |
|---|---|---|
| `yt-dlp is not recognized` | 未安裝或 PATH 未更新 | 重新開啟終端機或重開機；`winget list yt-dlp` 確認 |
| `CERTIFICATE_VERIFY_FAILED: self signed certificate in certificate chain` | 公司網路 SSL 檢查 | 加 `--no-check-certificates`，或改用家用網路 / 手機熱點 |
| `HTTP Error 403: Forbidden` | Referer/Origin 錯誤，或網址過期 | 依 Request Headers 改正來源；重新整理頁面取得新網址 |
| `'/v2/...' is not a valid URL` | 只複製到路徑 | 用右鍵 Copy URL 複製完整網址（批次檔會自動補網域） |
| 下載到的是字幕 / 失敗 | 誤用 `subtitles.m3u8` | 改用主清單 |
| 在瀏覽器新分頁開 m3u8，播放器灰色無法播放 | 正常現象：單獨開啟缺少播放器的請求條件 | 不能用來判斷網址是否有效，改看 Network 中 Status 是否為 200 |
| 資料夾中有 `.part`、`.ytdl` 檔 | 下載中斷留下的暫存檔 | 刪除後重新執行 |
| 同名檔案已存在，yt-dlp 略過 | 檔名重複 | 改檔名 |

### 判斷 DRM

在 Network 點選畫質清單（如 `540p.m3u8`）→ Response，搜尋 `#EXT-X-KEY`：
- 沒有，或 `METHOD=AES-128` → yt-dlp 可處理。
- `METHOD=SAMPLE-AES`，或出現 Widevine / FairPlay → 有 DRM 保護，**停止**，改向主辦單位詢問官方錄影檔。

---

## 六、待解決：Mux

**已知事實**
- 主清單網域：`stream.mux.com`
- Request Headers：`Referer: https://player.loopix.com/`、`Origin: https://player.loopix.com`（與 Loopix 相同）
- 網址中的 `token` 是 JWT，內含觀看者 Email、姓名、IP 與到期時間（約 6 小時）。
- 使用正確網域與 Referer/Origin 後，仍回傳 403。

**待做的三個測試**（每次測試前都重新複製網址）

1. **偽裝 Chrome 連線指紋**
   ```
   yt-dlp --no-check-certificates --impersonate chrome --referer "https://player.loopix.com/" --add-header "Origin: https://player.loopix.com" "完整網址" -o test.mp4
   ```
   若出現 `Impersonate target "chrome" is not available`，先執行 `yt-dlp -U`。
2. **完整重現瀏覽器請求**：Network 中對主清單按右鍵 → Copy → **Copy as cURL (cmd)**，貼到命令提示字元執行。
   - 出現 `#EXTM3U` → 瀏覽器外可存取，問題在 yt-dlp 的連線方式。
   - 403 → 問題在網路或 IP。
3. **比對對外 IP**：命令提示字元執行 `curl https://api.ipify.org`，再用 Chrome 開同一網址，比較是否相同。不同代表瀏覽器走 proxy，yt-dlp 沒有（可用 `--proxy` 指定）。

依測試結果更新本節與批次檔。

---

## 七、安全與隱私

- Mux 的 `token` 含個人資料（Email、姓名、IP），**不要貼到公開場所或傳給他人**。
- 若使用 cookies.txt 匯出登入資訊，用完即刪除。
- 在 Request Headers 中，Cookie 與 Authorization 的**值**屬於私人登入資訊，只分享標頭名稱。
- 工作電腦請先確認公司 IT 政策是否允許下載影片。

---

## 附錄 A：scripts/download_video.bat

> 存檔時須使用 **UTF-8 編碼、CRLF 換行**，否則中文會變亂碼或指令解析錯誤。本 skill 裡的版本已依此存檔；若要帶著走，複製整個檔案即可。

**功能**：檢查 yt-dlp / ffmpeg → 輸入網址 → 自動補網域（`/v2/` 開頭補 Loopix，其餘補 Mux）→ 擋下 `subtitles.m3u8`、`rendition.m3u8` → 輸入檔名 → 先以 `player.loopix.com` 下載，失敗再以 `live.gaiconf.com` 重試 → 存在 `.bat` 所在資料夾 → 循環下一支。

內容見 [scripts/download_video.bat](./scripts/download_video.bat)。

---

## 附錄 B：網址結構解析（Loopix）

```
https://stream.loopix.net/v2/{影片識別碼}/{到期時間}.{簽章}/master.m3u8
```

- **影片識別碼**：Base64 編碼，解開為 `課程ID/影片ID/cmaf`。同一課程的不同影片，前段課程 ID 相同。
- **到期時間**：十六進位 Unix 時間戳記，例如 `6ac3b42e`。
- **簽章**：每次載入頁面重新產生。

同一支影片每次重新整理，影片識別碼不變，只有到期時間與簽章改變。

---

## 專案目錄架構

```
50-video-download/
├─ SKILL.md
├─ README.md
└─ scripts/
   └─ download_video.bat   ← 下載批次檔，使用前複製一份到要存影片的資料夾
```
