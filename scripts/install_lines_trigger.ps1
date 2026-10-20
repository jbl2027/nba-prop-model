# Registers the "nbaprops-lines-trigger" scheduled task: runs scripts.trigger_lines every 5 min, 10:03 AM - 10:23 PM
# daily (it dispatches the :03/:33 slots and a pre-tip run ~10 min before each tip). Wakes the PC to run (only in
# that window), catches up after a missed start. Re-running replaces the task.
#   powershell -ExecutionPolicy Bypass -File scripts\install_lines_trigger.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\pythonw.exe"
$name = "nbaprops-lines-trigger"

$action = New-ScheduledTaskAction -Execute $py -Argument "-m scripts.trigger_lines" -WorkingDirectory $root
$start = (Get-Date).Date.AddHours(10).AddMinutes(3)
$trigger = New-ScheduledTaskTrigger -Daily -At $start
$trigger.Repetition = (New-ScheduledTaskTrigger -Once -At $start -RepetitionInterval (New-TimeSpan -Minutes 5) `
    -RepetitionDuration (New-TimeSpan -Hours 12 -Minutes 20)).Repetition
$settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
    -Description "Dispatch lines.yml (nba-prop-model): :03/:33 slots + ~10 min before each tip; GitHub cron is unreliable." -Force | Out-Null
Get-ScheduledTask -TaskName $name | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
