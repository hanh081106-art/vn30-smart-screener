"""CHẠY TRONG GIỜ GIAO DỊCH: ghi dữ liệu WebSocket toàn sàn HOSE (nến phút, sổ lệnh, room ngoại);
riêng rổ VN30 lưu thêm sổ lệnh từng giây và từng lệnh khớp (phục vụ kiểm định H1).

Cách chạy (trước hoặc trong phiên, ví dụ 8h50):
    python ghi_du_lieu_trong_phien.py
Chương trình tự dừng lúc 15:00 (giờ VN), hoặc giờ chỉ định:  python ghi_du_lieu_trong_phien.py --den 11:35
Muốn dừng sớm: bấm Ctrl+C. (Trên GitHub Actions, workflow tự chạy file này - xem .github/workflows.)
Dữ liệu lưu ở data/intraday.db (không đưa lên GitHub vì dung lượng lớn).
"""
import argparse
import logging
import os
import sys
import time
from datetime import datetime

from dotenv import load_dotenv

from src import config
from src.data import storage
from src.data.cleaning import VN_TZ
from src.data.intraday import BoGhi, dang_ky_toan_san, ket_noi_intraday

def main():
    p = argparse.ArgumentParser(description="Ghi dữ liệu trong phiên qua WebSocket SSI")
    p.add_argument("--den", default="15:00", help="Giờ dừng HH:MM (giờ VN), mặc định 15:00")
    gio, phut = (int(x) for x in p.parse_args().den.split(":"))
    GIO_DUNG = (gio, phut)
    config.cai_dat_log("trong_phien.log")
    log = logging.getLogger("trong_phien")
    load_dotenv()
    try:
        from ssi_sdk import Auth, Config, Stream
    except ImportError:
        print("Chưa cài thư viện ssi-sdk. Chạy: pip install -r requirements.txt")
        sys.exit(1)

    conn_ngay = storage.ket_noi()
    vn30 = storage.doc_danh_sach_ma(conn_ngay)
    toan_bo = storage.doc_danh_sach_ma(conn_ngay, config.MA_TOAN_BO) or vn30
    conn_ngay.close()
    if not vn30:
        print("Chưa có danh sách VN30. Hãy chạy: python thu_thap_lich_su.py")
        sys.exit(1)

    conn = ket_noi_intraday()
    bo_ghi = BoGhi(conn, ma_chi_tiet=vn30, ma_hop_le=toan_bo)
    bo_ghi.bat_dau()

    def khi_doi_ket_noi(ev):
        trang_thai = getattr(ev, "state", str(ev))
        log.info("Trạng thái kết nối: %s", ev)
        bo_ghi.su_kien(str(trang_thai), str(ev))

    cfg = Config(client_id=os.getenv("SSI_CLIENT_ID", ""), api_key=os.getenv("SSI_API_KEY"),
                 api_secret=os.getenv("SSI_API_SECRET"))
    try:
        with Auth(cfg) as auth:
            auth.authenticate()                      # dữ liệu thị trường: không cần OTP
            with Stream(auth) as stream:
                s = stream.streaming
                s.on_data = bo_ghi.nhan
                s.on_connection = khi_doi_ket_noi
                s.connect()
                cach = dang_ky_toan_san(s, toan_bo, bo_ghi.su_kien)
                log.info("Đăng ký: %s · lưu chi tiết từng giây cho %d mã VN30", cach, len(vn30))
                while True:
                    time.sleep(15)
                    bay_gio = datetime.now(VN_TZ)
                    log.info("Đã lưu: %s | bỏ qua: %s | thông điệp cuối: %s",
                             {k: v for k, v in bo_ghi.dem.items() if k != "bo_qua"},
                             bo_ghi.ly_do_bo_qua or 0, bo_ghi.lan_cuoi_nhan)
                    if (bay_gio.hour, bay_gio.minute) >= GIO_DUNG:
                        log.info("Đã đến %02d:%02d, kết thúc phiên ghi.", *GIO_DUNG)
                        break
    except KeyboardInterrupt:
        log.info("Người dùng dừng chương trình (Ctrl+C).")
    except Exception as e:
        log.exception("Lỗi WebSocket: %s", e)
        bo_ghi.su_kien("error", repr(e))
    finally:
        bo_ghi.su_kien("stop", str(bo_ghi.dem))
        bo_ghi.dung()
        conn.close()
        print("\nTổng kết:", bo_ghi.dem, "| lý do bỏ qua:", bo_ghi.ly_do_bo_qua)


if __name__ == "__main__":
    main()
