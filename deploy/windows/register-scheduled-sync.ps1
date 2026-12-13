# Registers "TruyenDichViet - Cao dinh ky" for the current user: every 6 hours from 03:00,
# only when the network is up, never two runs at once, stopped after 55 minutes.
# Run once in PowerShell from the repo:  powershell -ExecutionPolicy Bypass -File deploy\windows\register-scheduled-sync.ps1
# Remove:  Unregister-ScheduledTask -TaskName "TruyenDichViet - Cao dinh ky" -Confirm:$false
param([int]$EveryHours = 6, [string]$Start = "03:00")
$Script = Join-Path $PSScriptRoot "scheduled-sync.ps1"
$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Script`""
$Trigger = New-ScheduledTaskTrigger -Once -At $Start -RepetitionInterval (New-TimeSpan -Hours $EveryHours)
$Settings = New-ScheduledTaskSettingsSet -RunOnlyIfNetworkAvailable -StartWhenAvailable `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 55)
Register-ScheduledTask -TaskName "TruyenDichViet - Cao dinh ky" -Action $Action -Trigger $Trigger -Settings $Settings `
    -Description "Cao muc luc va chu goc tieng Trung (khong dich). Xem docs/SCHEDULED_SYNC.md" -Force
