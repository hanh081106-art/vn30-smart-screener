"""Xuất SỔ LỆNH CUỐI PHIÊN (trạng thái mới nhất của mọi mã: 3 bước giá mua/bán, khối ngoại, room) của phiên gần nhất
trong data/intraday.db ra data_sample/so_lenh_cuoi_phien.db.gz (vài trăm KB).

Chạy tự động trên máy chủ GitHub sau mỗi phiên (workflow 'Ghi so lenh cuoi phien'), rồi commit vào kho mã. Ai tải dự án
về và mở web NGOÀI giờ giao dịch (vd thầy chấm bài) sẽ thấy bảng giá có sổ lệnh của phiên gần nhất, giống bảng điện
của công ty chứng khoán. Đây là dữ liệu thật nhận từ WebSocket của SSI, không suy diễn.
    python xuat_so_lenh_cuoi_phien.py
"""
import gzip
import shutil
import sqlite3
import sys

from src import config
from src.data.intraday import DB_INTRADAY, ket_noi_intraday


def main():
    if not DB_INTRADAY.exists():
        print("Chưa có data/intraday.db -> không có gì để xuất.")
        sys.exit(0)
    goc = sqlite3.connect(DB_INTRADAY)
    ngay = goc.execute("SELECT MAX(substr(trading_time, 1, 10)) FROM quote_latest").fetchone()[0]
    goc.close()
    if not ngay:
        print("Chưa có sổ lệnh nào trong data/intraday.db -> không xuất.")
        sys.exit(0)
    thu_muc = config.GOC / "data_sample"
    thu_muc.mkdir(exist_ok=True)
    tam = thu_muc / "so_lenh_tam.db"
    if tam.exists():
        tam.unlink()
    moi = ket_noi_intraday(tam)
    moi.execute(f"ATTACH DATABASE '{DB_INTRADAY.as_posix()}' AS goc")
    dem = {}
    for bang, cot_tg in (("quote_latest", "trading_time"), ("room_latest", "trading_time")):
        cot = [r[1] for r in moi.execute(f"PRAGMA main.table_info({bang})")]
        cot_goc = {r[1] for r in moi.execute(f"PRAGMA goc.table_info({bang})")}
        chung = ",".join(c for c in cot if c in cot_goc)
        moi.execute(f"INSERT OR REPLACE INTO main.{bang} ({chung}) SELECT {chung} FROM goc.{bang} "
                    f"WHERE substr({cot_tg}, 1, 10) = ?", [ngay])
        dem[bang] = moi.execute(f"SELECT COUNT(*) FROM main.{bang}").fetchone()[0]
    moi.commit()
    moi.execute("DETACH DATABASE goc")
    moi.execute("VACUUM")
    moi.close()
    with open(tam, "rb") as f_in, gzip.open(thu_muc / "so_lenh_cuoi_phien.db.gz", "wb", compresslevel=9) as f_out:
        shutil.copyfileobj(f_in, f_out)
    tam.unlink()
    print(f"Sổ lệnh cuối phiên {ngay}: {dem} -> data_sample/so_lenh_cuoi_phien.db.gz "
          f"({(thu_muc / 'so_lenh_cuoi_phien.db.gz').stat().st_size / 1e3:.0f} KB)")


if __name__ == "__main__":
    main()
