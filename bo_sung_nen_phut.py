"""BỔ SUNG NẾN 1 PHÚT CHO CÁC MÃ CHƯA CÓ DỮ LIỆU TRONG PHIÊN (lấy lại từ REST của SSI sau phiên).

Web cũng tự làm việc này sau 15:05 mỗi ngày (khi đang mở). Script này để chạy riêng, ví dụ cho phiên đã qua.

Cách chạy:
    python bo_sung_nen_phut.py                     # phiên mới nhất trong dữ liệu ngày, mọi mã có giao dịch
    python bo_sung_nen_phut.py --ngay 2026-11-17   # một phiên cụ thể (SSI chỉ lưu nến phút của 1 năm gần nhất)
    python bo_sung_nen_phut.py --ma CII,FPT        # chỉ một vài mã
"""
import argparse
import logging
import sys
import time

from src import config
from src.data import storage
from src.data.intraday import ket_noi_intraday
from src.data.nen_phut_rest import bo_sung_nen_phut, ma_can_bo_sung
from src.ssi_api.client import SSIAPIError, tao_client_tu_env


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ngay", help="YYYY-MM-DD (mặc định: phiên mới nhất trong dữ liệu ngày)")
    ap.add_argument("--ma", help="danh sách mã, cách nhau bởi dấu phẩy")
    a = ap.parse_args()
    config.cai_dat_log()
    log = logging.getLogger("nen_phut")
    conn = storage.ket_noi()
    ngay = a.ngay or storage.ngay_moi_nhat_gia(conn)
    ngay_dong = conn.execute("SELECT symbol, close FROM stock_daily WHERE trading_date = ? AND match_volume > 0",
                             [ngay]).fetchall()
    conn.close()
    if not ngay_dong:
        print(f"Không có dữ liệu ngày {ngay} trong CSDL. Hãy chạy: python cap_nhat_hang_ngay.py")
        sys.exit(1)
    gia = dict(ngay_dong)
    cac_ma = [m.strip().upper() for m in a.ma.split(",")] if a.ma else sorted(gia)
    conn_i = ket_noi_intraday()
    can = ma_can_bo_sung(conn_i, ngay, cac_ma)
    print(f"Phiên {ngay}: {len(cac_ma)} mã có giao dịch, {len(can)} mã cần bổ sung nến 1 phút "
          f"(ước tính {len(can) * 0.45 / 60:.0f} phút).")
    bat_dau = time.time()
    client = tao_client_tu_env()
    if not a.ma:                                   # bảng chỉ số (VNINDEX, VN30, HNX30, VNXALL, HNX, UPCoM)
        from datetime import datetime, timedelta
        from src.data.chi_so import cap_nhat_chi_so
        tu = (datetime.strptime(ngay, "%Y-%m-%d") - timedelta(days=30)).strftime("%Y-%m-%d")
        try:
            kq_cs = cap_nhat_chi_so(client, conn_i, ngay, tu, ngay)
            print("Chỉ số:", " · ".join(f"{k}: {v}" for k, v in kq_cs.items()))
        except SSIAPIError as e:
            print("Không lấy được bảng chỉ số:", e)
    if not can:
        conn_i.close()
        return
    try:
        kq = bo_sung_nen_phut(client, conn_i, ngay, can, gia, in_mau=True,
                              tien_do=lambda i, n: print(f"\r  {i}/{n}", end="", flush=True) if i % 10 == 0 or i == n else None)
    except SSIAPIError as e:
        log.error("DỪNG do lỗi API: %s", e)
        sys.exit(1)
    finally:
        conn_i.close()
    print(f"\nĐã lưu {kq['so_nen']} nến của {kq['so_ma']} mã. Không có dữ liệu: {kq['khong_co']} mã; "
          f"không đọc được thời điểm: {kq['khong_doc_duoc']} mã; lỗi: {kq['loi']} mã. "
          f"{client.so_lan_goi} yêu cầu, {(time.time() - bat_dau) / 60:.1f} phút.")


if __name__ == "__main__":
    main()
