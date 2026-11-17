"""CHẠY MỘT LẦN: tải toàn bộ lịch sử của rổ VN30 và sàn HOSE vào data/screener.db

Cách chạy (trong Terminal, đã kích hoạt .venv):
    python thu_thap_lich_su.py
Tùy chọn khoảng thời gian:
    python thu_thap_lich_su.py --tu-ngay 2025/05/01 --den-ngay 2026/11/14
"""
import argparse
import logging
import sys
import time

from src import config
from src.data import collector, storage
from src.ssi_api.client import SSIAPIError, SSIBlockedError, tao_client_tu_env


def main():
    p = argparse.ArgumentParser(description="Tải lịch sử dữ liệu từ SSI FastConnect API")
    p.add_argument("--tu-ngay", default=config.NGAY_BAT_DAU_LICH_SU, help="YYYY/MM/DD")
    p.add_argument("--den-ngay", default=None, help="YYYY/MM/DD (mặc định: hôm nay)")
    args = p.parse_args()

    config.cai_dat_log()
    log = logging.getLogger("lich_su")
    tu = collector.doc_ngay(args.tu_ngay)
    den = collector.doc_ngay(args.den_ngay) if args.den_ngay else collector.hom_nay_vn()
    log.info("=== BẮT ĐẦU TẢI LỊCH SỬ %s -> %s ===", tu, den)
    bat_dau = time.time()

    client = tao_client_tu_env()
    conn = storage.ket_noi()
    try:
        collector.thu_thap_chi_so(client, conn, tu, den)   # chỉ số VN30 (benchmark)
        cac_ma = collector.lay_danh_sach_ma(client, conn)
        collector.thu_thap_gia(client, conn, cac_ma, tu, den)
        collector.thu_thap_thi_truong(client, conn, tu, den)
    except SSIBlockedError as e:
        log.error("DỪNG: %s", e)
        sys.exit(1)
    except SSIAPIError as e:
        log.error("DỪNG do lỗi API: %s", e)
        print("\n>>> Hãy chạy: python chan_doan_vn30.py  rồi gửi kết quả để kiểm tra.")
        sys.exit(1)

    print("\n===== ĐỘ PHỦ DỮ LIỆU THEO MÃ =====")
    print(storage.bao_cao_do_phu(conn).to_string(index=False))
    so_ngay_tt = conn.execute("SELECT COUNT(*), MIN(trading_date), MAX(trading_date) "
                              "FROM market_daily").fetchone()
    print(f"\nTổng hợp sàn HOSE: {so_ngay_tt[0]} phiên ({so_ngay_tt[1]} -> {so_ngay_tt[2]})")
    cs = conn.execute("SELECT COUNT(*), MIN(trading_date), MAX(trading_date) "
                      "FROM index_daily").fetchone()
    print(f"Chỉ số {config.CHI_SO_MAC_DINH}: {cs[0]} phiên ({cs[1]} -> {cs[2]})")
    print(f"Số yêu cầu đã gửi tới SSI: {client.so_lan_goi} | "
          f"Thời gian chạy: {time.time() - bat_dau:.0f} giây")
    conn.close()


if __name__ == "__main__":
    main()
