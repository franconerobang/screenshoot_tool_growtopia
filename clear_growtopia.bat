@echo off
REM ============================================================
REM  Script ADB - Clear Data Growtopia
REM  Membuka pengaturan -> App info Growtopia -> Storage -> Clear data
REM ============================================================

setlocal enabledelayedexpansion

set PACKAGE=com.rtsoft.growtopia

echo.
echo === Cek koneksi ADB ===
adb devices
echo.

REM Cek apakah ada device terhubung
for /f "skip=1 tokens=1" %%d in ('adb devices') do (
    if not "%%d"=="" (
        set DEVICE=%%d
        goto :found
    )
)
echo [ERROR] Tidak ada device terhubung. Pastikan USB Debugging aktif.
pause
exit /b 1

:found
echo Device terdeteksi: %DEVICE%
echo.

REM Cek apakah Growtopia terinstall
adb shell pm list packages | findstr /C:"%PACKAGE%" >nul
if errorlevel 1 (
    echo [ERROR] Growtopia (%PACKAGE%) tidak ditemukan di device.
    pause
    exit /b 1
)
echo [OK] Growtopia ditemukan.
echo.

echo === Pilih metode ===
echo  1. CEPAT  - Langsung clear data via command (tanpa UI)
echo  2. UI     - Buka pengaturan App info, lalu auto-tap Storage + Clear data
echo  3. MANUAL - Hanya buka halaman App info Growtopia (user tap manual)
echo.
set /p MODE="Pilihan [1/2/3]: "

if "%MODE%"=="1" goto :fast
if "%MODE%"=="2" goto :ui
if "%MODE%"=="3" goto :manual
echo Pilihan tidak valid.
pause
exit /b 1

:fast
echo.
echo === Menghapus data Growtopia... ===
adb shell pm clear %PACKAGE%
echo.
echo [SELESAI] Data Growtopia sudah dihapus.
pause
exit /b 0

:manual
echo.
echo === Membuka halaman App info Growtopia... ===
adb shell am start -a android.settings.APPLICATION_DETAILS_SETTINGS -d package:%PACKAGE%
echo.
echo Silakan tap "Penyimpanan" -> "Hapus data" secara manual.
pause
exit /b 0

:ui
echo.
echo === Membuka Pengaturan ===
adb shell am start -a android.settings.SETTINGS
timeout /t 2 /nobreak >nul

echo === Buka halaman App info Growtopia (skip search manual) ===
adb shell am start -a android.settings.APPLICATION_DETAILS_SETTINGS -d package:%PACKAGE%
timeout /t 3 /nobreak >nul

echo === Auto-tap "Penyimpanan" ===
REM Cari teks "Penyimpanan" / "Storage" via uiautomator dump
adb shell uiautomator dump /sdcard/ui.xml >nul
adb pull /sdcard/ui.xml "%TEMP%\ui.xml" >nul

REM Ekstrak bounds untuk teks Storage/Penyimpanan menggunakan PowerShell
for /f "tokens=*" %%a in ('powershell -NoProfile -Command "$x=[xml](Get-Content '%TEMP%\ui.xml'); $n=$x.SelectNodes('//node[@text=\"Penyimpanan\" or @text=\"Storage\" or @text=\"Storage & cache\" or @text=\"Penyimpanan & cache\" or @text=\"Penggunaan penyimpanan\"]'); if($n.Count -gt 0){ $b=$n[0].bounds -replace '[\[\]]',' '; $p=$b.Trim().Split(' ',[System.StringSplitOptions]::RemoveEmptyEntries); $c1=$p[0].Split(','); $c2=$p[1].Split(','); $x1=[int]$c1[0]; $y1=[int]$c1[1]; $x2=[int]$c2[0]; $y2=[int]$c2[1]; Write-Output (\"$([int](($x1+$x2)/2)) $([int](($y1+$y2)/2))\") }"') do (
    set COORDS=%%a
)

if not defined COORDS (
    echo [WARN] Tidak menemukan menu Penyimpanan. Silakan tap manual.
    pause
    exit /b 0
)

echo Tap di koordinat: %COORDS%
adb shell input tap %COORDS%
timeout /t 2 /nobreak >nul

echo === Auto-tap "Hapus data" / "Clear data" ===
adb shell uiautomator dump /sdcard/ui.xml >nul
adb pull /sdcard/ui.xml "%TEMP%\ui.xml" >nul

for /f "tokens=*" %%a in ('powershell -NoProfile -Command "$x=[xml](Get-Content '%TEMP%\ui.xml'); $n=$x.SelectNodes('//node[@text=\"Hapus data\" or @text=\"Clear data\" or @text=\"HAPUS DATA\" or @text=\"CLEAR DATA\" or @text=\"Hapus penyimpanan\" or @text=\"Clear storage\"]'); if($n.Count -gt 0){ $b=$n[0].bounds -replace '[\[\]]',' '; $p=$b.Trim().Split(' ',[System.StringSplitOptions]::RemoveEmptyEntries); $c1=$p[0].Split(','); $c2=$p[1].Split(','); $x1=[int]$c1[0]; $y1=[int]$c1[1]; $x2=[int]$c2[0]; $y2=[int]$c2[1]; Write-Output (\"$([int](($x1+$x2)/2)) $([int](($y1+$y2)/2))\") }"') do (
    set COORDS2=%%a
)

if not defined COORDS2 (
    echo [WARN] Tidak menemukan tombol Hapus data. Silakan tap manual.
    pause
    exit /b 0
)

echo Tap di koordinat: %COORDS2%
adb shell input tap %COORDS2%
timeout /t 2 /nobreak >nul

echo === Konfirmasi dialog (tap OK) ===
adb shell uiautomator dump /sdcard/ui.xml >nul
adb pull /sdcard/ui.xml "%TEMP%\ui.xml" >nul

for /f "tokens=*" %%a in ('powershell -NoProfile -Command "$x=[xml](Get-Content '%TEMP%\ui.xml'); $n=$x.SelectNodes('//node[@text=\"OK\" or @text=\"Ok\" or @text=\"Hapus\" or @text=\"Delete\" or @text=\"HAPUS\" or @text=\"DELETE\"]'); if($n.Count -gt 0){ $b=$n[0].bounds -replace '[\[\]]',' '; $p=$b.Trim().Split(' ',[System.StringSplitOptions]::RemoveEmptyEntries); $c1=$p[0].Split(','); $c2=$p[1].Split(','); $x1=[int]$c1[0]; $y1=[int]$c1[1]; $x2=[int]$c2[0]; $y2=[int]$c2[1]; Write-Output (\"$([int](($x1+$x2)/2)) $([int](($y1+$y2)/2))\") }"') do (
    set COORDS3=%%a
)

if defined COORDS3 (
    echo Konfirmasi tap di: %COORDS3%
    adb shell input tap %COORDS3%
)

echo.
echo [SELESAI] Data Growtopia sudah dihapus via UI.
pause
endlocal
