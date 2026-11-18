@echo off
REM Bam dup MOT LAN de cai lich: Windows tu chay TU_DONG_HANG_NGAY.bat luc 14:05 thu Hai - thu Sau.
REM May dang ngu (Sleep) se duoc danh thuc; may TAT HAN thi khong chay duoc.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0cai_lich_tu_dong.ps1"
if errorlevel 1 (
  echo [LOI] Khong cai duoc lich. Chup man hinh gui lai.
) else (
  echo.
  echo Da cai lich: thu Hai - thu Sau luc 14:05 may tu ghi so lenh va day len GitHub.
  echo Kiem tra: mo Task Scheduler, tim SmartScreener_GhiSoLenh. Nhat ky: logs\tu_dong_hang_ngay.log
)
pause
