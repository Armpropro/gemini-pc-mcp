param(
    [switch]$OpenWebUI
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Host.UI.RawUI.WindowTitle = "Gemini PC Workspace Pro - Permanent MCP Dashboard"

$workDir = $PSScriptRoot
Set-Location $workDir
$taskName = "Gemini_PC_Workspace_MCP"

function Get-Secret {
    $secretFile = "$workDir\.mcp_secret"
    if (Test-Path $secretFile) {
        return (Get-Content $secretFile -Raw).Trim()
    }
    $s = [System.Guid]::NewGuid().ToString("N").Substring(0, 24)
    Set-Content -Path $secretFile -Value $s -Encoding Ascii
    return $s
}

function Test-LocalServer {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:8000/healthz" -UseBasicParsing -TimeoutSec 2
        return ($r.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Get-NgrokPublicUrl {
    try {
        $d = Invoke-RestMethod -Uri "http://127.0.0.1:4040/api/tunnels" -TimeoutSec 2
        if ($d.tunnels.Count -gt 0) {
            return $d.tunnels[0].public_url
        }
    } catch {}
    return $null
}

function Test-SupervisorRunning {
    $ps = @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue | Where-Object {
        $_.CommandLine -like "*run_service.ps1*"
    })
    return ($ps.Count -gt 0)
}

function Ensure-BackgroundService {
    if ((Test-SupervisorRunning) -and (Test-LocalServer)) {
        return
    }
    Write-Host "[*] กำลังเปิดระบบพื้นหลัง (24/7 Service)..." -ForegroundColor Yellow
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($task) {
        try {
            if ($task.State -ne "Running") {
                Start-ScheduledTask -TaskName $taskName
            }
        } catch {
            Start-Process -FilePath "powershell.exe" -ArgumentList "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-File", "$workDir\run_service.ps1" -WorkingDirectory $workDir -WindowStyle Hidden
        }
    } else {
        Start-Process -FilePath "powershell.exe" -ArgumentList "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-File", "$workDir\run_service.ps1" -WorkingDirectory $workDir -WindowStyle Hidden
    }

    for ($i = 0; $i -lt 25; $i++) {
        Start-Sleep -Milliseconds 600
        if ((Test-LocalServer) -and ((Get-NgrokPublicUrl) -or (Test-Path "$workDir\current_tunnel_url.txt"))) {
            break
        }
    }
}

function Restart-BackgroundService {
    Write-Host "`n[*] กำลังรีสตาร์ตระบบพื้นหลังทั้งหมดอย่างสะอาด..." -ForegroundColor Yellow
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($task) {
        try { Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue } catch {}
    }
    Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue | Where-Object {
        $_.CommandLine -like "*run_service.ps1*"
    } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object {
        try { (Get-CimInstance Win32_Process -Filter "ProcessId = $($_.Id)").CommandLine -like "*server.py*" } catch { $false }
    } | Stop-Process -Force -ErrorAction SilentlyContinue
    Get-Process -Name ngrok, cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1
    Ensure-BackgroundService
}

function Stop-BackgroundServiceCompletely {
    Write-Host "`n[!] กำลังหยุดการทำงานของเซิร์ฟเวอร์และ Tunnel พื้นหลัง..." -ForegroundColor Red
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($task) {
        try { Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue } catch {}
    }
    Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue | Where-Object {
        $_.CommandLine -like "*run_service.ps1*"
    } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object {
        try { (Get-CimInstance Win32_Process -Filter "ProcessId = $($_.Id)").CommandLine -like "*server.py*" } catch { $false }
    } | Stop-Process -Force -ErrorAction SilentlyContinue
    Get-Process -Name ngrok, cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Write-Host "[✓] หยุดระบบเรียบร้อยแล้ว" -ForegroundColor Green
}

function Show-Dashboard {
    $secret = Get-Secret
    $urlFile = "$workDir\current_tunnel_url.txt"
    $ngrokPublic = Get-NgrokPublicUrl
    $fullUrl = if ($ngrokPublic) { "$ngrokPublic/$secret/mcp" } elseif (Test-Path $urlFile) { (Get-Content $urlFile -Raw).Trim() } else { "http://127.0.0.1:8000/$secret/mcp" }

    try { Set-Clipboard -Value $fullUrl; $clipOk = $true } catch { $clipOk = $false }

    $serverOk = Test-LocalServer
    $ngrokCount = @(Get-Process -Name ngrok -ErrorAction SilentlyContinue).Count
    $cfCount = @(Get-Process -Name cloudflared -ErrorAction SilentlyContinue).Count
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    $autoStatus = if ($task) { "เปิดใช้งานอัตโนมัติทุกครั้งที่เปิดเครื่อง ($($task.State))" } else { "ยังไม่ได้ตั้งค่า Auto-Start" }

    Clear-Host
    Write-Host "================================================================================" -ForegroundColor Green
    Write-Host "          Gemini PC Workspace Pro - ระบบลิงก์ MCP ถาวร (24/7 Stable)           " -ForegroundColor White -BackgroundColor DarkGreen
    Write-Host "================================================================================" -ForegroundColor Green
    Write-Host ""
    Write-Host "  เซิร์ฟเวอร์ในเครื่อง (Port 8000) : " -NoNewline
    if ($serverOk) { Write-Host "ออนไลน์ (Healthy)" -ForegroundColor Green } else { Write-Host "ออฟไลน์!" -ForegroundColor Red }
    Write-Host "  สถานะ Tunnel สาธารณะ          : " -NoNewline
    if ($ngrokPublic) {
        Write-Host "ออนไลน์ถาวร (ngrok: $ngrokPublic | Agents: $ngrokCount)" -ForegroundColor Green
    } elseif ($fullUrl -like "https://*") {
        Write-Host "ออนไลน์ ($fullUrl | Agents: $($ngrokCount + $cfCount))" -ForegroundColor Green
    } else {
        Write-Host "กำลังเชื่อมต่อ/ตรวจสอบ..." -ForegroundColor Yellow
    }
    Write-Host "  เปิดอัตโนมัติเมื่อบูต Windows   : " -NoNewline
    Write-Host $autoStatus -ForegroundColor Cyan
    Write-Host ""
    Write-Host "  ลิงก์ถาวรสำหรับ Google Gemini / AI:" -ForegroundColor Cyan
    Write-Host "  $fullUrl" -ForegroundColor Yellow
    Write-Host ""
    if ($clipOk) {
        Write-Host "  [✓] คัดลอก URL ลงคลิปบอร์ดให้อัตโนมัติแล้ว (กด Ctrl+V วางได้เลย)" -ForegroundColor Green
    }
    Write-Host ""
    Write-Host "================================================================================" -ForegroundColor DarkGray
    Write-Host "  [O] เปิด Google Gemini          [C] คัดลอก URL อีกครั้ง" -ForegroundColor White
    Write-Host "  [W] เปิด Web UI & Terminal      [T] ทดสอบเชื่อมต่อลิงก์จริง" -ForegroundColor White
    Write-Host "  [R] รีสตาร์ตระบบพื้นหลังใหม่    [Q] ปิดหน้าต่างนี้ (ยังรันต่อ 24 ชม.)" -ForegroundColor Cyan
    Write-Host "  [X] หยุดระบบ MCP พื้นหลังทั้งหมด" -ForegroundColor Red
    Write-Host "================================================================================" -ForegroundColor DarkGray
    return $fullUrl
}

Ensure-BackgroundService
$fullUrl = Show-Dashboard
if ($OpenWebUI) {
    Start-Process "http://127.0.0.1:8000/"
}

while ($true) {
    if ($Host.UI.RawUI.KeyAvailable) {
        $key = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown").Character
        if ($key -eq 'o' -or $key -eq 'O') {
            Start-Process "https://gemini.google.com"
            Write-Host "`n[✓] เปิด https://gemini.google.com แล้ว" -ForegroundColor Green
        } elseif ($key -eq 'w' -or $key -eq 'W') {
            Start-Process "http://127.0.0.1:8000/"
            Write-Host "`n[✓] เปิด Web UI & Built-in Terminal ที่ http://127.0.0.1:8000/ แล้ว" -ForegroundColor Green
        } elseif ($key -eq 'c' -or $key -eq 'C') {
            Set-Clipboard -Value $fullUrl
            Write-Host "`n[✓] คัดลอก URL ลงใน Clipboard เรียบร้อยแล้ว" -ForegroundColor Green
        } elseif ($key -eq 't' -or $key -eq 'T') {
            Write-Host "`n[*] กำลังทดสอบยิง Request จริงไปที่ $fullUrl ..." -ForegroundColor Yellow
            try {
                $body = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"dashboard-check","version":"1.0"}}}'
                $resp = Invoke-WebRequest -Uri $fullUrl -Method Post -Body $body -ContentType "application/json" -Headers @{ "Accept" = "application/json, text/event-stream" } -UseBasicParsing -TimeoutSec 10
                Write-Host "[✓] ผ่าน! HTTP $($resp.StatusCode) - ลิงก์ใช้งานได้ปกติ 100%" -ForegroundColor Green
            } catch {
                Write-Host "[!] ทดสอบไม่ผ่าน: $($_.Exception.Message)" -ForegroundColor Red
            }
        } elseif ($key -eq 'r' -or $key -eq 'R') {
            Restart-BackgroundService
            $fullUrl = Show-Dashboard
        } elseif ($key -eq 'q' -or $key -eq 'Q') {
            Write-Host "`n[✓] ปิดหน้าต่าง Dashboard แล้ว (เซิร์ฟเวอร์และลิงก์ถาวรยังคงทำงานต่อในพื้นหลัง)" -ForegroundColor Cyan
            break
        } elseif ($key -eq 'x' -or $key -eq 'X') {
            Stop-BackgroundServiceCompletely
            break
        }
    }
    Start-Sleep -Milliseconds 200
}
