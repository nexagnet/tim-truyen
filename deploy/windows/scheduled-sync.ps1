# One scheduled source sync (no translation). Called by Task Scheduler; see docs/SCHEDULED_SYNC.md.
# Logs go to logs\scheduled-sync-YYYYMMDD.log next to the repo; logs older than 30 days are removed.
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $Repo
$Logs = Join-Path $Repo "logs"
New-Item -ItemType Directory -Force -Path $Logs | Out-Null
$Log = Join-Path $Logs ("scheduled-sync-{0:yyyyMMdd}.log" -f (Get-Date))
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
# Politeness: at least 2 s between requests to the source on scheduled runs.
if (-not $env:CRAWLER_MIN_INTERVAL_SECONDS) { $env:CRAWLER_MIN_INTERVAL_SECONDS = "2" }
"=== $(Get-Date -Format s) start" | Out-File -Append -Encoding utf8 $Log
& $Python -m scripts.scheduled_sync --novels 30 --pause 15 --max-minutes 50 *>> $Log
$Code = $LASTEXITCODE
& $Python -m scripts.check_raw_data *>> $Log
"=== $(Get-Date -Format s) end, exit $Code" | Out-File -Append -Encoding utf8 $Log
Get-ChildItem $Logs -Filter "scheduled-sync-*.log" | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
exit $Code
