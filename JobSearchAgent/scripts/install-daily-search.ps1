<#
.SYNOPSIS
  Run JobPilot AI's daily search even when the app is closed (Windows Task Scheduler).

.DESCRIPTION
  Adds a task for the current user that runs `pythonw -m app --run-due` at login and
  every 15 minutes. Each run searches only if the daily search is due (the time set on
  the Schedule & sources page, catching up if the computer was off), then exits; other
  runs finish in about a second. If the app is open, the two never search at the same time.
  The search log is data\logs\scheduled-search.log.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install-daily-search.ps1
  powershell -ExecutionPolicy Bypass -File scripts\install-daily-search.ps1 -Uninstall
#>
param([switch]$Uninstall)

$ErrorActionPreference = "Stop"
$TaskName = "JobPilot AI daily search"

if ($Uninstall) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed '$TaskName'. The daily search now runs only while the app is open."
    } else {
        Write-Host "'$TaskName' is not installed."
    }
    return
}

$root = Split-Path $PSScriptRoot -Parent
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) {
    throw "Python environment not found at $pythonw. Set up the app first (see README)."
}

$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m app --run-due" -WorkingDirectory $root
$triggers = @(
    (New-ScheduledTaskTrigger -AtLogOn -User $user),
    # No end date: repeats every 15 minutes indefinitely.
    (New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 15))
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
# Interactive: runs while you are signed in, with your saved email sign-ins; no password stored.
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings `
    -Principal $principal -Force `
    -Description "Runs the JobPilot AI daily job search when it is due, even if the app is closed." | Out-Null

Write-Host "Installed '$TaskName'."
Write-Host "The daily search will run at the time on the Schedule & sources page, even with the app closed."
Write-Host "Log: $(Join-Path $root 'data\logs\scheduled-search.log')"
Write-Host "To remove it: powershell -ExecutionPolicy Bypass -File scripts\install-daily-search.ps1 -Uninstall"
