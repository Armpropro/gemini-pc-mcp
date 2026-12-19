$ErrorActionPreference = "Continue"
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$workDir = $PSScriptRoot
Set-Location $workDir

$serviceLog = "$workDir\service.log"
function Write-ServiceLog {
    param([string]$Message)
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$ts] $Message"
    Write-Output $line
    try { Add-Content -Path $serviceLog -Value $line -Encoding UTF8 } catch {}
}

# Single-instance mutex so duplicate supervisors never run concurrently
$createdNew = $false
$mutex = New-Object System.Threading.Mutex($true, "Local\GeminiPCWorkspaceSupervisor", [ref]$createdNew)
if (-not $createdNew) {
    Write-ServiceLog "Another supervisor instance is already active. Exiting."
    exit 0
}

try {
    # Rotate service log if over 512 KB
    if ((Test-Path $serviceLog) -and ((Get-Item $serviceLog).Length -gt 524288)) {
        Get-Content $serviceLog -Tail 300 | Set-Content "$serviceLog.tmp" -Encoding UTF8
        Move-Item "$serviceLog.tmp" $serviceLog -Force
    }

    $secret = (Get-Content "$workDir\.mcp_secret" -ErrorAction SilentlyContinue)
    if (-not $secret) {
        $secret = [System.Guid]::NewGuid().ToString("N").Substring(0, 24)
        Set-Content -Path "$workDir\.mcp_secret" -Value $secret -Encoding Ascii
    }
    $secret = $secret.Trim()

    function Resolve-Cloudflared {
        $found = @(
            "$workDir\cloudflared.exe",
            "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe",
            "$env:ProgramFiles\cloudflared\cloudflared.exe",
            "$env:LOCALAPPDATA\Programs\cloudflared\cloudflared.exe",
            "$env:LOCALAPPDATA\Microsoft\WinGet\Links\cloudflared.exe",
            "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Cloudflare.cloudflared_Microsoft.Winget.Source_8wekyb3d8bbwe\cloudflared.exe"
        ) | Where-Object { Test-Path $_ } | Select-Object -First 1
        if ($found) { return $found }
        $cmd = Get-Command cloudflared -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
        $target = "$workDir\cloudflared.exe"
        try {
            Write-ServiceLog "Downloading cloudflared.exe into $target ..."
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -Uri "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile $target -UseBasicParsing -TimeoutSec 120
            if (Test-Path $target) { return $target }
        } catch {
            Write-ServiceLog "Failed to download cloudflared.exe: $($_.Exception.Message)"
        }
        return "cloudflared"
    }

    function Resolve-Ngrok {
        $found = @(
            "$workDir\ngrok.exe",
            "$env:USERPROFILE\.local\bin\ngrok.exe",
            "$env:LOCALAPPDATA\Programs\ngrok\ngrok.exe",
            "$env:LOCALAPPDATA\Microsoft\WinGet\Links\ngrok.exe"
        ) | Where-Object { Test-Path $_ } | Select-Object -First 1
        if ($found) { return $found }
        $cmd = Get-Command ngrok -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
        $target = "$workDir\ngrok.exe"
        try {
            Write-ServiceLog "Downloading ngrok.exe into $target ..."
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            $zipTmp = "$env:TEMP\ngrok_dl.zip"
            Invoke-WebRequest -Uri "https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip" -OutFile $zipTmp -UseBasicParsing -TimeoutSec 120
            Expand-Archive -Path $zipTmp -DestinationPath $workDir -Force
            Remove-Item $zipTmp -Force -ErrorAction SilentlyContinue
            if (Test-Path $target) { return $target }
        } catch {
            Write-ServiceLog "Failed to download ngrok.exe: $($_.Exception.Message)"
        }
        return "ngrok"
    }

    $cfExe = $null
    $ngrokExe = $null

    $serverProc = $null
    $tunnelProc = $null
    $logFile = "$workDir\tunnel.log"
    $serverOutLog = "$workDir\server_stdout.log"
    $serverErrLog = "$workDir\server_stderr.log"
    $urlFile = "$workDir\current_tunnel_url.txt"

    function Test-ServerHealthy {
        try {
            $resp = Invoke-WebRequest -Uri "http://127.0.0.1:8000/healthz" -UseBasicParsing -TimeoutSec 3
            return ($resp.StatusCode -eq 200)
        } catch {
            return $false
        }
    }

    function Resolve-RustServer {
        $candidates = @(
            "$workDir\gemini-pc-mcp-core.exe",
            "$workDir\rust-core\target\release\gemini-pc-mcp-core.exe"
        )
        foreach ($c in $candidates) {
            if (Test-Path $c) { return $c }
        }
        return $null
    }

    function Stop-DuplicateServers {
        Get-Process -Name gemini-pc-mcp-core -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object {
            try {
                $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId = $($_.Id)").CommandLine
                $cmd -like "*server.py*"
            } catch { $false }
        } | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 400
    }

    function Stop-AllTunnels {
        if ($script:tunnelProc -and -not $script:tunnelProc.HasExited) {
            Stop-Process -Id $script:tunnelProc.Id -Force -ErrorAction SilentlyContinue
        }
        Get-Process -Name ngrok, cloudflared -ErrorAction SilentlyContinue | Where-Object {
            try {
                $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId = $($_.Id)").CommandLine
                $cmd -like "*8000*" -or $cmd -like "*ngrok-free*" -or $cmd -like "*trycloudflare*" -or $cmd -like "*tunnel run*"
            } catch { $true }
        } | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 600
    }

    function Start-Server {
        $rustExe = Resolve-RustServer
        $rustProcs = @(Get-Process -Name gemini-pc-mcp-core -ErrorAction SilentlyContinue)
        $pyProcs = @(Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object {
            try {
                $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId = $($_.Id)").CommandLine
                $cmd -like "*server.py*"
            } catch { $false }
        })

        if ($rustExe -and $rustProcs.Count -eq 1 -and $pyProcs.Count -eq 0 -and (Test-ServerHealthy)) {
            Write-ServiceLog "Rust MCP Server already healthy on PID: $($rustProcs[0].Id)"
            $script:serverProc = $rustProcs[0]
            return $true
        }
        if (-not $rustExe -and $pyProcs.Count -eq 1 -and (Test-ServerHealthy)) {
            Write-ServiceLog "Python MCP Server already healthy on PID: $($pyProcs[0].Id)"
            $script:serverProc = $pyProcs[0]
            return $true
        }

        if ($rustProcs.Count -gt 0 -or $pyProcs.Count -gt 0) {
            Write-ServiceLog "Stopping stale/duplicate MCP server(s)..."
            Stop-DuplicateServers
        }

        if ($rustExe) {
            Write-ServiceLog "Starting Rust MCP Core ($rustExe)..."
            $script:serverProc = Start-Process -FilePath $rustExe -WorkingDirectory $workDir -RedirectStandardOutput $serverOutLog -RedirectStandardError $serverErrLog -PassThru -WindowStyle Hidden
        } else {
            Write-ServiceLog "Starting Python MCP Server (fallback)..."
            $script:serverProc = Start-Process -FilePath "python" -ArgumentList "server.py" -WorkingDirectory $workDir -RedirectStandardOutput $serverOutLog -RedirectStandardError $serverErrLog -PassThru -WindowStyle Hidden
        }

        for ($i = 0; $i -lt 20; $i++) {
            Start-Sleep -Milliseconds 500
            if ($script:serverProc.HasExited) {
                Write-ServiceLog "ERROR: MCP Server exited early."
                return $false
            }
            if (Test-ServerHealthy) {
                $kind = if ($rustExe) { "Rust" } else { "Python" }
                Write-ServiceLog "$kind MCP Server healthy on PID: $($script:serverProc.Id)"
                return $true
            }
        }
        return (Test-ServerHealthy)
    }

    function Get-TunnelMode {
        if (Test-Path "$workDir\.ngrok_domain") { return "ngrok" }
        if (Test-Path "$workDir\.tunnel_token") { return "cf_named" }
        return "cf_quick"
    }

    function Test-NgrokHealthy {
        param([string]$ExpectedDomain)
        try {
            $data = Invoke-RestMethod -Uri "http://127.0.0.1:4040/api/tunnels" -TimeoutSec 3
            foreach ($t in $data.tunnels) {
                if ($t.public_url -eq "https://$ExpectedDomain") {
                    return $true
                }
            }
            return $false
        } catch {
            return $false
        }
    }

    function Start-Tunnel {
        $mode = Get-TunnelMode
        if ($mode -eq "ngrok") {
            if (-not $ngrokExe) { $ngrokExe = Resolve-Ngrok }
            $ngrokDomain = (Get-Content "$workDir\.ngrok_domain" -Raw).Trim()
            $existingNgrok = @(Get-Process -Name ngrok -ErrorAction SilentlyContinue)
            if ($existingNgrok.Count -eq 1 -and (Test-NgrokHealthy -ExpectedDomain $ngrokDomain)) {
                $script:tunnelProc = $existingNgrok[0]
                $fullUrl = "https://$ngrokDomain/$secret/mcp"
                Set-Content -Path $urlFile -Value $fullUrl -Encoding UTF8
                Write-ServiceLog "Reusing healthy ngrok PID $($existingNgrok[0].Id): $fullUrl"
                return $true
            }
        }

        Stop-AllTunnels
        if (Test-Path $logFile) { Remove-Item $logFile -Force -ErrorAction SilentlyContinue }

        if ($mode -eq "ngrok") {
            if (-not $ngrokExe) { $ngrokExe = Resolve-Ngrok }
            $ngrokDomain = (Get-Content "$workDir\.ngrok_domain" -Raw).Trim()
            Write-ServiceLog "Starting ngrok Tunnel (Permanent Static Domain: $ngrokDomain)..."
            $script:tunnelProc = Start-Process -FilePath $ngrokExe -ArgumentList "http", "8000", "--url", $ngrokDomain, "--log", $logFile, "--log-level", "warn" -WorkingDirectory $workDir -PassThru -WindowStyle Hidden
            $fullUrl = "https://$ngrokDomain/$secret/mcp"
            Set-Content -Path $urlFile -Value $fullUrl -Encoding UTF8

            for ($i = 0; $i -lt 20; $i++) {
                Start-Sleep -Milliseconds 500
                if ($script:tunnelProc.HasExited) {
                    Write-ServiceLog "ERROR: ngrok exited prematurely."
                    return $false
                }
                if (Test-NgrokHealthy -ExpectedDomain $ngrokDomain) {
                    Write-ServiceLog "READY_PERMANENT_URL: $fullUrl (PID: $($script:tunnelProc.Id))"
                    return $true
                }
            }
            Write-ServiceLog "READY_PERMANENT_URL (connecting): $fullUrl (PID: $($script:tunnelProc.Id))"
            return $true
        }

        if ($mode -eq "cf_named") {
            if (-not $cfExe) { $cfExe = Resolve-Cloudflared }
            $token = (Get-Content "$workDir\.tunnel_token" -Raw).Trim()
            $hostname = "localhost"
            if (Test-Path "$workDir\.tunnel_hostname") { $hostname = (Get-Content "$workDir\.tunnel_hostname" -Raw).Trim() }
            Write-ServiceLog "Starting Cloudflare Named Tunnel ($hostname)..."
            $script:tunnelProc = Start-Process -FilePath $cfExe -ArgumentList "tunnel", "run", "--token", $token -WorkingDirectory $workDir -RedirectStandardError $logFile -PassThru -WindowStyle Hidden
            $fullUrl = "https://$hostname/$secret/mcp"
            Set-Content -Path $urlFile -Value $fullUrl -Encoding UTF8
            Write-ServiceLog "READY_PERMANENT_URL: $fullUrl"
            return $true
        }

        if (-not $cfExe) { $cfExe = Resolve-Cloudflared }
        Write-ServiceLog "Starting Cloudflare Quick Tunnel (HTTP/2)..."
        $script:tunnelProc = Start-Process -FilePath $cfExe -ArgumentList "tunnel", "--protocol", "http2", "--edge-ip-version", "4", "--no-autoupdate", "--retries", "15", "--url", "http://127.0.0.1:8000" -WorkingDirectory $workDir -RedirectStandardError $logFile -PassThru -WindowStyle Hidden
        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Seconds 1
            if (Test-Path $logFile) {
                $content = Get-Content $logFile -Raw -ErrorAction SilentlyContinue
                if ($content -match '(https:\/\/[a-zA-Z0-9-]+\.trycloudflare\.com)') {
                    $fullUrl = "$($matches[1])/$secret/mcp"
                    Set-Content -Path $urlFile -Value $fullUrl -Encoding UTF8
                    Write-ServiceLog "READY_URL: $fullUrl"
                    return $true
                }
            }
        }
        return $false
    }

    # Initial startup
    Start-Server | Out-Null
    Start-Tunnel | Out-Null

    $tick = 0
    $serverFailStreak = 0
    $tunnelFailStreak = 0

    while ($true) {
        Start-Sleep -Seconds 10
        $tick++

        # Every tick: check process existence
        $needServerRestart = $false
        if (-not $serverProc -or $serverProc.HasExited) {
            Write-ServiceLog "Python MCP Server exited. Restarting..."
            $needServerRestart = $true
        } elseif ($tick % 3 -eq 0) {
            if (-not (Test-ServerHealthy)) {
                $serverFailStreak++
                if ($serverFailStreak -ge 3) {
                    Write-ServiceLog "Python MCP Server failed 3 health probes. Restarting..."
                    $needServerRestart = $true
                    $serverFailStreak = 0
                }
            } else {
                $serverFailStreak = 0
            }
        }

        if ($needServerRestart) {
            Start-Server | Out-Null
            Start-Sleep -Seconds 2
        }

        # Check tunnel health
        $mode = Get-TunnelMode
        $needTunnelRestart = $false

        if (-not $tunnelProc -or $tunnelProc.HasExited) {
            Write-ServiceLog "Tunnel process exited. Restarting..."
            $needTunnelRestart = $true
            $tunnelFailStreak = 0
        } elseif ($mode -eq "ngrok") {
            $ngrokCount = @(Get-Process -Name ngrok -ErrorAction SilentlyContinue).Count
            if ($ngrokCount -gt 1) {
                Write-ServiceLog "Detected $ngrokCount ngrok instances; consolidating to single instance..."
                $needTunnelRestart = $true
            } elseif ($tick % 3 -eq 0) {
                $ngrokDomain = (Get-Content "$workDir\.ngrok_domain" -Raw).Trim()
                if (-not (Test-NgrokHealthy -ExpectedDomain $ngrokDomain)) {
                    $tunnelFailStreak++
                    Write-ServiceLog "ngrok health probe failed ($tunnelFailStreak/3)..."
                    if ($tunnelFailStreak -ge 3) {
                        Write-ServiceLog "ngrok unresponsive for 3 checks (likely sleep/network drop). Restarting..."
                        $needTunnelRestart = $true
                        $tunnelFailStreak = 0
                    }
                } else {
                    $tunnelFailStreak = 0
                }
            }
        } elseif ((Test-Path $logFile)) {
            $tail = Get-Content $logFile -Tail 15 -ErrorAction SilentlyContinue
            if ($tail -match "Tunnel not found" -or $tail -match "Unauthorized") {
                Write-ServiceLog "Cloudflare tunnel session expired. Restarting..."
                $needTunnelRestart = $true
            }
        }

        if ($needTunnelRestart) {
            Start-Sleep -Seconds 2
            Start-Tunnel | Out-Null
        }
    }
} finally {
    if ($mutex) {
        try { $mutex.ReleaseMutex() } catch {}
        $mutex.Dispose()
    }
}
