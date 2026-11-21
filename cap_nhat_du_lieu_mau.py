"""Đóng gói dữ liệu hiện tại (data/screener.db) thành data_sample/screener.db.gz để đưa lên GitHub.
Người chạy web lần đầu (chưa có key) dùng bản này; web tự giải nén. Chạy trước khi nộp bài:
    python cap_nhat_du_lieu_mau.py
"""
import gzip
import shutil
import sqlite3

from src import config
from src.data import storage

thu_muc = config.GOC / "data_sample"
thu_muc.mkdir(exist_ok=True)
tam = thu_muc / "screener_tam.db"
shutil.copy(config.DB_PATH, tam)
c = storage.ket_noi(tam)
storage.chi_giu_hose(c)                # chỉ giữ cổ phiếu HOSE (phạm vi sản phẩm)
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

# ---------- Bản lưu dữ liệu thật của phiên gần nhất (lấy từ SSI) ----------
# Để người mở web NGOÀI giờ giao dịch trên máy khác (vd máy thầy, chưa từng ghi WebSocket) vẫn thấy bảng giá cuối phiên
# đầy đủ như lúc đóng cửa: sổ lệnh cuối, nến 1 phút mọi mã, khối ngoại, bảng chỉ số. Kèm dữ liệu sổ lệnh VN30 đến hết
# ngày chốt H1 để kết quả kiểm định H1 tái lập được trên máy khác.
from src.data.intraday import DB_INTRADAY, ket_noi_intraday

NGAY_CHOT_H1 = "2026-11-17"
if DB_INTRADAY.exists():
    tam = thu_muc / "trong_phien_tam.db"
    if tam.exists():
        tam.unlink()
    moi = ket_noi_intraday(tam)                      # tạo đủ cấu trúc bảng
    moi.execute(f"ATTACH DATABASE '{DB_INTRADAY.as_posix()}' AS goc")
    ngay = (moi.execute("SELECT MAX(substr(minute, 1, 10)) FROM goc.trade_minute").fetchone() or [None])[0]
    dem = {}
    if ngay:
        lenh = {
            "quote_latest": f"SELECT * FROM goc.quote_latest WHERE substr(trading_time, 1, 10) = '{ngay}'",
            "room_latest": f"SELECT * FROM goc.room_latest WHERE substr(trading_time, 1, 10) = '{ngay}'",
            "trade_minute": f"SELECT * FROM goc.trade_minute WHERE substr(minute, 1, 10) = '{ngay}'",
            "quote_minute": f"SELECT * FROM goc.quote_minute WHERE substr(minute, 1, 10) = '{ngay}'",
            "quotes": f"SELECT * FROM goc.quotes WHERE substr(trading_time, 1, 10) <= '{NGAY_CHOT_H1}'",
            "index_day": "SELECT * FROM goc.index_day",
            "index_minute": f"SELECT * FROM goc.index_minute WHERE substr(minute, 1, 10) = '{ngay}'",
            "chi_so_ma": "SELECT * FROM goc.chi_so_ma",
            "nua_phien": "SELECT * FROM goc.nua_phien",          # lịch sử nửa phiên cho trang Dự báo
        }
        for bang, sql in lenh.items():
            try:
                cot = [r[1] for r in moi.execute(f"PRAGMA main.table_info({bang})")]
                cot_goc = {r[1] for r in moi.execute(f"PRAGMA goc.table_info({bang})")}
                chung = [c_ for c_ in cot if c_ in cot_goc]
                moi.execute(f"INSERT OR REPLACE INTO main.{bang} ({','.join(chung)}) "
                            f"SELECT {','.join(chung)} FROM ({sql})")
                dem[bang] = moi.execute(f"SELECT COUNT(*) FROM main.{bang}").fetchone()[0]
            except sqlite3.OperationalError as e:      # bảng chưa có trong CSDL cũ -> bỏ qua
                dem[bang] = f"bỏ qua ({e})"
        moi.commit()
    moi.execute("DETACH DATABASE goc")
    from src.data.chi_so import TEN_CHI_SO
    from src.data.intraday import chi_giu_ma
    c = storage.ket_noi()
    giu = storage.ma_hose(c)
    c.close()
    chi_giu_ma(moi, giu, TEN_CHI_SO)       # chỉ giữ cổ phiếu HOSE và hai chỉ số VNINDEX, VN30
    moi.execute("VACUUM")
    moi.close()
    with open(tam, "rb") as f_in, gzip.open(thu_muc / "trong_phien.db.gz", "wb", compresslevel=9) as f_out:
        shutil.copyfileobj(f_in, f_out)
    tam.unlink()
    print(f"Bản lưu dữ liệu phiên {ngay}: {dem} -> data_sample/trong_phien.db.gz "
          f"({(thu_muc / 'trong_phien.db.gz').stat().st_size / 1e6:.1f} MB)")
else:
    print("Chưa có data/intraday.db -> không đóng gói dữ liệu phiên.")
