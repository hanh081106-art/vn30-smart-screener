@echo off
chcp 65001 >nul
REM Chay TU DONG moi ngay giao dich (Task Scheduler cua Windows goi file nay luc 14:05).
REM 1) Ghi so lenh toan san qua WebSocket SSI den 15:00
REM 2) Lay noi 1 phut + bang chi so tu SSI (REST) cho phien hom nay
REM 3) Xuat so lenh cuoi phien ra data_sample\so_lenh_cuoi_phien.db.gz, commit va day len GitHub
cd /d "%~dp0"
if not exist logs mkdir logs
set NHAT_KY=logs\tu_dong_hang_ngay.log
echo ===== %date% %time% bat dau ===== >> %NHAT_KY%
call ".venv\Scripts\activate.bat"
python ghi_du_lieu_trong_phien.py --den 15:00 >> %NHAT_KY% 2>&1
REM doi SSI cong bo du lieu cuoi ngay (thuong vai phut sau 15:00)
timeout /t 300 /nobreak >nul
python cap_nhat_hang_ngay.py >> %NHAT_KY% 2>&1
python bo_sung_nen_phut.py >> %NHAT_KY% 2>&1
python xuat_so_lenh_cuoi_phien.py >> %NHAT_KY% 2>&1
git add data_sample/so_lenh_cuoi_phien.db.gz >> %NHAT_KY% 2>&1
git commit data_sample/so_lenh_cuoi_phien.db.gz -m "Tu dong: so lenh cuoi phien %date%" >> %NHAT_KY% 2>&1
git pull --rebase --autostash >> %NHAT_KY% 2>&1
git push >> %NHAT_KY% 2>&1
echo ===== %date% %time% xong ===== >> %NHAT_KY%
