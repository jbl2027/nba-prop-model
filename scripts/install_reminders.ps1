# Registers two Windows scheduled tasks for the current user (run once on the home PC; nothing runs without a "y"):
#   NBAProps monthly retrain  - first Monday of Nov-Jun, 10:00: reminder window for scripts.monthly_retrain
#   NBAProps feature audit    - first Monday of Jan / Apr / Jul / Oct, 10:30: reminder window for scripts.feature_audit
# The nightly monitor raises the same reminders in Supabase (model_alerts retrain_due / audit_due) if a job is late.
#   powershell -ExecutionPolicy Bypass -File scripts\install_reminders.ps1            # install / update
#   powershell -ExecutionPolicy Bypass -File scripts\install_reminders.ps1 -Remove    # remove both
param([switch]$Remove)

$script = Join-Path $PSScriptRoot "reminder.ps1"
$tasks = @(
    @{ Name = "NBAProps monthly retrain"; Job = "retrain"; Months = "NOV,DEC,JAN,FEB,MAR,APR,MAY,JUN"; Time = "10:00" },
    @{ Name = "NBAProps feature audit"; Job = "audit"; Months = "JAN,APR,JUL,OCT"; Time = "10:30" }
)
foreach ($t in $tasks) {
    schtasks /Delete /TN $t.Name /F 2>$null | Out-Null
    if ($Remove) { Write-Host "removed $($t.Name)"; continue }
    $action = "powershell -NoExit -ExecutionPolicy Bypass -File `"$script`" -Job $($t.Job)"
    schtasks /Create /TN $t.Name /TR $action /SC MONTHLY /MO FIRST /D MON /M $t.Months /ST $t.Time /F | Out-Null
    if ($LASTEXITCODE -eq 0) { Write-Host "installed $($t.Name): first Monday of $($t.Months) at $($t.Time)" }
    else { Write-Host "could not install $($t.Name) (exit $LASTEXITCODE)" -ForegroundColor Red }
}
