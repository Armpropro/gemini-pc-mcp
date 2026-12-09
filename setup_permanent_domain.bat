@echo off
chcp 65001 >nul
title ตั้งค่าลิงก์ถาวรสำหรับ PC Workspace Pro (Permanent MCP Link)
color 0b
set "WORK_DIR=%~dp0"
if "%WORK_DIR:~-1%"=="\" set "WORK_DIR=%WORK_DIR:~0,-1%"

set "NGROK_EXE=ngrok"
if exist "%WORK_DIR%\ngrok.exe" set "NGROK_EXE=%WORK_DIR%\ngrok.exe"
if exist "%USERPROFILE%\.local\bin\ngrok.exe" set "NGROK_EXE=%USERPROFILE%\.local\bin\ngrok.exe"
if exist "%LOCALAPPDATA%\Programs\ngrok\ngrok.exe" set "NGROK_EXE=%LOCALAPPDATA%\Programs\ngrok\ngrok.exe"
if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\ngrok.exe" set "NGROK_EXE=%LOCALAPPDATA%\Microsoft\WinGet\Links\ngrok.exe"

echo ================================================================================
echo           🌐 เครื่องมือตั้งค่าลิงก์ถาวรสำหรับ PC Workspace Pro (MCP Server)
echo ================================================================================
echo.
echo เลือกระบบที่ต้องการใช้ทำลิงก์ถาวร:
echo.
echo   [1] ใช้ ngrok Free Static Domain (แนะนำ - ฟรีตลอดชีพ ไม่ต้องซื้อโดเมน)
echo   [2] ใช้ Cloudflare Named Tunnel (สำหรับผู้ที่มีโดเมนใน Cloudflare Zero Trust)
echo   [3] รีเซ็ตกลับไปใช้ Cloudflare Quick Tunnel (ชั่วคราว เปลี่ยนทุก 1-2 ชม.)
echo   [4] ยกเลิก / ปิดหน้านี้
echo.
set /p choice="กรุณาเลือก [1-4]: "

if "%choice%"=="1" goto NGROK
if "%choice%"=="2" goto CLOUDFLARE
if "%choice%"=="3" goto RESET
goto END

:NGROK
cls
echo ================================================================================
echo                 [1] ตั้งค่า ngrok Free Static Domain
echo ================================================================================
echo.
echo 1. เข้าไปที่ https://dashboard.ngrok.com/get-started/your-authtoken
echo    เพื่อคัดลอก "Authtoken" ของคุณ
echo.
set /p authtoken="วาง ngrok Authtoken ของคุณที่นี่: "
if "%authtoken%"=="" goto NGROK

"%NGROK_EXE%" config add-authtoken %authtoken%

echo.
echo 2. เข้าไปที่ https://dashboard.ngrok.com/endpoints
echo    เพื่อดูชื่อ "Static Domain" ฟรีของคุณ (เช่น abc-123.ngrok-free.app)
echo.
set /p ngrokdomain="ใส่ชื่อ Domain ของคุณ (เช่น abc-123.ngrok-free.app): "
if "%ngrokdomain%"=="" goto NGROK

set ngrokdomain=%ngrokdomain:https://=%
set ngrokdomain=%ngrokdomain:/=%

echo %ngrokdomain%> "%WORK_DIR%\.ngrok_domain"
if exist "%WORK_DIR%\.tunnel_token" del "%WORK_DIR%\.tunnel_token"
if exist "%WORK_DIR%\.tunnel_hostname" del "%WORK_DIR%\.tunnel_hostname"

echo.
echo [✓] บันทึกการตั้งค่า ngrok เรียบร้อยแล้ว!
echo ระบบจะใช้ลิงก์ถาวร: https://%ngrokdomain%/...
echo.
pause
goto RESTART

:CLOUDFLARE
cls
echo ================================================================================
echo                 [2] ตั้งค่า Cloudflare Named Tunnel
echo ================================================================================
echo.
set /p cftoken="วาง Cloudflare Tunnel Token ที่นี่: "
if "%cftoken%"=="" goto CLOUDFLARE

set /p cfhost="ใส่ชื่อ Hostname โดเมนของคุณ (เช่น mcp.yourdomain.com): "
if "%cfhost%"=="" goto CLOUDFLARE

set cfhost=%cfhost:https://=%
set cfhost=%cfhost:/=%

echo %cftoken%> "%WORK_DIR%\.tunnel_token"
echo %cfhost%> "%WORK_DIR%\.tunnel_hostname"
if exist "%WORK_DIR%\.ngrok_domain" del "%WORK_DIR%\.ngrok_domain"

echo.
echo [✓] บันทึกการตั้งค่า Cloudflare เรียบร้อยแล้ว!
pause
goto RESTART

:RESET
if exist "%WORK_DIR%\.ngrok_domain" del "%WORK_DIR%\.ngrok_domain"
if exist "%WORK_DIR%\.tunnel_token" del "%WORK_DIR%\.tunnel_token"
if exist "%WORK_DIR%\.tunnel_hostname" del "%WORK_DIR%\.tunnel_hostname"
echo.
echo [✓] รีเซ็ตกลับเป็นโหมด Quick Tunnel สำเร็จแล้ว
pause
goto RESTART

:RESTART
echo.
echo กำลังรีสตาร์ตระบบเพื่อให้การตั้งค่าใหม่มีผล...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Process python, cloudflared, ngrok -ErrorAction SilentlyContinue | Where-Object { try { $c=(Get-CimInstance Win32_Process -Filter \"ProcessId = $($_.Id)\").CommandLine; $c -like '*server.py*' -or $c -like '*8000*' } catch { $false } } | Stop-Process -Force -ErrorAction SilentlyContinue"
start "" "%WORK_DIR%\start.bat"
echo [✓] เริ่มต้นระบบใหม่เรียบร้อยแล้ว ตรวจสอบ URL ถาวรได้ที่หน้าต่างที่เปิดขึ้นมา
pause
exit

:END
exit
