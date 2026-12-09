$ErrorActionPreference = "Stop"
$workDir = $PSScriptRoot
$scriptPath = "$workDir\run_service.ps1"
$taskName = "Gemini_PC_Workspace_MCP"

$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$scriptPath`"" `
    -WorkingDirectory $workDir

$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
$trigger.Delay = "PT10S"

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable `
    -Hidden

$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Limited

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description "24/7 Permanent MCP Server and ngrok static domain supervisor for Gemini PC Workspace Pro" `
    -Force | Out-Null

$t = Get-ScheduledTask -TaskName $taskName
Write-Output "REGISTERED: $($t.TaskName) | State: $($t.State) | ExecLimit: $($t.Settings.ExecutionTimeLimit) | OnBatteryAllow: $($t.Settings.AllowStartIfOnBatteries)"
