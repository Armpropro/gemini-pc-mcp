"""Build clean redistributable ZIP + single-file self-extracting .bat setup."""
import base64
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
DIST.mkdir(exist_ok=True)
OUT_ZIP = DIST / "Gemini-PC-Workspace-Pro-Installer.zip"
OUT_BAT = DIST / "Gemini-PC-Workspace-Pro-Setup.bat"

INCLUDE_FILES = [
    "install.bat",
    "install.ps1",
    "start.bat",
    "install_android.sh",
    "start_android.sh",
    "launcher.ps1",
    "run_service.ps1",
    "register_autostart.ps1",
    "setup_named_tunnel.ps1",
    "setup_permanent_domain.bat",
    "server.py",
    "computer_use.py",
    "connectors.py",
    "dashboard.html",
    "requirements.txt",
    "README.md",
    "build_rust.bat",
    "rust-core/Cargo.toml",
    "rust-core/src/main.rs",
    "LICENSE",
]

BAT_TEMPLATE = r"""@echo off
chcp 65001 >nul
title Gemini PC Workspace Pro v4.0 - 1-Click Universal AI Installer
set "INSTALL_DIR=%LOCALAPPDATA%\Gemini-PC-Workspace"
if exist "%~dp0server.py" set "INSTALL_DIR=%~dp0"
if "%INSTALL_DIR:~-1%"=="\" set "INSTALL_DIR=%INSTALL_DIR:~0,-1%"

echo ================================================================================
echo       Gemini PC Workspace Pro v4.0 - 1-Click Universal AI Setup ^& Launcher
echo ================================================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$bat = '%~f0'; $dir = '%INSTALL_DIR%';" ^
  "$already = (Test-Path (Join-Path $dir 'server.py')) -and (Test-Path (Join-Path $dir '.mcp_secret'));" ^
  "if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null };" ^
  "$line = (Get-Content $bat -Encoding Ascii | Where-Object { $_ -like '::PAYLOAD_ZIP_B64:*' } | Select-Object -First 1);" ^
  "if (-not $line) { Write-Error 'Payload not found in installer'; exit 1 };" ^
  "$b64 = $line.Substring(18);" ^
  "$tmpZip = Join-Path $env:TEMP ('gemini_mcp_' + [System.Guid]::NewGuid().ToString('N').Substring(0,8) + '.zip');" ^
  "[System.IO.File]::WriteAllBytes($tmpZip, [Convert]::FromBase64String($b64));" ^
  "Expand-Archive -Path $tmpZip -DestinationPath $dir -Force;" ^
  "Remove-Item $tmpZip -Force -ErrorAction SilentlyContinue;" ^
  "if (-not $already) {" ^
  "  Write-Host '[*] ยังไม่เคยติดตั้ง กำลังติดตั้งและสร้างลิงก์เครื่องใครเครื่องมันให้อัตโนมัติ (1-Click)...' -ForegroundColor Yellow;" ^
  "  & (Join-Path $dir 'install.ps1') -OneClick;" ^
  "} else {" ^
  "  Write-Host '[✓] อัปเดตไฟล์เวอร์ชันล่าสุดแล้ว กำลังรีสตาร์ตระบบและเปิด Web UI...' -ForegroundColor Green;" ^
  "  if (Test-Path (Join-Path $dir 'connectors.py')) { try { $env:PYTHONUTF8='1'; $env:PYTHONIOENCODING='utf-8'; python (Join-Path $dir 'connectors.py') --connect-detected | Out-Null } catch {} };" ^
  "  Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*run_service.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue };" ^
  "  Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object { try { (Get-CimInstance Win32_Process -Filter \"ProcessId=$($_.Id)\").CommandLine -like '*server.py*' } catch { $false } } | Stop-Process -Force -ErrorAction SilentlyContinue;" ^
  "  & (Join-Path $dir 'launcher.ps1') -OpenWebUI;" ^
  "}"
pause
exit /b
"""


def main():
    with zipfile.ZipFile(OUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in INCLUDE_FILES:
            p = ROOT / rel
            if not p.is_file():
                raise FileNotFoundError(f"Missing distributable file: {rel}")
            zf.write(p, arcname=rel)

    b64 = base64.b64encode(OUT_ZIP.read_bytes()).decode("ascii")
    OUT_BAT.write_text(BAT_TEMPLATE + "\n::PAYLOAD_ZIP_B64:" + b64 + "\n", encoding="utf-8", newline="\r\n")
    print(f"Built {OUT_ZIP} ({OUT_ZIP.stat().st_size} bytes)")
    print(f"Built {OUT_BAT} ({OUT_BAT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
