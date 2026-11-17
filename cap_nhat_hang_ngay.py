"""CHẠY MỖI NGÀY (sau 15h30, khi phiên đã đóng cửa): cập nhật dữ liệu mới nhất.

Lấy lại 7 ngày gần nhất để bổ sung dữ liệu đến muộn / được SSI sửa đổi;
dòng trùng (mã, ngày) sẽ được thay thế, không bị nhân đôi.

Cách chạy:
    python cap_nhat_hang_ngay.py
"""
import logging
import sys
from datetime import timedelta

from src import config
from src.data import collector, storage
from src.ssi_api.client import SSIAPIError, tao_client_tu_env


def main():
    config.cai_dat_log()
    log = logging.getLogger("hang_ngay")
    client = tao_client_tu_env()
    conn = storage.ket_noi()

    moi_nhat = storage.ngay_moi_nhat_gia(conn)
    if moi_nhat is None:
        print("Chưa có dữ liệu lịch sử. Hãy chạy: python thu_thap_lich_su.py")
        sys.exit(1)

    den = collector.hom_nay_vn()
    tu = collector.doc_ngay(moi_nhat) - timedelta(days=config.SO_NGAY_LAY_LAI)
    log.info("=== CẬP NHẬT HẰNG NGÀY %s -> %s ===", tu, den)
    try:
        cac_ma = collector.lay_danh_sach_ma(client, conn)   # làm mới rổ (VN30 có thể đổi kỳ)
        collector.thu_thap_chi_so(client, conn, tu, den)
        collector.thu_thap_gia(client, conn, cac_ma, tu, den)
        collector.thu_thap_thi_truong(client, conn, tu, den, lay_lai_tu=tu)
    except SSIAPIError as e:
        log.error("DỪNG do lỗi API: %s", e)
        storage.ghi_nhat_ky(conn, "cap_nhat_hang_ngay", 0, "LOI", str(e))
        sys.exit(1)

    print(f"\nĐã cập nhật. Phiên mới nhất trong CSDL: {storage.ngay_moi_nhat_gia(conn)}")
    print(f"Số yêu cầu đã gửi tới SSI: {client.so_lan_goi}")
    conn.close()


if __name__ == "__main__":
    main()
