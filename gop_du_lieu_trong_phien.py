"""Gộp các file intraday.db (tải từ GitHub Actions hoặc từ máy khác) vào data/intraday.db.
Dòng trùng tự bỏ qua nhờ khóa duy nhất.

Cách dùng: đặt các file .db (hoặc thư mục giải nén từ artifact) vào thư mục du_lieu_tai_ve/ rồi chạy:
    python gop_du_lieu_trong_phien.py
"""
import sqlite3
import sys
from pathlib import Path

from src import config
from src.data.intraday import ket_noi_intraday

NGUON = config.GOC / "du_lieu_tai_ve"


def gop(file_nguon: Path, dich: sqlite3.Connection) -> dict:
    dem = {}
    dich.execute("ATTACH DATABASE ? AS nguon", (str(file_nguon),))
    for bang, lenh in [("quotes", "INSERT OR IGNORE"), ("trades", "INSERT OR IGNORE"),
                       ("rooms", "INSERT OR IGNORE"), ("stream_events", "INSERT")]:
        truoc = dich.execute(f"SELECT COUNT(*) FROM main.{bang}").fetchone()[0]
        cot = [r[1] for r in dich.execute(f"PRAGMA main.table_info({bang})")]
        dich.execute(f"{lenh} INTO main.{bang} ({','.join(cot)}) SELECT {','.join(cot)} FROM nguon.{bang}")
        dem[bang] = dich.execute(f"SELECT COUNT(*) FROM main.{bang}").fetchone()[0] - truoc
    dich.commit()
    dich.execute("DETACH DATABASE nguon")
    return dem


def main():
    cac_file = sorted(NGUON.rglob("*.db")) if NGUON.exists() else []
    if not cac_file:
        print(f"Không thấy file .db nào trong {NGUON}. Hãy tải artifact về và giải nén vào đó.")
        sys.exit(1)
    dich = ket_noi_intraday()
    for f in cac_file:
        print(f"{f.relative_to(config.GOC)}: thêm {gop(f, dich)}")
    tong = dich.execute("SELECT substr(trading_time,1,10), COUNT(*), COUNT(DISTINCT symbol) "
                        "FROM quotes GROUP BY 1 ORDER BY 1").fetchall()
    print("\nDữ liệu sổ lệnh theo ngày (ngày, số bản ghi, số mã):")
    for d in tong:
        print("  ", d)
    dich.close()


if __name__ == "__main__":
    main()
