@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
title 課程影片下載工具

rem 切換到這個 .bat 所在的資料夾，影片會存在這裡
cd /d "%~dp0"

set "UA=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36"

rem 檢查必要工具
where yt-dlp >nul 2>nul
if errorlevel 1 (
    echo [錯誤] 找不到 yt-dlp，請先執行：winget install yt-dlp.yt-dlp
    pause
    exit /b 1
)
where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo [警告] 找不到 ffmpeg，影像和聲音可能無法合併。
    echo        請執行：winget install Gyan.FFmpeg
    echo.
)

:loop
echo.
echo ============================================================
echo  儲存位置：%CD%
echo ============================================================
set "URL="
set /p "URL=請貼上影片清單網址（直接按 Enter 結束）："
if "!URL!"=="" goto end

rem 若只貼了路徑，依格式自動補上網域
rem   /v2/...      -^> Loopix
rem   /其他.m3u8   -^> Mux
if "!URL:~0,1!"=="/" (
    if /i "!URL:~0,4!"=="/v2/" (
        set "URL=https://stream.loopix.net!URL!"
    ) else (
        set "URL=https://stream.mux.com!URL!"
    )
)
if /i not "!URL:~0,4!"=="http" set "URL=https://!URL!"

rem 檢查網址類型
if "!URL:.m3u8=!"=="!URL!" (
    echo [錯誤] 這不是 m3u8 網址。
    goto loop
)
if not "!URL:subtitles.m3u8=!"=="!URL!" (
    echo [錯誤] 這是字幕清單 subtitles.m3u8，請改複製影片的主清單。
    goto loop
)
if not "!URL:rendition.m3u8=!"=="!URL!" (
    echo [錯誤] 這是單一畫質或音訊的清單 rendition.m3u8，請改複製主清單。
    echo        Loopix 影片：master.m3u8
    echo        Mux 影片：一串代碼.m3u8?token=...
    goto loop
)

echo 使用網址：!URL:~0,90!...

set "NAME="
set /p "NAME=請輸入檔名（不用加 .mp4，直接按 Enter 自動命名）："
if "!NAME!"=="" (
    for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "NAME=video_%%i"
)
set "NAME=!NAME:.mp4=!"

echo.
echo 開始下載：!NAME!.mp4

rem 依序嘗試不同的來源網站
call :dl "https://player.loopix.com"
if errorlevel 1 (
    echo.
    echo [重試] 改用課程網站作為來源...
    call :dl "https://live.gaiconf.com"
)

if errorlevel 1 (
    echo.
    echo [失敗] 下載沒有成功。常見原因：
    echo   1. 網址已過期 - 請重新整理課程頁，從 Network 複製新的網址
    echo   2. 網址複製不完整 - 請在 Network 中對該筆按右鍵，選 Copy - Copy URL
) else (
    echo.
    echo [完成] 已儲存：%CD%\!NAME!.mp4
)
goto loop

:dl
set "SRC=%~1"
echo.
echo 來源網站：!SRC!
yt-dlp --no-check-certificates --referer "!SRC!/" --add-header "Origin: !SRC!" --user-agent "!UA!" --merge-output-format mp4 "!URL!" -o "!NAME!.mp4"
exit /b !errorlevel!

:end
echo.
echo 結束，按任意鍵關閉視窗。
pause >nul
endlocal
