"""CẬP NHẬT DỮ LIỆU NGÀY (web cũng tự làm việc này khi mở - script này để chạy riêng nếu muốn).

Cách chạy:
    python cap_nhat_hang_ngay.py
"""
import logging
import sys

from src import config
from src.data import collector, storage
from src.ssi_api.client import SSIAPIError, tao_client_tu_env


def main():
    config.cai_dat_log()
    log = logging.getLogger("hang_ngay")
    client = tao_client_tu_env()
    conn = storage.ket_noi()
    try:
        kq = collector.cap_nhat_tang_dan(client, conn)
    except SSIAPIError as e:
        log.error("DỪNG do lỗi API: %s", e)
        storage.ghi_nhat_ky(conn, "cap_nhat_hang_ngay", 0, "LOI", str(e))
        sys.exit(1)
    print(f"\nĐã cập nhật {kq['tu']} -> {kq['den']}. Phiên mới nhất trong CSDL: {kq['phien_moi_nhat']}")
    print(f"Số yêu cầu đã gửi tới SSI: {client.so_lan_goi}")
    conn.close()


if __name__ == "__main__":
    main()
