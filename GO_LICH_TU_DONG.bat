@echo off
REM Bam dup de go lich tu dong (sau khi da cham bai xong).
powershell -NoProfile -ExecutionPolicy Bypass -Command "Unregister-ScheduledTask -TaskName 'SmartScreener_GhiSoLenh' -Confirm:$false"
echo Da go lich SmartScreener_GhiSoLenh.
pause
