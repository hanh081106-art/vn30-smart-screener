"""CHẠY TRONG GIỜ GIAO DỊCH: ghi liên tục sổ lệnh, lệnh khớp, room ngoại của rổ VN30 qua WebSocket.

Cách chạy (trước hoặc trong phiên, ví dụ 8h50):
    python ghi_du_lieu_trong_phien.py
Chương trình tự dừng lúc 15:00 (giờ VN). Muốn dừng sớm: bấm Ctrl+C.
Dữ liệu lưu ở data/intraday.db (không đưa lên GitHub vì dung lượng lớn).
"""
import logging
import os
import sys
import time
from datetime import datetime

from dotenv import load_dotenv

from src import config
from src.data import storage
from src.data.cleaning import VN_TZ
from src.data.intraday import BoGhi, ket_noi_intraday

GIO_DUNG = (15, 0)


def main():
    config.cai_dat_log("trong_phien.log")
    log = logging.getLogger("trong_phien")
    load_dotenv()
    try:
        from ssi_sdk import Auth, Config, Stream
    except ImportError:
        print("Chưa cài thư viện ssi-sdk. Chạy: pip install -r requirements.txt")
        sys.exit(1)

    cac_ma = storage.doc_danh_sach_ma(storage.ket_noi())
    if not cac_ma:
        print("Chưa có danh sách VN30. Hãy chạy: python thu_thap_lich_su.py")
        sys.exit(1)

    conn = ket_noi_intraday()
    bo_ghi = BoGhi(conn)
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
                s.subscribe_symbol(cac_ma)
                log.info("Đang ghi %d mã: %s", len(cac_ma), ", ".join(cac_ma))
                bo_ghi.su_kien("subscribe", ",".join(cac_ma))
                while True:
                    time.sleep(30)
                    bay_gio = datetime.now(VN_TZ)
                    log.info("Đã lưu: %s | bỏ qua: %s | thông điệp cuối: %s",
                             {k: v for k, v in bo_ghi.dem.items() if k != "bo_qua"},
                             bo_ghi.ly_do_bo_qua or 0, bo_ghi.lan_cuoi_nhan)
                    if (bay_gio.hour, bay_gio.minute) >= GIO_DUNG:
                        log.info("Đã đến 15:00, kết thúc phiên ghi.")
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
