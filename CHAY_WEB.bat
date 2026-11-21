@echo off
chcp 65001 >nul
title Smart Screener HOSE
cd /d "%~dp0"
echo ================================================
echo    Smart Screener HOSE - dang khoi dong
echo    Dung dong cua so nay khi dang dung web.
echo ================================================
where python >nul 2>nul
if errorlevel 1 goto KHONG_CO_PYTHON
if exist ".venv\Scripts\python.exe" goto CAI_THU_VIEN
echo Lan chay dau: dang tao moi truong Python, mat khoang 1 phut...
python -m venv .venv
if errorlevel 1 goto LOI_VENV
:CAI_THU_VIEN
call ".venv\Scripts\activate.bat"
echo Dang kiem tra thu vien. Lan dau mat khoang 3-5 phut, cac lan sau vai giay...
python -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto LOI_THU_VIEN
echo Dang mo web tai http://localhost:8501 - trinh duyet se tu mo sau vai giay.
start "" cmd /c "timeout /t 8 >nul & start http://localhost:8501"
python -m streamlit run app.py
pause
exit /b 0
:KHONG_CO_PYTHON
echo [LOI] May chua cai Python.
echo Tai tai https://www.python.org/downloads/ va nho tick o "Add python.exe to PATH" khi cai.
pause
exit /b 1
:LOI_VENV
echo [LOI] Khong tao duoc moi truong Python. Thu cai lai Python 3.10 tro len.
pause
exit /b 1
:LOI_THU_VIEN
echo [LOI] Cai thu vien that bai. Kiem tra mang Internet roi bam dup lai file nay.
pause
exit /b 1
