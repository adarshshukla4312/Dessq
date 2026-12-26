# Installs the daily Windows Task Scheduler job Dessq-Archive-And-Prune.
# Run once after adding Cloudflare D1/R2 credentials to .env.
$ErrorActionPreference = "Stop"
$TaskName = "Dessq-Archive-And-Prune"
$ScriptPath = Join-Path $PSScriptRoot "run_archive.ps1"

$Action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`""
$Trigger = New-ScheduledTaskTrigger -Daily -At "10:00AM"
$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Daily verify-before-prune archive of Dessq Cloudflare D1 traces and R2 audio." `
    -Force | Out-Null

Write-Output "Registered scheduled task '$TaskName' (daily 10:00 AM + catch-up on wake)."
