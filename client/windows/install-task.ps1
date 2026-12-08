$script   = Join-Path $PSScriptRoot "tokenledger-push.cmd"   # runs from the repo checkout
$minute   = Get-Random -Minimum 0 -Maximum 60
# conhost --headless: runs without a console window flashing up every hour
$action   = New-ScheduledTaskAction -Execute "conhost.exe" -Argument "--headless cmd.exe /c `"$script`""
$trigger  = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes($minute) `
                                     -RepetitionInterval (New-TimeSpan -Hours 1)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
                                         -DontStopIfGoingOnBatteries `
                                         -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName "tokenledger-push" -Action $action -Trigger $trigger `
                       -Settings $settings -Description "Push ccusage data to tokenledger" -Force
