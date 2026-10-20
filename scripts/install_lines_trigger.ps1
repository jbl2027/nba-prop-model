# Registers the "nbaprops-lines-trigger" scheduled task: runs scripts.trigger_lines every 30 min at :03/:33,
# wakes the PC to run, catches up after a missed start. Re-running replaces the task.
#   powershell -ExecutionPolicy Bypass -File scripts\install_lines_trigger.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\pythonw.exe"
$name = "nbaprops-lines-trigger"

$action = New-ScheduledTaskAction -Execute $py -Argument "-m scripts.trigger_lines" -WorkingDirectory $root
$start = (Get-Date).Date.AddHours(10).AddMinutes(3)
$trigger = New-ScheduledTaskTrigger -Once -At $start -RepetitionInterval (New-TimeSpan -Minutes 30) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
    -Description "Dispatch lines.yml (nba-prop-model) every 30 min; GitHub cron is unreliable." -Force | Out-Null
Get-ScheduledTask -TaskName $name | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
