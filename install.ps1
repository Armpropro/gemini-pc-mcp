param(
    [switch]$SkipStart,
    [switch]$NonInteractive,
    [switch]$OneClick
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Host.UI.RawUI.WindowTitle = "Gemini PC Workspace Pro - Installer"

$workDir = $PSScriptRoot
Set-Location $workDir
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

Write-Host "================================================================================" -ForegroundColor Cyan
Write-Host "        Gemini PC Workspace Pro - ตัวติดตั้งอัตโนมัติ (Permanent MCP Link)      " -ForegroundColor White -BackgroundColor DarkBlue
Write-Host "================================================================================" -ForegroundColor Cyan
Write-Host ""

# 1. Check Python & install dependencies
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) { $pyCmd = Get-Command py -ErrorAction SilentlyContinue }
if (-not $pyCmd) {
    Write-Host "[*] ไม่พบ Python กำลังติดตั้ง Python 3.12 ผ่าน winget..." -ForegroundColor Yellow
    winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
}

Write-Host "[1/5] ติดตั้งไลบรารี Python (requirements.txt)..." -ForegroundColor Yellow
python -m pip install --upgrade pip --quiet 2>$null
python -m pip install -r "$workDir\requirements.txt" --quiet
Write-Host "      [✓] ติดตั้งไลบรารีเรียบร้อย" -ForegroundColor Green

# 2. Ensure cloudflared & ngrok are available (winget + direct portable fallback)
Write-Host "[2/5] ตรวจสอบ/เตรียม cloudflared และ ngrok..." -ForegroundColor Yellow
$cfExe = @(
    "$workDir\cloudflared.exe",
    "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe",
    "$env:ProgramFiles\cloudflared\cloudflared.exe",
    "$env:LOCALAPPDATA\Programs\cloudflared\cloudflared.exe",
    "$env:LOCALAPPDATA\Microsoft\WinGet\Links\cloudflared.exe",
    "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Cloudflare.cloudflared_Microsoft.Winget.Source_8wekyb3d8bbwe\cloudflared.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $cfExe) {
    $cf = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($cf) { $cfExe = $cf.Source }
}
if (-not $cfExe) {
    Write-Host "      [*] กำลังดาวน์โหลด cloudflared.exe (สำหรับลิงก์ฟรีอัตโนมัติ)..." -ForegroundColor Cyan
    try {
        Invoke-WebRequest -Uri "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile "$workDir\cloudflared.exe" -UseBasicParsing -TimeoutSec 120
        if (Test-Path "$workDir\cloudflared.exe") { $cfExe = "$workDir\cloudflared.exe" }
    } catch {
        Write-Host "      [!] ดาวน์โหลด cloudflared ไม่สำเร็จ: $($_.Exception.Message)" -ForegroundColor DarkYellow
    }
}

$ngrokExe = @(
    "$workDir\ngrok.exe",
    "$env:USERPROFILE\.local\bin\ngrok.exe",
    "$env:LOCALAPPDATA\Programs\ngrok\ngrok.exe",
    "$env:LOCALAPPDATA\Microsoft\WinGet\Links\ngrok.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $ngrokExe) {
    $ng = Get-Command ngrok -ErrorAction SilentlyContinue
    if ($ng) { $ngrokExe = $ng.Source }
}
if (-not $ngrokExe) {
    Write-Host "      [*] กำลังดาวน์โหลด ngrok.exe (สำหรับลิงก์ถาวรตลอดชีพ)..." -ForegroundColor Cyan
    try {
        $ngZip = "$env:TEMP\ngrok_inst.zip"
        Invoke-WebRequest -Uri "https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip" -OutFile $ngZip -UseBasicParsing -TimeoutSec 120
        Expand-Archive -Path $ngZip -DestinationPath $workDir -Force
        Remove-Item $ngZip -Force -ErrorAction SilentlyContinue
        if (Test-Path "$workDir\ngrok.exe") { $ngrokExe = "$workDir\ngrok.exe" }
    } catch {
        Write-Host "      [!] ดาวน์โหลด ngrok ไม่สำเร็จ (สามารถตั้งค่าเพิ่มทีหลังได้)" -ForegroundColor DarkYellow
    }
}
Write-Host "      [✓] เครื่องมือ Tunnel พร้อมใช้งานเรียบร้อย" -ForegroundColor Green

# 3. Generate unique per-user .mcp_secret if missing
$secretFile = "$workDir\.mcp_secret"
if (-not (Test-Path $secretFile)) {
    $secret = [System.Guid]::NewGuid().ToString("N").Substring(0, 24)
    [System.IO.File]::WriteAllText($secretFile, $secret, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "[3/5] สร้างกุญแจลับเฉพาะเครื่องของคุณใหม่เรียบร้อย (.mcp_secret)" -ForegroundColor Green
} else {
    $secret = (Get-Content $secretFile -Raw).Trim()
    Write-Host "[3/5] ใช้กุญแจลับเดิมในเครื่อง (.mcp_secret)" -ForegroundColor Green
}

# 4. Configure permanent domain if not yet configured
if (-not $NonInteractive -and -not $OneClick -and -not (Test-Path "$workDir\.ngrok_domain") -and -not (Test-Path "$workDir\.tunnel_token")) {
    Write-Host ""
    Write-Host "[4/5] ตั้งค่าลิงก์ของเครื่องคุณ (เลือกวิธีที่ต้องการ):" -ForegroundColor Cyan
    Write-Host "  [1] ฟรีทันทีเครื่องใครเครื่องมัน (Cloudflare Quick Tunnel — ไม่ต้องสมัคร ไม่ต้องกรอกอะไร)" -ForegroundColor Green
    Write-Host "  [2] ngrok Free Static Domain (ลิงก์ถาวรตลอดชีพ ใช้ฟรี 1 โดเมน)" -ForegroundColor White
    Write-Host "  [3] Cloudflare Named Tunnel (สำหรับผู้ที่มีโดเมนใน Cloudflare)" -ForegroundColor White
    $mode = Read-Host "กรุณาเลือก [1-3] (กด Enter = 1 ฟรีทันที)"
    if ([string]::IsNullOrWhiteSpace($mode)) { $mode = "1" }

    if ($mode -eq "2") {
        Write-Host ""
        Write-Host "  -> 1. สมัคร/เข้า https://dashboard.ngrok.com/get-started/your-authtoken แล้วคัดลอก Authtoken" -ForegroundColor Yellow
        $tok = (Read-Host "  วาง ngrok Authtoken ของคุณที่นี่").Trim()
        if ($tok -and $ngrokExe) {
            & $ngrokExe config add-authtoken $tok
        }
        Write-Host "  -> 2. เข้า https://dashboard.ngrok.com/endpoints เพื่อดู Static Domain ฟรีของคุณ (เช่น abc-123.ngrok-free.app)" -ForegroundColor Yellow
        $dom = (Read-Host "  ใส่ชื่อ Domain ของคุณ (เช่น abc-123.ngrok-free.app)").Trim()
        $dom = $dom -replace '^https?://', '' -replace '/.*$', ''
        if ($dom) {
            [System.IO.File]::WriteAllText("$workDir\.ngrok_domain", $dom, (New-Object System.Text.UTF8Encoding($false)))
            Write-Host "      [✓] ลิงก์ถาวรของคุณคือ: https://$dom/$secret/mcp" -ForegroundColor Green
        }
    } elseif ($mode -eq "3") {
        $cfTok = (Read-Host "  วาง Cloudflare Tunnel Token (ขึ้นต้นด้วย eyJ...)").Trim()
        $cfHost = (Read-Host "  ใส่ Hostname โดเมนของคุณ (เช่น pc.yourdomain.com)").Trim()
        if ($cfTok -and $cfHost) {
            & "$workDir\setup_named_tunnel.ps1" -Token $cfTok -Hostname $cfHost
        }
    } else {
        Write-Host "      [✓] เปิดโหมดฟรีทันทีเครื่องใครเครื่องมันแล้ว (ยังสามารถตั้งโดเมนถาวรเพิ่มในหน้า Web UI ได้ภายหลัง)" -ForegroundColor Green
    }
} else {
    Write-Host "[4/5] ข้ามการตั้งค่าโดเมน (มีการตั้งค่าอยู่แล้ว หรือโหมด NonInteractive)" -ForegroundColor Green
}

# 5. Connect detected local AI clients, register auto-start & create Desktop shortcut
Write-Host "[5/6] เชื่อมต่อแอป AI ที่พบในเครื่องอัตโนมัติ (OpenCode / Freebuff / Codex / Claude / Antigravity / Cursor / Hermes)..." -ForegroundColor Yellow
if (Test-Path "$workDir\connectors.py") {
    try {
        python "$workDir\connectors.py" --connect-detected | Out-Null
        Write-Host "      [✓] เชื่อมต่อแอป AI ที่ตรวจพบเรียบร้อยแล้ว (จัดการเพิ่มได้ในหน้า Web UI)" -ForegroundColor Green
    } catch {
        Write-Host "      [!] ข้ามการเชื่อมแอปอัตโนมัติ (กดเชื่อมภายหลังใน Web UI ได้): $($_.Exception.Message)" -ForegroundColor DarkYellow
    }
}

Write-Host "[6/6] ลงทะเบียน Auto-Start ตอนเปิดเครื่อง + สร้างทางลัดหน้า Desktop..." -ForegroundColor Yellow
try {
    & "$workDir\register_autostart.ps1" | Out-Null
    Write-Host "      [✓] เปิดทำงานอัตโนมัติทุกครั้งที่เปิด Windows แล้ว" -ForegroundColor Green
} catch {
    Write-Host "      [!] ลงทะเบียน Auto-Start ไม่สำเร็จ: $($_.Exception.Message)" -ForegroundColor DarkYellow
}

try {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $shortcutBat = Join-Path $desktop "Gemini_PC_Workspace.bat"
    $batBody = "@echo off`r`ncd /d `"$workDir`"`r`ncall `"$workDir\start.bat`"`r`n"
    [System.IO.File]::WriteAllText($shortcutBat, $batBody, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "      [✓] สร้างปุ่มลัดบน Desktop แล้ว: $shortcutBat" -ForegroundColor Green
} catch {}

Write-Host ""
Write-Host "================================================================================" -ForegroundColor Green
Write-Host "               ติดตั้ง Gemini PC Workspace Pro สำเร็จเรียบร้อย!                " -ForegroundColor White -BackgroundColor DarkGreen
Write-Host "================================================================================" -ForegroundColor Green
Write-Host "  วิธีใช้งาน: ดับเบิลคลิก 'Gemini_PC_Workspace.bat' บน Desktop เพื่อดูและคัดลอกลิงก์" -ForegroundColor Cyan
Write-Host "  หรือรัน 'setup_permanent_domain.bat' เพื่อเปลี่ยนโดเมนถาวรได้ทุกเมื่อ" -ForegroundColor Gray
Write-Host ""

if (-not $SkipStart) {
    & "$workDir\launcher.ps1" -OpenWebUI
}
