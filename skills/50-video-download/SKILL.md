---
name: video-download
description: 從線上課程平台（Loopix 播放器、Teachify/GAIconf 等）用 yt-dlp 下載 HLS（.m3u8）串流影片並存成 mp4。當使用者提到「下載課程影片」「m3u8 下載」「yt-dlp 403」「master.m3u8」「player.loopix.com」「stream.loopix.net」「stream.mux.com」，或貼上 m3u8 網址、DevTools Network 截圖、yt-dlp 錯誤訊息時使用。
---

# HLS 課程影片下載（yt-dlp）

把課程頁面中以 HLS 串流播放的影片，用 yt-dlp + ffmpeg 下載並合併成一個 mp4。環境：Windows、PowerShell 或命令提示字元、Chrome / Edge。

## 使用前必查

1. **授權**：先確認課程平台或講者允許下載；若平台提供官方離線觀看或錄影檔，優先建議使用官方管道，而不是本 skill。
2. **DRM**：在 DevTools Network 點選畫質清單（如 `540p.m3u8`）→ Response，搜尋 `#EXT-X-KEY`：
   - 沒有，或 `METHOD=AES-128` → 可以下載。
   - `METHOD=SAMPLE-AES`，或出現 Widevine / FairPlay → 有 DRM 保護，**拒絕協助**，請使用者改向主辦單位索取官方錄影檔；不要嘗試任何繞過 DRM 的方法。

符合上述兩點才往下進行。

## 平台狀態

| 平台 | 網址特徵 | 狀態 |
|---|---|---|
| Loopix | `https://stream.loopix.net/v2/{影片識別碼}/{到期時間.簽章}/master.m3u8` | ✅ 已驗證可下載 |
| Mux | `https://stream.mux.com/{代碼}.m3u8?token=...` | ⚠️ 尚未成功，仍回傳 403（見 README〈待解決：Mux〉） |

## 流程

1. 確認使用者要下載的課程影片頁面與平台（依網址特徵判斷 Loopix 或 Mux）。
2. 引導使用者開 DevTools（F12）→ Network → 篩選 `m3u8` → 重新整理並播放影片，依 README「取得正確的 m3u8 網址」表格找出**主清單**（不是 `(canceled)`、不是 `subtitles.m3u8`、不是 `rendition.m3u8`）。
3. 做「使用前必查」的 DRM 檢查。
4. 下載：
   - 一般情況用 `scripts/download_video.bat`：請使用者把它複製到要存影片的資料夾後雙擊執行，依提示貼網址、輸入檔名（批次檔會自動補網域、擋掉字幕/單一畫質清單、依序嘗試 `player.loopix.com`／`live.gaiconf.com` 作為來源）。
   - 需要客製參數（指定輸出路徑、語言、除錯）時，直接下 README「方法 B」的 yt-dlp 指令。
5. 失敗時依錯誤訊息對照 README「疑難排解」表排解（403、SSL 憑證、網址過期等），不要自行瞎猜新參數。
6. Mux 平台目前仍會 403，屬於已知未解問題；使用者要嘗試時，依 README「六、待解決：Mux」的三個測試依序排查，並把結果回報、更新該節，不要跳過測試直接改程式。

## 注意

- `--no-check-certificates` 只在公司網路（有 SSL 攔截）使用，不要在公共 Wi-Fi 養成習慣性加上的習慣。
- m3u8 網址含到期時間與簽章，過期即失效；Mux 的 `token` 另含觀看者 Email、姓名、IP，屬於個資，**不要貼到公開場所、不要存進 memory**。
- 只分享 Request Headers 的**標頭名稱**，Cookie、Authorization 的值屬於私人登入資訊，不要外流。
- 細節（事前準備、疑難排解表、附錄 A 批次檔說明、附錄 B 網址結構解析）見 [README.md](./README.md)，不要重複在這裡複述。
