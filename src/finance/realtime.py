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

from src import config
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


# ---------------- Bảng giá & chuỗi trong phiên (toàn thị trường) ----------------
def buoc_gia(gia: float, san: str = "HOSE") -> int:
    """Bước giá cổ phiếu HOSE (Quy chế giao dịch): < 10.000 đ: 10 đ; 10.000-49.950 đ: 50 đ; >= 50.000 đ: 100 đ."""
    return 10 if gia < 10_000 else (50 if gia < 50_000 else 100)


def gia_tran_san(tham_chieu: float, san: str = "HOSE") -> tuple:
    """Giá trần/sàn theo biên độ HOSE ±7%: trần làm tròn XUỐNG, sàn làm tròn LÊN theo bước giá.
    Chỉ dùng khi không có masterdata; ngày giao dịch không hưởng quyền giá tham chiếu khác giá đóng cửa."""
    if tham_chieu is None or pd.isna(tham_chieu) or tham_chieu <= 0:
        return np.nan, np.nan
    bien_do = config.BIEN_DO.get(san, 0.07)
    tran, san_ = tham_chieu * (1 + bien_do), tham_chieu * (1 - bien_do)
    b_tran, b_san = buoc_gia(tran, san), buoc_gia(san_, san)
    return float(np.floor(tran / b_tran + 1e-9) * b_tran), float(np.ceil(san_ / b_san - 1e-9) * b_san)


def ngay_trong_phien_gan_nhat(conn):
    r = conn.execute("SELECT MAX(substr(minute, 1, 10)) FROM trade_minute").fetchone()
    return r[0] if r and r[0] else None


def doc_nen_phut(conn, ngay: str, symbol: str = None) -> pd.DataFrame:
    sql = "SELECT * FROM trade_minute WHERE minute >= ? AND minute < ?"
    ts = [ngay, ngay + "T99"]
    if symbol:
        sql += " AND symbol = ?"
        ts.append(symbol)
    n = pd.read_sql_query(sql, conn, params=ts)
    if not n.empty:
        n["ts"] = pd.to_datetime(n["minute"])
    return n


def doc_so_lenh_moi_nhat(conn, ngay: str) -> pd.DataFrame:
    """Sổ lệnh mới nhất mỗi mã trong ngày. Nguồn chính: quote_latest. Mã không có trong quote_latest (dữ liệu ghi
    bằng phiên bản cũ) hoặc có bản ghi cuối đã bị xóa hết giá (sau khi sở hủy lệnh còn lại) -> dùng trạng thái
    CÒN GIÁ cuối cùng trong quote_minute của chính ngày đó. Không tạo giá mới, chỉ chọn bản ghi thật đã nhận."""
    q = pd.read_sql_query("SELECT * FROM quote_latest WHERE trading_time >= ? AND trading_time < ?",
                          conn, params=[ngay, ngay + "T99"])
    p = pd.read_sql_query("""
        SELECT t.* FROM quote_minute t
        JOIN (SELECT symbol, MAX(minute) AS mm FROM quote_minute
              WHERE minute >= ? AND minute < ? AND (bid1 > 0 OR ask1 > 0) GROUP BY symbol) m
          ON t.symbol = m.symbol AND t.minute = m.mm""", conn, params=[ngay, ngay + "T99"])
    if not q.empty:
        con_gia = (q["bid1"].fillna(0) > 0) | (q["ask1"].fillna(0) > 0)
        thay = set(q.loc[~con_gia, "symbol"]) & set(p["symbol"])
        q = q[~q["symbol"].isin(thay)]
        p = p[~p["symbol"].isin(set(q["symbol"]))]
    p = p.drop(columns=["minute"], errors="ignore")
    q = pd.concat([x for x in (q, p) if not x.empty], ignore_index=True) if not (q.empty and p.empty) else q
    if q.empty:
        return q
    q["ts"] = pd.to_datetime(q["trading_time"].str[:23])
    return them_chi_so_so_lenh(q)


def doc_so_lenh_theo_phut(conn, ngay: str, symbol: str) -> pd.DataFrame:
    q = pd.read_sql_query("SELECT * FROM quote_minute WHERE symbol = ? AND minute >= ? AND minute < ?",
                          conn, params=[symbol, ngay, ngay + "T99"])
    if q.empty:
        return q
    q["ts"] = pd.to_datetime(q["minute"])
    return them_chi_so_so_lenh(q.sort_values("ts"))


def doc_room_moi_nhat(conn, ngay: str) -> pd.DataFrame:
    return pd.read_sql_query("SELECT * FROM room_latest WHERE trading_time >= ? AND trading_time < ?",
                             conn, params=[ngay, ngay + "T99"])


def nen_cuoi_moi_ma(nen: pd.DataFrame) -> pd.DataFrame:
    return nen.sort_values("minute").groupby("symbol").tail(1).set_index("symbol") if not nen.empty else nen


def bang_gia(quotes: pd.DataFrame, nen: pd.DataFrame, rooms: pd.DataFrame, tham_chieu: pd.Series,
             tran_san: pd.DataFrame, adtv20: pd.Series, bay_gio: datetime, cac_ma: list,
             san_cua_ma: dict = None, cuoi_ngay: pd.DataFrame = None) -> pd.DataFrame:
    """Một dòng mỗi mã: 3 bước giá mua/bán, khớp gần nhất, cao/thấp, tổng KL, khối ngoại, OBI, nhịp thanh khoản."""
    san_cua_ma = san_cua_ma or {}
    dong = {ma: {"symbol": ma, "board": san_cua_ma.get(ma, "HOSE")} for ma in cac_ma}
    for ma in cac_ma:
        ref = tham_chieu.get(ma, np.nan)
        dong[ma]["ref"] = ref
        if ma in tran_san.index and pd.notna(tran_san.loc[ma, "ceil"]):
            dong[ma]["ceil"], dong[ma]["floor"] = tran_san.loc[ma, "ceil"], tran_san.loc[ma, "floor"]
        else:
            dong[ma]["ceil"], dong[ma]["floor"] = gia_tran_san(ref, dong[ma]["board"])
    if not quotes.empty:
        for ma, r in quotes.set_index("symbol").iterrows():
            if ma in dong:
                for i in (1, 2, 3):
                    dong[ma][f"b{i}"], dong[ma][f"bv{i}"] = r[f"bid{i}"], r[f"bidv{i}"]
                    dong[ma][f"a{i}"], dong[ma][f"av{i}"] = r[f"ask{i}"], r[f"askv{i}"]
                dong[ma]["obi"] = r["obi"]
    ty_le = ty_le_thoi_gian_da_qua(bay_gio)
    for ma, c in nen_cuoi_moi_ma(nen).iterrows():
        if ma not in dong:
            continue
        ref = dong[ma]["ref"]
        dong[ma].update(price=c["close"], qty=c["last_qty"], total_vol=c["total_volume"],
                        high=c["day_high"], low=c["day_low"],
                        chg=c["close"] - ref if pd.notna(ref) else np.nan,
                        chg_pct=(c["close"] / ref - 1) * 100 if pd.notna(ref) and ref else np.nan)
        gt = (c["total_volume"] or 0) * (c["avg"] or 0)
        dong[ma]["gt_khop_ty"] = gt / 1e9
        ky_vong = adtv20.get(ma, np.nan) * ty_le
        dong[ma]["nhip"] = gt / ky_vong if ty_le > 0 and pd.notna(ky_vong) and ky_vong > 0 else np.nan
    if not rooms.empty:
        for ma, r in rooms.set_index("symbol").iterrows():
            if ma in dong:
                dong[ma].update(f_buy=r["buy_quantity"], f_sell=r["sell_quantity"],
                                room=r["current_room"] / r["total_room"] if r["total_room"] else np.nan)
    for d in dong.values():
        d["nguon"] = "trong_phien" if pd.notna(d.get("price", np.nan)) else ""
    # Mã không có dữ liệu trong phiên: điền số liệu CUỐI NGÀY chính thức từ SSI (REST) của cùng ngày, nếu đã có.
    # Không có sổ lệnh/OBI cho các dòng này (REST không cung cấp) -> để trống, không suy diễn.
    if cuoi_ngay is not None and not cuoi_ngay.empty:
        for ma, c in cuoi_ngay.iterrows():
            if ma not in dong:
                continue
            if dong[ma]["nguon"] == "trong_phien":
                # Có nến trong phiên nhưng thiếu khối ngoại/room (vd nến lấy lại từ REST): điền các ô CÒN TRỐNG từ số liệu
                # cuối ngày chính thức của cùng ngày; không ghi đè ô đã có từ WebSocket.
                tong = c.get("foreign_room_total")
                bo_sung = {"f_buy": c.get("foreign_buy_volume"), "f_sell": c.get("foreign_sell_volume"),
                           "room": (max(c.get("foreign_room_remain") or 0, 0) / tong)
                           if tong and pd.notna(tong) and tong > 0 else np.nan}
                for k, v in bo_sung.items():
                    if pd.isna(dong[ma].get(k, np.nan)):
                        dong[ma][k] = v
                # Số liệu cuối ngày chỉ có sau khi phiên đóng cửa: tổng KL và giá trị khớp chính thức (gồm cả ATC)
                if pd.notna(c.get("match_volume")) and c.get("match_volume"):
                    dong[ma]["total_vol"] = c["match_volume"]
                    dong[ma]["gt_khop_ty"] = (c.get("match_value") or 0) / 1e9
                    a = adtv20.get(ma, np.nan)
                    dong[ma]["nhip"] = dong[ma]["gt_khop_ty"] * 1e9 / a if pd.notna(a) and a > 0 else np.nan
                continue
            ref = dong[ma]["ref"]
            tong = c.get("foreign_room_total")
            dong[ma].update(
                price=c["close"], total_vol=c.get("match_volume"), high=c.get("high"), low=c.get("low"),
                chg=c["close"] - ref if pd.notna(ref) else np.nan,
                chg_pct=(c["close"] / ref - 1) * 100 if pd.notna(ref) and ref else np.nan,
                gt_khop_ty=(c.get("match_value") or 0) / 1e9,
                f_buy=c.get("foreign_buy_volume"), f_sell=c.get("foreign_sell_volume"),
                room=(max(c.get("foreign_room_remain") or 0, 0) / tong) if tong and pd.notna(tong) and tong > 0 else np.nan,
                nguon="cuoi_ngay")
            a = adtv20.get(ma, np.nan)
            dong[ma]["nhip"] = dong[ma]["gt_khop_ty"] * 1e9 / a if pd.notna(a) and a > 0 else np.nan
    for d in dong.values():                    # mã có giá nhưng không có sổ lệnh 3 bước giá -> đánh dấu *
        d["khong_so_lenh"] = pd.notna(d.get("price", np.nan)) and pd.isna(d.get("b1", np.nan)) and pd.isna(d.get("a1", np.nan))
    return pd.DataFrame(list(dong.values()))


def gia_theo_phut(nen: pd.DataFrame) -> tuple:
    """(giá đóng cửa mỗi phút, KL khớp mỗi phút) - bảng phút x mã, từ nến 1 phút.
    Giá giữ nguyên tới lần khớp tiếp theo (quy ước 'giá khớp gần nhất'), không nội suy; không tạo phút
    mà không mã nào có giao dịch."""
    if nen.empty:
        return pd.DataFrame(), pd.DataFrame()
    gia = nen.pivot_table(index="ts", columns="symbol", values="close", aggfunc="last").sort_index().ffill()
    kl = nen.pivot_table(index="ts", columns="symbol", values="volume", aggfunc="sum").sort_index().fillna(0)
    return gia, kl


def thi_truong_trong_phien(gia_phut: pd.DataFrame, tham_chieu: pd.Series) -> pd.DataFrame:
    """Theo từng phút: % thay đổi bình quân giản đơn so với tham chiếu, số mã tăng/giảm/đứng giá (của các mã
    đã có giao dịch trong phiên). Bình quân giản đơn, KHÔNG phải chỉ số chính thức (dùng trọng số vốn hóa)."""
    if gia_phut.empty:
        return pd.DataFrame()
    ref = tham_chieu.reindex(gia_phut.columns)
    thay_doi = gia_phut.div(ref, axis=1) - 1
    return pd.DataFrame({
        "binh_quan_pct": thay_doi.mean(axis=1) * 100,
        "so_tang": (thay_doi > 1e-9).sum(axis=1),
        "so_giam": (thay_doi < -1e-9).sum(axis=1),
        "so_dung": (thay_doi.abs() <= 1e-9).sum(axis=1),
        "so_ma_co_gia": thay_doi.notna().sum(axis=1),
    })


vn30_trong_phien = thi_truong_trong_phien      # tên cũ, giữ để tương thích


def nhip_thanh_khoan_luy_ke(nen: pd.DataFrame, adtv20: pd.Series) -> pd.DataFrame:
    """GT khớp lũy kế theo phút so với mức kỳ vọng (tổng ADTV20 x % thời gian đã qua).
    Dùng KL LŨY KẾ do sở gửi kèm mỗi lệnh khớp (total_volume) x giá bình quân trong ngày (avg), nên đúng kể cả
    khi bắt đầu ghi giữa phiên."""
    if nen.empty:
        return pd.DataFrame()
    n = nen.dropna(subset=["total_volume", "avg"])
    if n.empty:
        return pd.DataFrame()
    n = n.assign(gt_luy_ke=n["total_volume"] * n["avg"])
    bang = n.pivot_table(index="ts", columns="symbol", values="gt_luy_ke", aggfunc="last").sort_index().ffill()
    luy_ke = bang.sum(axis=1)
    tong_adtv = adtv20.reindex(bang.columns).sum()
    ky_vong = pd.Series([tong_adtv * ty_le_thoi_gian_da_qua(p.to_pydatetime()) for p in luy_ke.index],
                        index=luy_ke.index)
    return pd.DataFrame({"thuc_te_ty": luy_ke / 1e9, "ky_vong_ty": ky_vong / 1e9})


def so_lenh_mot_ma(quotes: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """3 bước giá mua/bán mới nhất của một mã -> bảng để vẽ độ sâu sổ lệnh."""
    q = quotes[quotes["symbol"] == symbol] if not quotes.empty else quotes
    if q.empty:
        return pd.DataFrame()
    r = q.iloc[-1]
    dong = [{"ben": "Mua", "muc": i, "gia": r[f"bid{i}"], "kl": r[f"bidv{i}"]} for i in (1, 2, 3)]
    dong += [{"ben": "Bán", "muc": i, "gia": r[f"ask{i}"], "kl": r[f"askv{i}"]} for i in (1, 2, 3)]
    df = pd.DataFrame(dong)
    return df[df["gia"] > 0]


def nguong_obi_thong_ke(conn, phan_vi: float = 0.8) -> float:
    """Ngưỡng cảnh báo |OBI| = phân vị 80% trên các ảnh chụp sổ lệnh cuối mỗi phút của mọi phiên đã ghi."""
    q = pd.read_sql_query("SELECT bidv1, bidv2, bidv3, askv1, askv2, askv3, bid1, ask1 FROM quote_minute", conn)
    if len(q) < 200:
        return np.nan
    return float(them_chi_so_so_lenh(q)["obi"].abs().quantile(phan_vi))


def doc_nen_cuoi_moi_ma(conn, ngay: str, den_phut: str = None) -> pd.DataFrame:
    """Chỉ nến phút MỚI NHẤT của mỗi mã trong ngày (cho bảng giá làm mới liên tục, đọc nhẹ). den_phut (HH:MM): nến
    cuối cùng không muộn hơn mốc đó (vd 11:30 = trạng thái cuối phiên sáng)."""
    den = f"{ngay}T{den_phut}" if den_phut else ngay + "T99"
    n = pd.read_sql_query("""
        SELECT t.* FROM trade_minute t
        JOIN (SELECT symbol, MAX(minute) AS mm FROM trade_minute
              WHERE minute >= ? AND minute <= ? GROUP BY symbol) m
          ON t.symbol = m.symbol AND t.minute = m.mm""", conn, params=[ngay, den])
    if not n.empty:
        n["ts"] = pd.to_datetime(n["minute"])
    return n


def anh_co_phieu(nen_cuoi: pd.DataFrame, tham_chieu: pd.Series, tran_san: pd.DataFrame) -> pd.DataFrame:
    """Trạng thái từng mã tại một thời điểm, từ nến phút cuối cùng của mỗi mã: giá, % so với tham chiếu, KL và GT
    lũy kế (KL lũy kế x giá bình quân trong ngày), chạm trần/sàn."""
    if nen_cuoi.empty:
        return pd.DataFrame(columns=["gia", "ref", "doi", "kl", "gt", "tran", "san"])
    c = nen_cuoi.set_index("symbol")
    return _hoan_thien_anh(pd.DataFrame({"gia": c["close"], "kl": c["total_volume"],
                                         "gt": c["total_volume"] * c["avg"]}), tham_chieu, tran_san)


def anh_co_phieu_cuoi_ngay(stock_ngay: pd.DataFrame, tham_chieu: pd.Series, tran_san: pd.DataFrame) -> pd.DataFrame:
    """Như anh_co_phieu nhưng từ số liệu cuối ngày chính thức (securitiesSummary): đóng cửa, KL, GT khớp lệnh."""
    if stock_ngay.empty:
        return pd.DataFrame(columns=["gia", "ref", "doi", "kl", "gt", "tran", "san"])
    c = stock_ngay.set_index("symbol")
    c = c[c["match_volume"].fillna(0) > 0]
    return _hoan_thien_anh(pd.DataFrame({"gia": c["close"], "kl": c["match_volume"], "gt": c["match_value"],
                                         "fnet": c["foreign_buy_value"] - c["foreign_sell_value"]}),
                           tham_chieu, tran_san)


def _hoan_thien_anh(a: pd.DataFrame, tham_chieu: pd.Series, tran_san: pd.DataFrame) -> pd.DataFrame:
    a = a[a["gia"].notna() & (a["gia"] > 0)].copy()
    a["ref"] = tham_chieu.reindex(a.index)
    a["doi"] = a["gia"] / a["ref"] - 1
    tran = tran_san["ceil"].reindex(a.index) if "ceil" in tran_san else pd.Series(np.nan, index=a.index)
    san = tran_san["floor"].reindex(a.index) if "floor" in tran_san else pd.Series(np.nan, index=a.index)
    for ma in a.index[tran.isna() | san.isna()]:          # thiếu masterdata -> tính theo biên độ, bước giá HOSE
        tran[ma], san[ma] = gia_tran_san(a.at[ma, "ref"])
    a["tran"], a["san"] = a["gia"] >= tran - 1e-6, a["gia"] <= san + 1e-6
    return a


def dem_tang_giam(anh: pd.DataFrame) -> dict:
    d = anh["doi"].dropna()
    return {"tang": int((d > 1e-9).sum()), "giam": int((d < -1e-9).sum()), "dung": int((d.abs() <= 1e-9).sum()),
            "tran": int(anh["tran"].sum()), "san": int(anh["san"].sum()), "so_ma": int(len(d))}
