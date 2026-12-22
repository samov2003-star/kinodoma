@echo off
rem Builds pc\dist\KinoDoma\KinoDoma.exe (+ zip for another PC). Program code goes in as _internal\app.
setlocal
cd /d "%~dp0"
if exist stage rmdir /s /q stage
mkdir stage\app\providers stage\app\static stage\ffmpeg
for %%f in (..\*.py) do if /i not "%%~nxf"=="sniffer.py" copy /y "%%f" stage\app\ >nul
copy /y ..\providers\*.py stage\app\providers\ >nul
copy /y ..\index.html stage\app\ >nul
copy /y ..\m.html stage\app\ >nul
copy /y ..\ru_titles.json stage\app\ >nul
copy /y ..\ours_*.json stage\app\ >nul
copy /y ..\version.txt stage\app\ >nul
copy /y ..\update.json stage\app\ >nul
copy /y ..\channels.json stage\app\ >nul
copy /y ..\icon.ico stage\app\ >nul
xcopy /e /i /y /q ..\static stage\app\static >nul
for /f "delims=" %%p in ('where ffmpeg') do (copy /y "%%p" stage\ffmpeg\ >nul & goto ff)
:ff
for /f "delims=" %%p in ('where deno') do (copy /y "%%p" stage\ffmpeg\ >nul & goto dn)
:dn
python -m PyInstaller --noconfirm --clean --onedir --windowed --name KinoDoma --icon "%~dp0..\icon.ico" ^
  --distpath dist --workpath build --specpath build --exclude-module playwright --exclude-module server ^
  --add-data "%~dp0stage\app;app" --add-binary "%~dp0stage\ffmpeg\ffmpeg.exe;ffmpeg" --add-binary "%~dp0stage\ffmpeg\deno.exe;ffmpeg" --collect-all yt_dlp_ejs kinodoma.py || exit /b 1
powershell -NoProfile -Command "Compress-Archive -Force -Path dist\KinoDoma -DestinationPath dist\KinoDoma.zip"
echo OK: %~dp0dist\KinoDoma\KinoDoma.exe
