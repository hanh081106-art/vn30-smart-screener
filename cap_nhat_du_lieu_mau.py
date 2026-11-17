"""Đóng gói dữ liệu hiện tại (data/screener.db) thành data_sample/screener.db.gz để đưa lên GitHub.
Người chạy web lần đầu (chưa có key) dùng bản này; web tự giải nén. Chạy trước khi nộp bài:
    python cap_nhat_du_lieu_mau.py
"""
import gzip
import shutil
import sqlite3

from src import config

thu_muc = config.GOC / "data_sample"
thu_muc.mkdir(exist_ok=True)
tam = thu_muc / "screener_tam.db"
shutil.copy(config.DB_PATH, tam)
c = sqlite3.connect(tam)
c.execute("VACUUM")
so = c.execute("SELECT COUNT(DISTINCT symbol), COUNT(*), MIN(trading_date), MAX(trading_date) FROM stock_daily").fetchone()
c.close()
with open(tam, "rb") as f_in, gzip.open(thu_muc / "screener.db.gz", "wb", compresslevel=9) as f_out:
    shutil.copyfileobj(f_in, f_out)
tam.unlink()
cu = thu_muc / "screener.db"
if cu.exists():
    cu.unlink()                       # bản cũ không nén - đã thay bằng .gz
kich_thuoc = (thu_muc / "screener.db.gz").stat().st_size / 1e6
print(f"Đã đóng gói {so[0]} mã, {so[1]} dòng ({so[2]} -> {so[3]}) -> data_sample/screener.db.gz ({kich_thuoc:.1f} MB)")
