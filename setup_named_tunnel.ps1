<#
.SYNOPSIS
  สลับ gemini-pc-mcp จาก Quick Tunnel ไป Named Tunnel (domain ถาวร)
.USAGE
  .\setup_named_tunnel.ps1 -Token "eyJh..." -Hostname "pc.yourdomain.com"
#>
param(
    [Parameter(Mandatory = $true)][string]$Token,
    [Parameter(Mandatory = $true)][string]$Hostname,
    [switch]$InstallService
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$workDir = $PSScriptRoot
Set-Location $workDir

if ($Token -notmatch '^eyJ') {
    Write-Error "Token ไม่ถูกต้อง: ต้องขึ้นต้นด้วย eyJ... (คัดลอกมาจาก Cloudflare > Tunnels)"
    exit 1
}
$Hostname = $Hostname.Trim().ToLower()
if ($Hostname -notmatch '^[a-z0-9.-]+\.[a-z]{2,}$' -or $Hostname -match '^\.|\.$') {
    Write-Error "Hostname ไม่ถูกต้อง: ต้องเป็นโดเมนเช่น pc.yourdomain.com"
    exit 1
}

$secretFile = "$workDir\.mcp_secret"
if (-not (Test-Path $secretFile)) {
    $s = [System.Guid]::NewGuid().ToString("N").Substring(0, 24)
    Set-Content -Path $secretFile -Value $s -Encoding Ascii
}
$secret = (Get-Content $secretFile -Raw).Trim()

[System.IO.File]::WriteAllText("$workDir\.tunnel_token", $Token.Trim(), (New-Object System.Text.UTF8Encoding($false)))
[System.IO.File]::WriteAllText("$workDir\.tunnel_hostname", $Hostname, (New-Object System.Text.UTF8Encoding($false)))
if (Test-Path "$workDir\.ngrok_domain") { Remove-Item "$workDir\.ngrok_domain" -Force }
Write-Host "[+] เขียน .tunnel_token และ .tunnel_hostname แล้ว" -ForegroundColor Green

$cfExe = @(
    "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe",
    "$env:ProgramFiles\cloudflared\cloudflared.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $cfExe) { $cfExe = "cloudflared" }

if ($InstallService) {
    & $cfExe service uninstall 2>$null | Out-Null
    & $cfExe service install --token $Token
    Write-Host "[+] ติดตั้ง cloudflared service (auto-start ตอนบูต) แล้ว" -ForegroundColor Green
}

Write-Host "[*] รีสตาร์ท tunnel ด้วย Named Tunnel..." -ForegroundColor Cyan
Get-Process -Name cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 1

$logFile = "$workDir\tunnel.log"
if (Test-Path $logFile) { Remove-Item $logFile -Force }
Start-Process -FilePath $cfExe -ArgumentList "tunnel", "run", "--token", $Token -WorkingDirectory $workDir -RedirectStandardError $logFile -WindowStyle Hidden

$registered = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    if (Test-Path $logFile) {
        $c = Get-Content $logFile -Raw -ErrorAction SilentlyContinue
        if ($c -match 'Registered tunnel connection' -or $c -match 'tunnel.*connected') { $registered = $true; break }
        if ($c -match 'Unauthorized|not found') { break }
    }
}

$fullUrl = "https://$Hostname/$secret/mcp"
[System.IO.File]::WriteAllText("$workDir\current_tunnel_url.txt", $fullUrl, (New-Object System.Text.UTF8Encoding($false)))
try { Set-Clipboard -Value $fullUrl } catch {}

if (-not $registered) {
    Write-Host "[!] Tunnel ยังไม่ขึ้น ตรวจสอบ tunnel.log:" -ForegroundColor Red
    if (Test-Path $logFile) { Get-Content $logFile -Tail 20 }
    exit 1
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host " NAMED TUNNEL READY - Permanent URL" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
Write-Host " $fullUrl" -ForegroundColor Yellow
Write-Host " (คัดลอกใส่ Clipboard แล้ว)" -ForegroundColor Gray
