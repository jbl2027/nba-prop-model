# Reminder window opened by the Windows tasks from install_reminders.ps1 (home PC). Shows what is due and runs it on "y".
#   powershell -ExecutionPolicy Bypass -File scripts\reminder.ps1 -Job retrain|audit
param([ValidateSet("retrain", "audit")][string]$Job = "retrain")

$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $repo ".venv\Scripts\python.exe"
$env:PYTHONIOENCODING = "utf-8"
if ($Job -eq "retrain") {
    $title = "NBA props: monthly M6 minutes retrain"
    $cmds = @(,@("-m", "scripts.monthly_retrain"))
    $note = "Syncs the season from Supabase, updates injury reports, checks a candidate against the champion on the last 14 days, publishes only if it passes (~5-10 min)."
} else {
    $title = "NBA props: quarterly feature re-audit"
    $cmds = @(@("-m", "scripts.monthly_retrain", "--sync-only"), @("-m", "scripts.feature_audit"))
    $note = "Syncs the season, then permutation-audits every feature group (~20-40 min). Commit reference\feature_registry.json and the report afterwards."
}
Write-Host ""
Write-Host "== $title ==" -ForegroundColor Cyan
Write-Host $note
Write-Host "Repo: $repo"
$answer = Read-Host "Run it now? (y/n)"
if ($answer -eq "y") {
    Set-Location $repo
    foreach ($c in $cmds) {
        & $py @c
        if ($LASTEXITCODE -ne 0) { Write-Host "failed (exit $LASTEXITCODE)" -ForegroundColor Red; break }
    }
    Write-Host "Done. Report in $repo\reports\" -ForegroundColor Green
} else {
    Write-Host "Skipped. Run later with:  cd $repo; .venv\Scripts\python $($cmds[-1] -join ' ')"
}
