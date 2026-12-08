$script   = Join-Path $PSScriptRoot "tokenledger-push.cmd"   # runs from the repo checkout
# Daily, late evening; a random minute so hosts don't all post at once
$at       = (Get-Date).Date.AddHours(23).AddMinutes((Get-Random -Minimum 0 -Maximum 60))
# conhost --headless: runs without a console window flashing up
$action   = New-ScheduledTaskAction -Execute "conhost.exe" -Argument "--headless cmd.exe /c `"$script`""
$trigger  = New-ScheduledTaskTrigger -Daily -At $at
# StartWhenAvailable: if the PC was off or asleep at that time, run as soon as it's back
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
                                         -DontStopIfGoingOnBatteries `
                                         -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName "tokenledger-push" -Action $action -Trigger $trigger `
                       -Settings $settings -Description "Push ccusage data to tokenledger (daily)" -Force
