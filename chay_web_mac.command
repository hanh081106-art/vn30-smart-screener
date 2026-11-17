#!/bin/bash
# Bấm đúp để chạy trên macOS (lần đầu có thể cần: chuột phải > Open)
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Chưa cài Python 3: https://www.python.org/downloads/"; read -p "Enter để thoát"; exit 1; }
[ -x .venv/bin/python ] || python3 -m venv .venv
source .venv/bin/activate
python -m pip install -q --disable-pip-version-check -r requirements.txt || { echo "Cài thư viện thất bại, kiểm tra mạng."; read -p "Enter để thoát"; exit 1; }
(sleep 8; open http://localhost:8501) &
python -m streamlit run app.py
