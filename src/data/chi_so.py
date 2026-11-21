"""Bảng chỉ số kiểu bảng điện: VNINDEX (đại diện toàn sàn HOSE) và VN30 (rổ 30 mã lớn nhất HOSE).

Nguồn: REST GET /data/ohlc (nến ngày + nến 1 phút của chính mã chỉ số). Trong giờ giao dịch, web gọi lại mỗi
60 giây nên biểu đồ chỉ số trễ tối đa khoảng 1 phút; ngoài giờ hiển thị phiên gần nhất đến lúc đóng cửa.
Mã chỉ số trên SSI không được tài liệu liệt kê đầy đủ -> thử lần lượt các tên ứng viên, tên nào có dữ liệu thì
ghi nhớ (bảng chi_so_ma). Chỉ số nào không lấy được thì web ghi rõ "chưa có dữ liệu", không tự tính thay.
"""
import logging
import re

import numpy as np
import pandas as pd

from src.data.cleaning import sang_so
from src.data.nen_phut_rest import _lay, _KHOA, phan_tich_nen

log = logging.getLogger("chi_so")

# (tên hiển thị, sàn dùng để đếm tăng/giảm, các mã SSI ứng viên)
CHI_SO = [
    ("VNINDEX", "HOSE", ["VNINDEX", "VNIndex"]),
    ("VN30", None, ["VN30"]),
]
TEN_CHI_SO = [c[0] for c in CHI_SO]

SCHEMA = """
CREATE TABLE IF NOT EXISTS chi_so_ma (ten TEXT PRIMARY KEY, ma_ssi TEXT);
CREATE TABLE IF NOT EXISTS index_day (
    ten TEXT NOT NULL, trading_date TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL, volume REAL, value REAL,
    PRIMARY KEY (ten, trading_date));
CREATE TABLE IF NOT EXISTS index_minute (
    ten TEXT NOT NULL, minute TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL, volume REAL, value REAL,
    PRIMARY KEY (ten, minute));
"""


def tao_bang(conn):
    conn.executescript(SCHEMA)
    cot = {r[1] for r in conn.execute("PRAGMA table_info(index_minute)")}
    if "value" not in cot:                              # CSDL tạo bằng phiên bản trước chưa có cột giá trị
        conn.execute("ALTER TABLE index_minute ADD COLUMN value REAL")
    conn.commit()


def _ngay(d: dict):
    for k in ("tradingDate", "TradingDate", "time", "date"):
        v = d.get(k)
        if v:
            m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", str(v)) or re.search(r"(\d{2})[-/](\d{2})[-/](\d{4})", str(v))
            if m:
                a, b, c = m.groups()
                return f"{a}-{b}-{c}" if len(a) == 4 else f"{c}-{b}-{a}"
    return None


def phan_tich_nen_ngay(cac_dong: list) -> pd.DataFrame:
    dong = []
    for d in cac_dong:
        ngay = _ngay(d)
        r = {"trading_date": ngay, **{k: sang_so(_lay(d, v)) for k, v in _KHOA.items()}}
        if ngay and r["close"] and r["close"] > 0:
            dong.append(r)
    if not dong:
        return pd.DataFrame()
    return pd.DataFrame(dong).drop_duplicates("trading_date", keep="first").sort_values("trading_date").reset_index(drop=True)


def _ma_ssi(conn, client, ten, ung_vien, tu, den):
    """Mã SSI của chỉ số: dùng mã đã ghi nhớ, nếu chưa có thì thử từng ứng viên với nến ngày."""
    r = conn.execute("SELECT ma_ssi FROM chi_so_ma WHERE ten = ?", [ten]).fetchone()
    if r:
        return r[0], None
    from src.ssi_api.client import SSIAPIError, SSIBlockedError
    for ma in ung_vien:
        try:
            tho = client.ohlc(ma, tu, den, "1d")
        except SSIBlockedError:
            raise
        except SSIAPIError as e:
            log.info("Chỉ số %s: mã '%s' không dùng được (%s)", ten, ma, str(e)[:80])
            continue
        if tho:
            conn.execute("INSERT OR REPLACE INTO chi_so_ma VALUES (?, ?)", [ten, ma])
            conn.commit()
            log.info("Chỉ số %s: dùng mã SSI '%s'", ten, ma)
            return ma, tho
    log.warning("Chỉ số %s: không mã ứng viên nào có dữ liệu (%s)", ten, ", ".join(ung_vien))
    return None, None


def cap_nhat_chi_so(client, conn, ngay_phut: str, tu_ngay: str, den_ngay: str, lay_ngay: bool = True) -> dict:
    """Nến ngày (tu_ngay..den_ngay) và nến 1 phút của ngày `ngay_phut` cho mọi chỉ số. Ghi đè (REST là nguồn chuẩn)."""
    from src.ssi_api.client import SSIAPIError, SSIBlockedError
    tao_bang(conn)
    kq = {}
    for ten, _, ung_vien in CHI_SO:
        try:
            ma, tho_ngay = _ma_ssi(conn, client, ten, ung_vien, tu_ngay, den_ngay)
            if not ma:
                kq[ten] = "không có mã"
                continue
            if lay_ngay:
                tho_ngay = tho_ngay if tho_ngay is not None else client.ohlc(ma, tu_ngay, den_ngay, "1d")
                n = phan_tich_nen_ngay(tho_ngay)
                if not n.empty:
                    conn.executemany("INSERT OR REPLACE INTO index_day VALUES (?,?,?,?,?,?,?,?)",
                                     [(ten, r.trading_date, r.open, r.high, r.low, r.close, r.volume, r.value)
                                      for r in n.itertuples(index=False)])
            p = phan_tich_nen(client.ohlc(ma, ngay_phut, ngay_phut, "1m"), quy_doi=False, giu_gia_tri=True)
            if not p.empty:
                p = p[p["minute"].str[:10] == ngay_phut]
                conn.executemany("INSERT OR REPLACE INTO index_minute (ten, minute, open, high, low, close, volume, value) "
                                 "VALUES (?,?,?,?,?,?,?,?)",
                                 [(ten, r.minute, r.open, r.high, r.low, r.close, r.volume, r.value)
                                  for r in p.itertuples(index=False)])
            conn.commit()
            kq[ten] = f"{len(p)} nến phút"
        except SSIBlockedError:
            raise
        except SSIAPIError as e:
            kq[ten] = f"lỗi: {str(e)[:80]}"
            log.warning("Chỉ số %s: %s", ten, e)
    return kq


def doc_bang_chi_so(conn, ngay: str = None, den_phut: str = None) -> dict:
    """{ten: {'ngay': DataFrame nến ngày, 'phut': DataFrame nến phút}}.
    Mặc định: nến phút của ngày mới nhất có dữ liệu (bảng chỉ số real-time). Truyền `ngay` (YYYY-MM-DD) và `den_phut`
    (HH:MM) để lấy trạng thái tại một mốc chốt, ví dụ hết phiên sáng (11:30) cho trang Tổng quan."""
    tao_bang(conn)
    ngay_df = pd.read_sql_query("SELECT * FROM index_day ORDER BY trading_date", conn)
    if ngay:
        phut = pd.read_sql_query("SELECT * FROM index_minute WHERE minute >= ? AND minute <= ? ORDER BY minute", conn,
                                 params=[ngay, f"{ngay}T{den_phut or '23:59'}"])
    else:
        phut = pd.read_sql_query("SELECT * FROM index_minute ORDER BY minute", conn)
    kq = {}
    for ten, _, _ in CHI_SO:
        d = ngay_df[ngay_df["ten"] == ten]
        p = phut[phut["ten"] == ten]
        if not p.empty:
            p = p[p["minute"].str[:10] == (ngay or p["minute"].str[:10].max())].copy()
            p["ts"] = pd.to_datetime(p["minute"])
        if ngay:
            d = d[d["trading_date"] <= ngay]
        kq[ten] = {"ngay": d.reset_index(drop=True), "phut": p.reset_index(drop=True)}
    return kq


def tom_tat_chi_so(d: pd.DataFrame, p: pd.DataFrame, chi_dung_phut: bool = False) -> dict:
    """Điểm hiện tại, thay đổi so với tham chiếu (đóng cửa phiên trước), KL, GT của phiên mới nhất.
    chi_dung_phut=True: KL/GT cộng từ nến phút (dùng cho mốc giữa phiên, khi dòng nến ngày còn đang chạy)."""
    if d.empty and p.empty:
        return {}
    ngay_moi = p["minute"].str[:10].max() if not p.empty else d["trading_date"].max()
    truoc = d[d["trading_date"] < ngay_moi]
    tham_chieu = truoc["close"].iloc[-1] if not truoc.empty else np.nan
    hom = d[d["trading_date"] == ngay_moi] if not chi_dung_phut else d.iloc[0:0]
    diem = p["close"].iloc[-1] if not p.empty else (hom["close"].iloc[-1] if not hom.empty else np.nan)
    kl = hom["volume"].iloc[-1] if not hom.empty and pd.notna(hom["volume"].iloc[-1]) else (
        p["volume"].sum() if not p.empty else np.nan)
    gt = hom["value"].iloc[-1] if not hom.empty else (
        p["value"].sum(min_count=1) if not p.empty and "value" in p else np.nan)   # trong phiên: cộng giá trị từng phút
    if pd.notna(gt) and pd.notna(kl) and kl > 0 and gt < kl * 100:      # giá trị theo triệu đồng -> quy về đồng
        gt = gt * 1e6
    return {"ngay": ngay_moi, "diem": diem, "tham_chieu": tham_chieu,
            "doi": diem - tham_chieu if pd.notna(tham_chieu) else np.nan,
            "doi_pct": (diem / tham_chieu - 1) * 100 if pd.notna(tham_chieu) and tham_chieu else np.nan,
            "kl": kl, "gt": gt, "cuoi_phut": p["minute"].iloc[-1][11:16] if not p.empty else None}
