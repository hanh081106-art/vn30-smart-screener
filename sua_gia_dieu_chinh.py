"""KIỂM TRA VÀ SỬA LỊCH SỬ GIÁ LỆCH GỐC ĐIỀU CHỈNH (cổ tức, chia tách xảy ra sau lần tải trước).

    python sua_gia_dieu_chinh.py            # liệt kê mã bị lệch rồi tải lại toàn bộ lịch sử các mã đó
    python sua_gia_dieu_chinh.py --chi-xem  # chỉ liệt kê, không tải lại

Web và cap_nhat_hang_ngay.py cũng tự làm việc này sau mỗi lần cập nhật.
"""
import argparse
import sys
from datetime import date

from src import config
from src.data import collector, storage
from src.ssi_api.client import SSIAPIError, tao_client_tu_env


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chi-xem", action="store_true")
    a = ap.parse_args()
    config.cai_dat_log()
    conn = storage.ket_noi()
    lech = storage.ma_lech_goc_dieu_chinh(conn)
    print(f"Số mã lệch gốc điều chỉnh: {len(lech)}")
    for ma, ngay in sorted(lech.items()):
        print(f"  {ma}: lệch từ phiên {ngay}")
    if not lech or a.chi_xem:
        return
    try:
        kq = collector.sua_lech_goc_dieu_chinh(tao_client_tu_env(), conn, date.today())
    except SSIAPIError as e:
        print("DỪNG do lỗi API:", e)
        sys.exit(1)
    con_lai = storage.ma_lech_goc_dieu_chinh(conn)
    print(f"Đã tải lại {len(kq)} mã. Còn lệch sau khi sửa: {len(con_lai)} mã"
          + (f" ({', '.join(con_lai)})" if con_lai else ""))


if __name__ == "__main__":
    main()
