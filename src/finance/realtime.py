"""Phân tích dữ liệu TRONG PHIÊN (từ data/intraday.db do WebSocket ghi).

1. Chỉ số mất cân bằng sổ lệnh (OBI) 3 mức giá:
       OBI = (Σ KL đặt mua 3 mức − Σ KL đặt bán 3 mức) / (Σ KL đặt mua + Σ KL đặt bán)  ∈ [-1, 1]
2. Áp lực khớp lệnh chủ động: tỷ trọng KL do bên MUA chủ động khớp (side = 'B') trong phiên.
3. Nhịp thanh khoản: giá trị đã khớp ÷ (ADTV20 × tỷ lệ thời gian giao dịch đã trôi qua).
   Giả định phân bổ đều theo thời gian (thực tế thanh khoản thường cao đầu/cuối phiên) -> nêu trong giới hạn.
4. Kiểm định H1 đúng theo docs/ke_hoach_kiem_dinh.md (không thay đổi tham số).
"""
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd

from src.analytics.backtest import spearman

# Khung giờ giao dịch HOSE (giờ VN)
KHOI_GIAO_DICH = [(time(9, 0), time(11, 30)), (time(13, 0), time(14, 45))]     # gồm ATO, ATC
KHOI_LIEN_TUC = [(time(9, 15), time(11, 30)), (time(13, 0), time(14, 30))]     # khớp lệnh liên tục
TONG_PHUT_GIAO_DICH = sum((datetime.combine(date.today(), b) - datetime.combine(date.today(), a)).seconds / 60
                          for a, b in KHOI_GIAO_DICH)                           # 255 phút
DO_CU_TOI_DA = pd.Timedelta(seconds=60)
SO_MA_TOI_THIEU_H1 = 15


# ---------------- Đọc dữ liệu ----------------
def doc_quotes(conn, tu_ngay: str = None, symbol: str = None) -> pd.DataFrame:
    dieu_kien, tham_so = [], []
    if tu_ngay:
        dieu_kien.append("trading_time >= ?")
        tham_so.append(tu_ngay)
    if symbol:
        dieu_kien.append("symbol = ?")
        tham_so.append(symbol)
    sql = "SELECT * FROM quotes" + (" WHERE " + " AND ".join(dieu_kien) if dieu_kien else "")
    q = pd.read_sql_query(sql, conn, params=tham_so)
    if q.empty:
        return q
    # thời gian lưu dạng ISO có +07:00 -> bỏ múi giờ để so sánh với giờ VN địa phương
    q["ts"] = pd.to_datetime(q["trading_time"].str[:23])
    return them_chi_so_so_lenh(q.sort_values("ts"))


def them_chi_so_so_lenh(q: pd.DataFrame) -> pd.DataFrame:
    q = q.copy()
    mua = q[["bidv1", "bidv2", "bidv3"]].sum(axis=1)
    ban = q[["askv1", "askv2", "askv3"]].sum(axis=1)
    tong = (mua + ban).where(lambda s: s > 0)
    q["obi"] = (mua - ban) / tong
    hop_le = (q["bid1"] > 0) & (q["ask1"] > 0)
    q["mid"] = ((q["bid1"] + q["ask1"]) / 2).where(hop_le)
    q["spread_bps"] = ((q["ask1"] - q["bid1"]) / q["mid"] * 1e4).where(hop_le)
    return q


def doc_trades(conn, tu_ngay: str) -> pd.DataFrame:
    t = pd.read_sql_query("SELECT * FROM trades WHERE trading_time >= ?", conn, params=[tu_ngay])
    if not t.empty:
        t["ts"] = pd.to_datetime(t["trading_time"].str[:23])
    return t


# ---------------- Trạng thái hiện tại ----------------
def ty_le_thoi_gian_da_qua(bay_gio: datetime) -> float:
    """Tỷ lệ thời gian giao dịch (255 phút/ngày) đã trôi qua tính đến 'bay_gio'."""
    da_qua = 0.0
    for a, b in KHOI_GIAO_DICH:
        bat_dau = datetime.combine(bay_gio.date(), a)
        ket_thuc = datetime.combine(bay_gio.date(), b)
        if bay_gio > bat_dau:
            da_qua += (min(bay_gio, ket_thuc) - bat_dau).total_seconds() / 60
    return min(da_qua / TONG_PHUT_GIAO_DICH, 1.0)


def trang_thai_trong_phien(quotes: pd.DataFrame, trades: pd.DataFrame, adtv20: pd.Series,
                           gia_tham_chieu: pd.Series, bay_gio: datetime) -> pd.DataFrame:
    """Bảng trạng thái mới nhất của từng mã trong phiên hôm nay."""
    if quotes.empty and trades.empty:
        return pd.DataFrame()
    dong = {}
    if not quotes.empty:
        cuoi = quotes.groupby("symbol").tail(1).set_index("symbol")
        for ma, r in cuoi.iterrows():
            dong.setdefault(ma, {}).update({"obi": r["obi"], "spread_bps": r["spread_bps"],
                                            "gia_mua_1": r["bid1"], "gia_ban_1": r["ask1"],
                                            "cap_nhat_so_lenh": r["ts"]})
    if not trades.empty:
        for ma, g in trades.groupby("symbol"):
            g = g.sort_values("ts")
            cuoi = g.iloc[-1]
            kl_mua = g.loc[g["side"] == "B", "quantity"].sum()
            kl_ban = g.loc[g["side"] == "S", "quantity"].sum()
            gt_khop = (cuoi["total_volume"] or 0) * (cuoi["avg"] or 0)    # KL lũy kế x giá bình quân
            dong.setdefault(ma, {}).update({
                "gia": cuoi["price"], "kl_khop": cuoi["total_volume"], "gt_khop_ty": gt_khop / 1e9,
                "ty_le_mua_chu_dong": kl_mua / (kl_mua + kl_ban) if (kl_mua + kl_ban) > 0 else np.nan,
                "cap_nhat_khop": cuoi["ts"]})
    df = pd.DataFrame.from_dict(dong, orient="index")
    ty_le = ty_le_thoi_gian_da_qua(bay_gio)
    if "gia" in df:
        df["thay_doi_pct"] = (df["gia"] / gia_tham_chieu.reindex(df.index) - 1) * 100
    if "gt_khop_ty" in df and ty_le > 0:
        ky_vong = adtv20.reindex(df.index) / 1e9 * ty_le
        df["nhip_thanh_khoan"] = df["gt_khop_ty"] / ky_vong
    df.attrs["ty_le_thoi_gian"] = ty_le
    return df


def chuoi_obi_theo_phut(quotes_mot_ma: pd.DataFrame) -> pd.DataFrame:
    """OBI và giá giữa (mid) cuối mỗi phút của một mã - để vẽ biểu đồ áp lực mua/bán."""
    if quotes_mot_ma.empty:
        return quotes_mot_ma
    s = quotes_mot_ma.set_index("ts")[["obi", "mid"]].resample("1min").last().dropna(how="all")
    return s.reset_index()


# ---------------- Kiểm định H1 ----------------
def moc_lay_mau(ngay: date) -> list:
    """Mốc không chồng lấn theo kế hoạch: 09:20..11:25 và 13:05..14:25, bước 5 phút."""
    moc = []
    for (a, _), (dau, cuoi) in zip(KHOI_LIEN_TUC, [(time(9, 20), time(11, 25)), (time(13, 5), time(14, 25))]):
        t = datetime.combine(ngay, dau)
        while t.time() <= cuoi:
            moc.append(t)
            t += timedelta(minutes=5)
    return moc


def anh_chup(quotes: pd.DataFrame, cac_moc: list) -> pd.DataFrame:
    """Sổ lệnh tại mỗi mốc: bản ghi cuối cùng có thời gian <= mốc và không cũ hơn 60 giây."""
    if quotes.empty or not cac_moc:
        return pd.DataFrame(columns=["moc", "symbol", "obi", "mid", "spread_bps"])
    luoi = pd.DataFrame({"moc": pd.to_datetime(sorted(set(cac_moc)))})
    kq = []
    for ma, g in quotes.groupby("symbol"):
        g = g.dropna(subset=["mid"]).sort_values("ts")
        if g.empty:
            continue
        m = pd.merge_asof(luoi, g[["ts", "obi", "mid", "spread_bps"]], left_on="moc", right_on="ts",
                          direction="backward", tolerance=DO_CU_TOI_DA)
        m["symbol"] = ma
        kq.append(m.drop(columns="ts"))
    return pd.concat(kq, ignore_index=True) if kq else pd.DataFrame()


def kiem_dinh_h1(quotes: pd.DataFrame) -> dict:
    """IC Spearman giữa OBI tại mốc m và lợi suất giá giữa m -> m+5 phút, theo mặt cắt 30 mã."""
    if quotes.empty:
        return {"so_ngay": 0, "so_moc": 0, "chi_tiet": pd.DataFrame()}
    cac_ngay = sorted(quotes["ts"].dt.date.unique())
    moc_chinh = [m for d in cac_ngay for m in moc_lay_mau(d)]
    moc_dich = [m + timedelta(minutes=5) for m in moc_chinh]
    chup = anh_chup(quotes, moc_chinh + moc_dich)
    if chup.empty:
        return {"so_ngay": len(cac_ngay), "so_moc": 0, "chi_tiet": pd.DataFrame()}
    obi = chup.pivot(index="moc", columns="symbol", values="obi")
    mid = chup.pivot(index="moc", columns="symbol", values="mid")
    spread = chup.pivot(index="moc", columns="symbol", values="spread_bps")
    dong = []
    for m, m5 in zip(moc_chinh, moc_dich):
        m, m5 = pd.Timestamp(m), pd.Timestamp(m5)
        if m not in obi.index or m5 not in mid.index:
            continue
        r = mid.loc[m5] / mid.loc[m] - 1
        x = obi.loc[m]
        d = pd.concat([x, r, spread.loc[m]], axis=1, keys=["obi", "r", "spread"]).dropna()
        if len(d) < SO_MA_TOI_THIEU_H1:
            continue
        q20, q80 = d["obi"].quantile([0.2, 0.8])
        dong.append({"moc": m, "ngay": m.date(), "so_ma": len(d), "ic": spearman(d["obi"], d["r"]),
                     "r_obi_cao_bps": d.loc[d["obi"] >= q80, "r"].mean() * 1e4,
                     "r_obi_thap_bps": d.loc[d["obi"] <= q20, "r"].mean() * 1e4,
                     "nua_spread_bps": d["spread"].median() / 2})
    ct = pd.DataFrame(dong)
    if ct.empty:
        return {"so_ngay": len(cac_ngay), "so_moc": 0, "chi_tiet": ct}
    ic = ct["ic"].dropna()
    t = ic.mean() / (ic.std() / np.sqrt(len(ic))) if len(ic) > 1 and ic.std() > 0 else np.nan
    theo_ngay = ct.groupby("ngay")["ic"].mean()
    ty_le_ngay_duong = (theo_ngay > 0).mean()
    return {
        "so_ngay": int(ct["ngay"].nunique()), "so_moc": int(len(ic)),
        "so_quan_sat": int(ct["so_ma"].sum()),
        "ic_tb": float(ic.mean()), "t_stat": float(t) if pd.notna(t) else np.nan,
        "ty_le_ngay_ic_duong": float(ty_le_ngay_duong),
        "dat": bool(ic.mean() > 0 and pd.notna(t) and t >= 2 and ty_le_ngay_duong >= 0.6),
        "chenh_cao_thap_bps": float((ct["r_obi_cao_bps"] - ct["r_obi_thap_bps"]).mean()),
        "nua_spread_bps": float(ct["nua_spread_bps"].median()),
        "ic_theo_ngay": theo_ngay, "chi_tiet": ct,
    }
