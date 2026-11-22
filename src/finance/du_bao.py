"""Dự báo BIÊN ĐỘ DAO ĐỘNG của nửa phiên tới (phiên chiều hôm nay / phiên sáng hôm sau) cho từng mã và VNINDEX.

Định nghĩa (cố định trước khi đánh giá):
- Nửa phiên: sáng 09:00-11:30, chiều 13:00-14:45 (Quy chế giao dịch HOSE).
- Giá gốc: phiên chiều tính từ giá cuối phiên sáng; phiên sáng tính từ giá đóng cửa hôm trước (nên đã gồm khoảng
  nhảy giá qua đêm). Giá gốc và giá trong phiên cùng lấy từ nến 1 phút của SSI (cùng một nguồn, cùng gốc giá).
- Biên độ thực tế b = max(cao / gốc - 1, 1 - thấp / gốc): mức giá đi xa nhất khỏi giá gốc trong nửa phiên.
- Dự báo: b̂ = k × σ̂, σ̂² = EWMA của b² các nửa phiên CÙNG LOẠI trước đó (sáng với sáng, chiều với chiều vì độ dài và
  tính chất khác nhau), λ = 0,94 như RiskMetrics (J.P. Morgan/Reuters 1996) cho dữ liệu ngày.
- k chọn sao cho 80% số nửa phiên của 2/3 thời gian ĐẦU nằm trong khoảng [gốc × (1 − b̂), gốc × (1 + b̂)]; đánh giá trên
  1/3 thời gian SAU (mô hình chưa thấy): tỷ lệ trúng khoảng, kiểm định Kupiec (1995) về tỷ lệ trật và Christoffersen
  (1998) về việc trật dồn liên tiếp.
- Không dự báo giá tăng hay giảm.
"""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from scipy.stats import chi2

LAMBDA = 0.94
TY_LE_TRUNG = 0.80                     # khoảng dự báo thiết kế để thực tế nằm trong khoảng 80% số lần
SO_QUAN_SAT_TOI_THIEU = 20             # cần >= 20 nửa phiên cùng loại trước đó mới dự báo
NGUONG_MUC = {"co_phieu": (0.01, 0.025), "chi_so": (0.005, 0.012)}   # thấp < a <= trung bình <= b < cao
GIO_SANG = ("09:00", "11:30")
GIO_CHIEU = ("13:00", "14:59")
SCHEMA = """
CREATE TABLE IF NOT EXISTS nua_phien (
    symbol TEXT NOT NULL, ngay TEXT NOT NULL, buoi TEXT NOT NULL,          -- buoi: 'sang' | 'chieu'
    mo REAL, cao REAL, thap REAL, dong REAL, kl REAL,
    PRIMARY KEY (symbol, ngay, buoi));
CREATE TABLE IF NOT EXISTS nua_phien_da_tai (symbol TEXT PRIMARY KEY, tu TEXT, den TEXT, luc TEXT);
"""


def tao_bang(conn):
    conn.executescript(SCHEMA)


# Nửa phiên chỉ được lưu khi đã kết thúc (1 phút sau giờ đóng để nến phút cuối kịp về): bản tóm tắt dở dang giữa phiên
# không được dùng làm biên độ thực tế, cũng không được đưa vào σ̂ của các dự báo sau.
GIO_XONG = {"sang": "11:31", "chieu": "15:01"}


def gio_vn() -> datetime:
    return datetime.now(timezone(timedelta(hours=7))).replace(tzinfo=None)


def nua_phien_da_xong(ngay: pd.Series, buoi: pd.Series, bay_gio: datetime = None) -> pd.Series:
    b = bay_gio or gio_vn()
    hn, gio = b.strftime("%Y-%m-%d"), b.strftime("%H:%M")
    return (ngay < hn) | ((ngay == hn) & (buoi.map(GIO_XONG) <= gio))


def moc_nua_phien(bay_gio: datetime = None) -> str:
    """Nhãn nửa phiên gần nhất đã kết thúc theo đồng hồ (đổi lúc 11:31 và 15:01 ngày làm việc)."""
    b = bay_gio or gio_vn()
    if b.weekday() >= 5:
        return "cuoi_tuan"
    gio = b.strftime("%H:%M")
    da = [k for k, g in GIO_XONG.items() if g <= gio]
    return f"{b:%Y-%m-%d} {da[-1]}" if da else f"{b:%Y-%m-%d} chua"


# ---------------- Tóm tắt nửa phiên từ nến 1 phút ----------------
def tom_tat_nua_phien(nen: pd.DataFrame) -> pd.DataFrame:
    """Nến 1 phút (symbol, minute 'YYYY-MM-DDTHH:MM', open, high, low, close, volume) -> một dòng mỗi (mã, ngày, buổi)."""
    if nen.empty:
        return pd.DataFrame(columns=["symbol", "ngay", "buoi", "mo", "cao", "thap", "dong", "kl"])
    n = nen.copy()
    gio = n["minute"].str[11:16]
    n["buoi"] = np.where((gio >= GIO_SANG[0]) & (gio <= GIO_SANG[1]), "sang",
                         np.where((gio >= GIO_CHIEU[0]) & (gio <= GIO_CHIEU[1]), "chieu", None))
    n = n[n["buoi"].notna() & n["close"].notna() & (n["close"] > 0)].sort_values("minute")
    n["ngay"] = n["minute"].str[:10]
    for c in ("open", "high", "low"):
        n[c] = n[c].where(n[c] > 0, n["close"]) if c in n else n["close"]
    # giá cao/thấp của nến bất thường (0, quá xa giá mở/đóng - vượt xa biên độ ±7%) -> dùng giá mở/đóng của chính nến đó
    n["open"] = n["open"].where((n["open"] >= n["close"] * 0.85) & (n["open"] <= n["close"] * 1.15), n["close"])
    lo, hi = n[["open", "close"]].min(axis=1), n[["open", "close"]].max(axis=1)
    n["low"] = n["low"].where((n["low"] <= lo) & (n["low"] >= lo * 0.85), lo)
    n["high"] = n["high"].where((n["high"] >= hi) & (n["high"] <= hi * 1.15), hi)
    g = n.groupby(["symbol", "ngay", "buoi"], sort=False)
    kq = pd.DataFrame({"mo": g["open"].first(), "cao": g["high"].max(), "thap": g["low"].min(),
                       "dong": g["close"].last(), "kl": g["volume"].sum() if "volume" in n else np.nan})
    return kq.reset_index()


def luu_nua_phien(conn, tt: pd.DataFrame, bay_gio: datetime = None) -> int:
    """Ghi tóm tắt của các nửa phiên ĐÃ KẾT THÚC; dòng đã có chỉ bị thay khi bản mới có khối lượng >= bản cũ (không để
    dữ liệu thiếu đè lên bản đầy đủ)."""
    tao_bang(conn)
    if not tt.empty:
        tt = tt[nua_phien_da_xong(tt["ngay"], tt["buoi"], bay_gio).values]
    if tt.empty:
        return 0
    conn.executemany("""INSERT INTO nua_phien (symbol, ngay, buoi, mo, cao, thap, dong, kl) VALUES (?,?,?,?,?,?,?,?)
                        ON CONFLICT(symbol, ngay, buoi) DO UPDATE SET mo = excluded.mo, cao = excluded.cao,
                        thap = excluded.thap, dong = excluded.dong, kl = excluded.kl
                        WHERE COALESCE(excluded.kl, 0) >= COALESCE(nua_phien.kl, 0)""",
                     [tuple(None if isinstance(v, float) and np.isnan(v) else v for v in r)
                      for r in tt[["symbol", "ngay", "buoi", "mo", "cao", "thap", "dong", "kl"]].itertuples(index=False)])
    conn.commit()
    return len(tt)


def cap_nhat_tu_nen_phut(conn, so_ngay_gan_nhat: int = 3, bay_gio: datetime = None) -> int:
    """Tóm tắt nửa phiên từ nến 1 phút đã ghi (WebSocket hoặc lấy lại qua REST): mọi ngày chưa có, và vài ngày gần nhất
    (có thể vừa được bổ sung). VNINDEX lấy từ nến phút của chỉ số. Chỉ nửa phiên đã kết thúc."""
    tao_bang(conn)
    b = bay_gio or gio_vn()
    hn = b.strftime("%Y-%m-%d")
    for buoi, gio in GIO_XONG.items():          # xóa bản dở dang của nửa phiên hôm nay chưa kết thúc (nếu có)
        if b.strftime("%H:%M") < gio:
            conn.execute("DELETE FROM nua_phien WHERE ngay = ? AND buoi = ?", [hn, buoi])
    conn.commit()
    ngay_tm = [r[0] for r in conn.execute("SELECT DISTINCT substr(minute, 1, 10) FROM trade_minute ORDER BY 1")]
    if not ngay_tm:
        return 0
    da_co = {r[0] for r in conn.execute("SELECT DISTINCT ngay FROM nua_phien WHERE symbol <> 'VNINDEX'")}
    can = sorted(set(d for d in ngay_tm if d not in da_co) | set(ngay_tm[-so_ngay_gan_nhat:]))
    tong = 0
    for d in can:
        nen = pd.read_sql_query("SELECT symbol, minute, open, high, low, close, volume FROM trade_minute "
                                "WHERE minute >= ? AND minute < ?", conn, params=[d, d + "T99"])
        tong += luu_nua_phien(conn, tom_tat_nua_phien(nen), b)
        cs = pd.read_sql_query("SELECT 'VNINDEX' AS symbol, minute, open, high, low, close, volume FROM index_minute "
                               "WHERE ten = 'VNINDEX' AND minute >= ? AND minute < ?", conn, params=[d, d + "T99"])
        tong += luu_nua_phien(conn, tom_tat_nua_phien(cs), b)
    return tong


def doc_nua_phien(conn) -> pd.DataFrame:
    tao_bang(conn)
    return pd.read_sql_query("SELECT * FROM nua_phien", conn)


# ---------------- Biên độ thực tế và dự báo EWMA ----------------
def bang_bien_do(np_df: pd.DataFrame, lich: list = None) -> pd.DataFrame:
    """Mỗi (mã, ngày, buổi): giá gốc và biên độ thực tế b. Nửa phiên mã không có giao dịch (ngày đó các mã khác có) thì
    giá không đổi: b = 0, giá gốc chuyển tiếp. Ngày không có dữ liệu của mọi mã (không ghi được) thì bỏ qua.
    lich (lịch phiên chính thức của sàn): nửa phiên đứng ngay sau một ngày giao dịch bị thiếu dữ liệu thì KHÔNG tính b
    (giá gốc khi đó là giá của 2 ngày trước, biên độ bị phóng đại - vd phiên sáng 20/11 khi thiếu ngày 19/11)."""
    if np_df.empty:
        return pd.DataFrame()
    # lịch các nửa phiên CÓ dữ liệu (của bất kỳ cổ phiếu nào): nửa phiên chưa diễn ra (vd chiều hôm nay) không có mặt
    co_ps = np_df.loc[np_df["symbol"] != "VNINDEX", ["ngay", "buoi"]]
    co_ps = co_ps if not co_ps.empty else np_df[["ngay", "buoi"]]
    cap = co_ps.drop_duplicates().assign(_t=lambda x: x["buoi"].map({"sang": 0, "chieu": 1})).sort_values(["ngay", "_t"])
    khung = pd.MultiIndex.from_frame(cap[["ngay", "buoi"]])
    lien_tuc = pd.Series(True, index=range(len(cap)))
    if lich:
        lich = sorted(lich)
        vi_tri = {d: i for i, d in enumerate(lich)}
        truoc = list(khung)
        for i in range(1, len(truoc)):
            ngay, buoi = truoc[i]
            if buoi == "chieu":
                mong_doi = (ngay, "sang")
            else:
                j = vi_tri.get(ngay)
                mong_doi = (lich[j - 1], "chieu") if j else None
            if mong_doi is not None and truoc[i - 1] != mong_doi:
                lien_tuc.iloc[i] = False
    ds = []
    for ma, g in np_df.groupby("symbol"):
        g = g.set_index(["ngay", "buoi"]).reindex(khung).reset_index()
        g["_lien_tuc"] = lien_tuc.values
        co = g["dong"].notna().values
        if not co.any():
            continue
        g = g.iloc[int(co.argmax()):].copy()                # từ nửa phiên đầu tiên mã có dữ liệu
        co_gd = g["dong"].notna()
        g["dong"] = g["dong"].ffill()
        g["goc"] = g["dong"].shift(1).where(g["_lien_tuc"])  # nửa phiên liền trước; trống nếu ngay trước là ngày thiếu
        for c in ("cao", "thap"):
            g[c] = g[c].where(co_gd, g["dong"])
        g["b"] = np.maximum(g["cao"] / g["goc"] - 1, 1 - g["thap"] / g["goc"])
        g["co_gd"] = co_gd
        g["symbol"] = ma
        ds.append(g.drop(columns="_lien_tuc"))
    bb = pd.concat(ds, ignore_index=True)
    return bb[bb["goc"].notna() & (bb["goc"] > 0)].reset_index(drop=True)


def _ewma_mot_chuoi(b: pd.Series, lam: float) -> tuple:
    """(σ̂ dự báo cho từng quan sát - chỉ dùng các quan sát TRƯỚC đó, σ̂ cho quan sát kế tiếp). Khởi tạo bằng trung bình
    b² của SO_QUAN_SAT_TOI_THIEU quan sát đầu; trước đó không dự báo."""
    n0 = SO_QUAN_SAT_TOI_THIEU
    if len(b) < n0:
        return pd.Series(np.nan, index=b.index), np.nan
    x = (b ** 2).copy()
    x.iloc[0] = x.iloc[:n0].mean()
    e = x.ewm(alpha=1 - lam, adjust=False).mean()
    sigma = np.sqrt(e.shift(1))
    sigma.iloc[:n0] = np.nan
    return sigma, float(np.sqrt(e.iloc[-1]))


def them_sigma(bb: pd.DataFrame, lam: float = LAMBDA) -> tuple:
    """Thêm cột sigma (dự báo cho chính nửa phiên đó). Trả về (bảng, sigma cho nửa phiên kế tiếp {(mã, buổi): σ̂})."""
    bb = bb.sort_values(["symbol", "buoi", "ngay"]).copy()
    bb["sigma"] = np.nan
    ke_tiep = {}
    for (ma, buoi), g in bb.groupby(["symbol", "buoi"]):
        s, nxt = _ewma_mot_chuoi(g["b"], lam)
        bb.loc[g.index, "sigma"] = s
        ke_tiep[(ma, buoi)] = nxt
    return bb.sort_values(["symbol", "ngay", "buoi"], key=lambda c: c.map({"sang": 0, "chieu": 1}) if c.name == "buoi"
                          else c).reset_index(drop=True), ke_tiep


def chia_hai_phan(ngay: pd.Series, ty_le: float = 2 / 3) -> str:
    """Ngày ranh giới: các nửa phiên có ngày <= ranh giới là phần hiệu chỉnh k (2/3 đầu), sau đó là phần đánh giá."""
    lich = sorted(ngay.dropna().unique())
    return lich[int(len(lich) * ty_le) - 1] if lich else None


def hieu_chinh_k(bb: pd.DataFrame, ranh_gioi: str, ty_le: float = TY_LE_TRUNG) -> dict:
    """k cho từng buổi: phân vị 80% của b / σ̂ trên phần hiệu chỉnh (gộp mọi mã của nhóm)."""
    k = {}
    for buoi in ("sang", "chieu"):
        d = bb[(bb["buoi"] == buoi) & (bb["ngay"] <= ranh_gioi) & bb["sigma"].gt(0)]
        k[buoi] = float((d["b"] / d["sigma"]).quantile(ty_le)) if len(d) >= 30 else np.nan
    return k


def kupiec(trat: np.ndarray, p: float = 1 - TY_LE_TRUNG) -> float:
    """p-value kiểm định Kupiec (1995): tỷ lệ trật thực tế có khác tỷ lệ thiết kế p không (H0: bằng p)."""
    trat = np.asarray(trat, dtype=bool)
    n, x = len(trat), int(trat.sum())
    if n == 0:
        return np.nan
    pi = x / n

    def ll(q):
        return (n - x) * np.log(1 - q) + x * np.log(q) if 0 < q < 1 else (0.0 if (q == 0 and x == 0) or (q == 1 and x == n) else -np.inf)
    lr = -2 * (ll(p) - ll(pi))
    return float(chi2.sf(max(lr, 0.0), 1))


def christoffersen(trat: np.ndarray) -> float:
    """p-value kiểm định độc lập Christoffersen (1998): lần trật này có làm tăng khả năng trật lần sau không
    (H0: các lần trật độc lập, không dồn cụm)."""
    t = np.asarray(trat, dtype=int)
    if len(t) < 3:
        return np.nan
    a, b = t[:-1], t[1:]
    n00, n01 = int(((a == 0) & (b == 0)).sum()), int(((a == 0) & (b == 1)).sum())
    n10, n11 = int(((a == 1) & (b == 0)).sum()), int(((a == 1) & (b == 1)).sum())
    if n00 + n01 == 0 or n10 + n11 == 0:
        return np.nan
    p01, p11 = n01 / (n00 + n01), n11 / (n10 + n11)
    p = (n01 + n11) / (n00 + n01 + n10 + n11)

    def l(q, k0, k1):
        return k0 * np.log(1 - q) + k1 * np.log(q) if 0 < q < 1 else 0.0
    lr = -2 * (l(p, n00 + n10, n01 + n11) - (l(p01, n00, n01) + l(p11, n10, n11)))
    return float(chi2.sf(max(lr, 0.0), 1))


def danh_gia(bb: pd.DataFrame, k: dict, ranh_gioi: str) -> dict:
    """Đánh giá trên phần SAU ranh giới: tỷ lệ trúng khoảng (gộp và từng mã), tỷ lệ mã qua kiểm định Kupiec và
    Christoffersen ở mức 5%, IC thứ hạng giữa biên độ dự báo và thực tế theo từng nửa phiên."""
    d = bb[(bb["ngay"] > ranh_gioi) & bb["sigma"].gt(0)].copy()
    d["b_hat"] = d["sigma"] * d["buoi"].map(k)
    d = d[d["b_hat"].notna()]
    if d.empty:
        return {"du": False}
    d["trat"] = d["b"] > d["b_hat"]
    tung_ma = []
    for ma, g in d.groupby("symbol"):
        g = g.sort_values(["ngay", "buoi"], key=lambda c: c.map({"sang": 0, "chieu": 1}) if c.name == "buoi" else c)
        tung_ma.append({"symbol": ma, "n": len(g), "trung": 1 - g["trat"].mean(),
                        "p_kupiec": kupiec(g["trat"].values), "p_christoffersen": christoffersen(g["trat"].values)})
    tm = pd.DataFrame(tung_ma)
    ic = []
    for _, g in d.groupby(["ngay", "buoi"]):
        if len(g) >= 10:
            ic.append(g["b_hat"].rank().corr(g["b"].rank()))
    ic = pd.Series(ic, dtype=float).dropna()
    gan = d.groupby(["ngay", "buoi"], sort=False)["trat"].agg(["mean", "size"]).reset_index()
    gan["trung"] = 1 - gan["mean"]
    return {"du": True, "so_quan_sat": len(d), "so_ma": d["symbol"].nunique(), "tu": d["ngay"].min(), "den": d["ngay"].max(),
            "trung": 1 - d["trat"].mean(),
            "trung_sang": 1 - d.loc[d["buoi"] == "sang", "trat"].mean(),
            "trung_chieu": 1 - d.loc[d["buoi"] == "chieu", "trat"].mean(),
            "ty_le_qua_kupiec": float((tm["p_kupiec"] > 0.05).mean()) if len(tm) else np.nan,
            "ty_le_qua_christoffersen": float((tm["p_christoffersen"].dropna() > 0.05).mean())
            if tm["p_christoffersen"].notna().any() else np.nan,
            "ic_tb": float(ic.mean()) if len(ic) else np.nan,
            "ic_t": float(ic.mean() / (ic.std() / np.sqrt(len(ic)))) if len(ic) > 1 and ic.std() > 0 else np.nan,
            "rong_tb": float(d["b_hat"].mean()), "tung_ma": tm, "chi_tiet": d, "gan_day": gan}


def muc_rui_ro(b_hat, loai: str = "co_phieu"):
    a, b = NGUONG_MUC[loai]
    return np.select([b_hat < a, b_hat <= b], ["Thấp", "Trung bình"], "Cao").astype(object) if np.ndim(b_hat) else \
        ("Thấp" if b_hat < a else "Trung bình" if b_hat <= b else "Cao")


# ---------------- Mục tiêu dự báo theo giờ ----------------
def muc_tieu(bay_gio, ngay_lam_viec_sau) -> dict:
    """Đang dự báo nửa phiên nào, dự báo đang chạy (giá gốc là giá hiện tại) hay đã chốt.
    - 09:00-11:30: dự báo phiên CHIỀU hôm nay, chạy theo giá hiện tại, chốt lúc 11:30.
    - 11:30-13:00: dự báo phiên chiều hôm nay đã chốt (giá gốc = giá cuối phiên sáng).
    - 13:00-15:00: dự báo phiên SÁNG ngày giao dịch kế tiếp, chạy theo giá hiện tại, chốt lúc 15:00.
    - Từ 15:00, trước 09:00 và cuối tuần: dự báo phiên sáng kế tiếp đã chốt (giá gốc = giá đóng cửa)."""
    from datetime import time
    d, t = bay_gio.date(), bay_gio.time()
    lam_viec = d.weekday() < 5
    if lam_viec and time(9, 0) <= t < time(11, 30):
        return {"ngay": d.isoformat(), "buoi": "chieu", "dang_chay": True, "chot_luc": "11:30", "goc_tu": "hien_tai"}
    if lam_viec and time(11, 30) <= t < time(13, 0):
        return {"ngay": d.isoformat(), "buoi": "chieu", "dang_chay": False, "chot_luc": "11:30", "goc_tu": "cuoi_sang"}
    if lam_viec and time(13, 0) <= t < time(15, 0):
        return {"ngay": ngay_lam_viec_sau(d).isoformat(), "buoi": "sang", "dang_chay": True, "chot_luc": "15:00",
                "goc_tu": "hien_tai"}
    if lam_viec and t < time(9, 0):
        return {"ngay": d.isoformat(), "buoi": "sang", "dang_chay": False, "chot_luc": "15:00", "goc_tu": "dong_cua"}
    return {"ngay": ngay_lam_viec_sau(d).isoformat(), "buoi": "sang", "dang_chay": False, "chot_luc": "15:00",
            "goc_tu": "dong_cua"}


def du_bao_nua_phien(sigma_ke_tiep: dict, k: dict, buoi: str, goc: pd.Series, tran: pd.Series = None,
                     san: pd.Series = None, loai: str = "co_phieu") -> pd.DataFrame:
    """Biên độ dự kiến b̂ = k × σ̂ và khoảng giá [gốc(1−b̂), gốc(1+b̂)], chặn trong trần/sàn của phiên đó."""
    kk = k.get(buoi, np.nan)
    sig = pd.Series({ma: s for (ma, b), s in sigma_ke_tiep.items() if b == buoi}, dtype=float)
    goc = goc.dropna()
    df = pd.DataFrame({"goc": goc, "sigma": sig.reindex(goc.index)})
    df["b_hat"] = df["sigma"] * kk
    df["thap"] = df["goc"] * (1 - df["b_hat"])
    df["cao"] = df["goc"] * (1 + df["b_hat"])
    if tran is not None:
        df["cao"] = np.minimum(df["cao"], tran.reindex(df.index).fillna(np.inf))
    if san is not None:
        df["thap"] = np.maximum(df["thap"], san.reindex(df.index).fillna(-np.inf))
    df["muc"] = muc_rui_ro(df["b_hat"].fillna(np.inf).values, loai)
    df.loc[df["b_hat"].isna(), "muc"] = None
    return df


# ---------------- Mức rủi ro từng mã cho hồ sơ khẩu vị ----------------
def rui_ro_tung_ma(sigma_ke_tiep: dict, k_theo_nhom: dict, nhom_cua_ma: pd.Series, buoi: str) -> pd.DataFrame:
    """Biên độ dự kiến b̂ = k(nhóm, buổi) × σ̂(mã, buổi) và mức rủi ro (ngưỡng cố định) cho nửa phiên `buoi`.
    Không phụ thuộc giá hiện tại; mã chưa có σ̂ (chưa đủ lịch sử) có b̂ trống, mức None."""
    dong = []
    for ma, g in nhom_cua_ma.items():
        s = sigma_ke_tiep.get((ma, buoi), np.nan)
        kk = k_theo_nhom.get(g, {}).get(buoi, np.nan)
        dong.append((ma, s * kk if pd.notna(s) and pd.notna(kk) else np.nan))
    df = pd.DataFrame(dong, columns=["symbol", "b_hat"]).set_index("symbol")
    df["muc"] = pd.Series([muc_rui_ro(b) if pd.notna(b) else None for b in df["b_hat"]], index=df.index, dtype=object)
    return df


def qua_gioi_han_rui_ro(muc: pd.Series, gioi_han: str) -> pd.Series:
    """Mã có hợp giới hạn rủi ro của hồ sơ không. Có giới hạn thì mã chưa có dự báo (chưa rõ rủi ro) không qua."""
    if gioi_han == "tat_ca":
        return pd.Series(True, index=muc.index)
    cho_phep = {"loai_cao": {"Thấp", "Trung bình"}, "chi_thap": {"Thấp"}}[gioi_han]
    return muc.isin(cho_phep)
