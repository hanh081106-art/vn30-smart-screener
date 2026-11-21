"""CHẠY MỘT LẦN: tải nến 1 phút khoảng 1 năm (SSI lưu nến 1 phút của 1 năm gần nhất) rồi TÓM TẮT thành từng nửa phiên
(sáng / chiều: giá mở, cao, thấp, đóng) để trang Dự báo & rủi ro dự báo và kiểm định biên độ dao động nửa phiên.
Chỉ lưu bản tóm tắt (vài MB), không lưu từng nến phút.

Phạm vi: VNINDEX, 30 mã VN30 và các mã HOSE ngoài VN30 từng có thanh khoản bình quân 20 phiên >= 10 tỷ/phiên trong
năm qua (nhóm được xếp hạng trên web).

Cách chạy (Terminal, đã kích hoạt .venv; cần key SSI trong .env):
    python tai_nen_phut_lich_su.py               # VNINDEX + VN30 trước, rồi nhóm HOSE (khoảng 1-1,5 giờ)
    python tai_nen_phut_lich_su.py --nhom vn30   # chỉ VNINDEX + VN30 (khoảng 15 phút)
CHẠY TIẾP ĐƯỢC: dừng giữa chừng (Ctrl+C hoặc tắt máy) rồi chạy lại sẽ bỏ qua các mã đã tải xong.
"""
import argparse
import logging
import sys
import time
from datetime import datetime, timedelta

import pandas as pd

from src import config
from src.data import storage
from src.data.intraday import ket_noi_intraday
from src.data.nen_phut_rest import phan_tich_nen
from src.finance.du_bao import luu_nua_phien, tom_tat_nua_phien
from src.ssi_api.client import SSIAPIError, SSIBlockedError, tao_client_tu_env


def danh_sach_ma(conn, nhom: str) -> list:
    vn30 = storage.doc_danh_sach_ma(conn)
    if nhom == "vn30":
        return ["VNINDEX"] + vn30
    s = pd.read_sql_query("SELECT symbol, trading_date, match_value FROM stock_daily", conn)
    toan_bo = set(storage.doc_danh_sach_ma(conn, config.MA_TOAN_BO))
    s = s[s["symbol"].isin(toan_bo) & ~s["symbol"].isin(vn30)]
    bang = s.pivot(index="trading_date", columns="symbol", values="match_value").sort_index().tail(270).fillna(0)
    adtv = bang.rolling(config.CUA_SO_THANH_KHOAN, min_periods=15).mean()
    hose = sorted(adtv.columns[(adtv >= config.NGUONG_ADTV_TOI_THIEU).any()])
    return ["VNINDEX"] + vn30 + hose


def cac_thang(tu: datetime, den: datetime):
    a = tu
    while a <= den:
        b = min(a + timedelta(days=30), den)
        yield a.strftime("%Y-%m-%d"), b.strftime("%Y-%m-%d")
        a = b + timedelta(days=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nhom", choices=["vn30", "tat_ca"], default="tat_ca")
    ap.add_argument("--so-ngay", type=int, default=365, help="số ngày lịch tính lùi từ hôm qua (mặc định 365)")
    a = ap.parse_args()
    config.cai_dat_log("nen_phut_lich_su.log")
    log = logging.getLogger("nen_phut_lich_su")
    conn = storage.ket_noi()
    cac_ma = danh_sach_ma(conn, a.nhom)
    gia_tb = dict(conn.execute("SELECT symbol, AVG(close) FROM stock_daily GROUP BY symbol").fetchall())
    conn.close()
    den = datetime.now() - timedelta(days=1)
    tu = den - timedelta(days=a.so_ngay)
    conn_i = ket_noi_intraday()
    da_xong = {r[0] for r in conn_i.execute("SELECT symbol FROM nua_phien_da_tai WHERE tu <= ?", [tu.strftime("%Y-%m-%d")])}
    con_lai = [m for m in cac_ma if m not in da_xong]
    print(f"{len(cac_ma)} mã ({len(da_xong)} đã tải xong trước đó); còn {len(con_lai)} mã. "
          f"Khoảng {tu:%d/%m/%Y} -> {den:%d/%m/%Y}. Ước tính {len(con_lai) * 75 * 0.45 / 60:.0f} phút.")
    client = tao_client_tu_env()
    bat_dau = time.time()
    for i, ma in enumerate(con_lai, 1):
        tong = 0
        try:
            for x, y in cac_thang(tu, den):
                tho = client.ohlc(ma, x, y, "1m")
                if not tho:
                    continue
                n = phan_tich_nen(tho, gia_tb.get(ma), quy_doi=(ma != "VNINDEX"))
                if n.empty:
                    continue
                n.insert(0, "symbol", ma)
                tong += luu_nua_phien(conn_i, tom_tat_nua_phien(n))
            conn_i.execute("INSERT OR REPLACE INTO nua_phien_da_tai VALUES (?, ?, ?, ?)",
                           [ma, tu.strftime("%Y-%m-%d"), den.strftime("%Y-%m-%d"), datetime.now().isoformat(timespec="seconds")])
            conn_i.commit()
        except SSIBlockedError as e:
            log.error("DỪNG: %s", e)
            sys.exit(1)
        except SSIAPIError as e:
            log.error("%s: lỗi %s - bỏ qua, chạy lại lệnh để thử lại mã này", ma, str(e)[:160])
            continue
        da_chay = time.time() - bat_dau
        con = da_chay / i * (len(con_lai) - i)
        print(f"[{i}/{len(con_lai)}] {ma}: {tong} nửa phiên · còn khoảng {con / 60:.0f} phút", flush=True)
    so = conn_i.execute("SELECT COUNT(DISTINCT symbol), COUNT(*), MIN(ngay), MAX(ngay) FROM nua_phien").fetchone()
    conn_i.close()
    print(f"\nXong. Bảng nửa phiên: {so[0]} mã, {so[1]} dòng ({so[2]} -> {so[3]}). "
          f"{client.so_lan_goi} yêu cầu tới SSI, {(time.time() - bat_dau) / 60:.0f} phút.")


if __name__ == "__main__":
    main()
