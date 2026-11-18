"""CHẠY MỘT LẦN (người phát triển): tải lịch sử toàn bộ cổ phiếu HOSE + HNX + UPCoM vào data/screener.db

Lần đầu mất khoảng 35-40 phút (khoảng 700 mã x 4 lần gọi, có giãn cách để không vượt giới hạn tần suất).
CHẠY TIẾP ĐƯỢC: nếu bị dừng giữa chừng, chạy lại lệnh này sẽ bỏ qua phần đã tải.
Người dùng web KHÔNG cần chạy lệnh này: web dùng dữ liệu đã có và tự cập nhật phần còn thiếu ở chạy ngầm.

Cách chạy (trong Terminal, đã kích hoạt .venv):
    python thu_thap_lich_su.py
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
    p.add_argument("--den-ngay", default=None, help="YYYY/MM/DD (mặc định: phiên đã đóng cửa gần nhất)")
    args = p.parse_args()

    config.cai_dat_log()
    log = logging.getLogger("lich_su")
    tu = collector.doc_ngay(args.tu_ngay)
    if args.den_ngay:
        den = collector.doc_ngay(args.den_ngay)
    else:
        from datetime import datetime, timedelta
        from src.data.cleaning import VN_TZ
        den = collector.hom_nay_vn() if datetime.now(VN_TZ).hour >= 15 else collector.hom_nay_vn() - timedelta(days=1)
    log.info("=== BẮT ĐẦU TẢI LỊCH SỬ %s -> %s ===", tu, den)
    bat_dau = time.time()

    client = tao_client_tu_env()
    conn = storage.ket_noi()
    try:
        collector.thu_thap_chi_so(client, conn, tu, den)          # chỉ số VN30 (mốc so sánh)
        collector.lay_danh_sach_ma(client, conn)                  # 30 mã VN30
        cac_ma = collector.lay_danh_sach_toan_bo(client, conn)    # toàn bộ HOSE + HNX + UPCoM
        collector.lay_cac_nhom_chi_so(client, conn, cac_ma)       # VN100, Midcap, Smallcap, HNX30 (bộ lọc trên web)
        print(f"\nSẽ tải {len(cac_ma)} mã. Ước tính lần đầu: {len(cac_ma) * 4 * 0.6 / 60:.0f} phút "
              "(mã đã có dữ liệu sẽ được bỏ qua phần đã tải).\n")
        collector.thu_thap_gia(client, conn, cac_ma, tu, den)
        for san in config.SAN_PHAN_TICH:
            collector.thu_thap_thi_truong(client, conn, tu, den, board=san)
        collector.thu_thap_master(client, conn, cac_ma)
    except SSIBlockedError as e:
        log.error("DỪNG: %s", e)
        sys.exit(1)
    except SSIAPIError as e:
        log.error("DỪNG do lỗi API: %s", e)
        print("\n>>> Chạy lại lệnh này sẽ tiếp tục từ chỗ đã dừng.")
        sys.exit(1)

    do_phu = storage.bao_cao_do_phu(conn)
    uni = storage.doc_bang(conn, "universe")
    san = uni[uni["index_code"] == config.MA_TOAN_BO].set_index("symbol")["board"]
    do_phu["san"] = do_phu["symbol"].map(san)
    print("\n===== TÓM TẮT ĐỘ PHỦ DỮ LIỆU =====")
    print(do_phu.groupby("san").agg(so_ma=("symbol", "count"), so_phien_tb=("so_phien", "mean"),
                                    it_hon_100_phien=("so_phien", lambda x: int((x < 100).sum()))).round(0).to_string())
    for b in config.SAN_PHAN_TICH:
        r = conn.execute("SELECT COUNT(*), MIN(trading_date), MAX(trading_date) FROM market_daily WHERE board = ?",
                         (b,)).fetchone()
        print(f"Tổng hợp sàn {b}: {r[0]} phiên ({r[1]} -> {r[2]})")
    print(f"Số yêu cầu đã gửi tới SSI: {client.so_lan_goi} | Thời gian chạy: {(time.time() - bat_dau) / 60:.1f} phút")
    conn.close()


if __name__ == "__main__":
    main()
