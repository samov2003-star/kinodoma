@echo off
rem Builds KinoDoma APK (Python app inside, signed with the debug key) -> android\out\KinoDoma.apk
setlocal
cd /d "%~dp0"
set "JAVA_HOME=C:\Program Files\Microsoft\jdk-21.0.13.21-hotspot"
set "ANDROID_HOME=D:\Android\Sdk"
set "ANDROID_SDK_ROOT=D:\Android\Sdk"
set "PATH=%JAVA_HOME%\bin;%PATH%"
call "%~dp0gradlew.bat" -p "%~dp0." assembleWatchRelease assembleFullRelease -q
if errorlevel 1 (echo BUILD FAILED & exit /b 1)
if not exist out mkdir out
copy /y app\build\outputs\apk\watch\release\app-watch-release.apk out\KinoDoma.apk >nul
copy /y app\build\outputs\apk\full\release\app-full-release.apk out\KinoDomaPlus.apk >nul
echo OK: %~dp0out\KinoDoma.apk + KinoDomaPlus.apk
