"""Sao chép dữ liệu hiện tại (data/screener.db) sang data_sample/ để đưa lên GitHub.
Người chạy web lần đầu (chưa có key) sẽ dùng bản này. Chạy trước khi nộp bài:
    python cap_nhat_du_lieu_mau.py
"""
import shutil
import sqlite3

from src import config

dich = config.GOC / "data_sample" / "screener.db"
dich.parent.mkdir(exist_ok=True)
shutil.copy(config.DB_PATH, dich)
c = sqlite3.connect(dich)
print("Đã sao chép:", c.execute("SELECT COUNT(*), MIN(trading_date), MAX(trading_date) FROM stock_daily").fetchone())
c.close()
