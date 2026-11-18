# Cai lich Windows: chay TU_DONG_HANG_NGAY.bat luc 14:05 thu Hai - thu Sau (danh thuc may neu dang Sleep).
$thuMuc = $PSScriptRoot
$bat = Join-Path $thuMuc "TU_DONG_HANG_NGAY.bat"
$a = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"`"$bat`"`"" -WorkingDirectory $thuMuc
$t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 14:05
$s = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskName "SmartScreener_GhiSoLenh" -Action $a -Trigger $t -Settings $s -Force | Out-Null
Get-ScheduledTask -TaskName "SmartScreener_GhiSoLenh" | Select-Object TaskName, State | Format-Table
