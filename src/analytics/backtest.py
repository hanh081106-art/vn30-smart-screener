"""Kiểm chứng (backtest) khả năng xếp hạng của điểm tổng hợp.

Thiết kế chống sai lệch:
- Tín hiệu tính tại đóng cửa phiên t (chỉ dùng dữ liệu <= t).
- Vào lệnh tại giá đóng cửa phiên t+1, thoát tại đóng cửa phiên t+1+H (H = 5 phiên).
  -> không mua ở chính mức giá dùng để tính tín hiệu (tránh nhìn trước 1 phiên).
- Các kỳ KHÔNG chồng lấn (xếp hạng lại mỗi H phiên) -> sai số chuẩn của trung bình không bị
  thổi phồng do tự tương quan.
- Có phí giao dịch: mua 0,15%; bán 0,15% + thuế 0,1%, tính theo tỷ lệ danh mục thay đổi.
- Chia trong mẫu / ngoài mẫu theo THỜI GIAN. Bộ trọng số chỉ được "chọn" trên trong mẫu.

Thước đo:
- IC (Information Coefficient): tương quan hạng Spearman giữa điểm và lợi suất kỳ sau.
- Top 5 / Bottom 5 / bình quân cả rổ / chỉ số VN30: lợi suất, biến động, Sharpe, sụt giảm tối đa.
"""
import numpy as np
import pandas as pd

from src import config
from src.finance.factors import NHAN_TO


def spearman(a: pd.Series, b: pd.Series) -> float:
    d = pd.concat([a, b], axis=1).dropna()
    if len(d) < 5 or d.iloc[:, 0].nunique() < 2 or d.iloc[:, 1].nunique() < 2:
        return np.nan                    # một vế không đổi (vd mọi mã cùng lợi suất): tương quan không xác định
    return d.iloc[:, 0].rank().corr(d.iloc[:, 1].rank())


def cac_ky(lich: list, diem: pd.DataFrame, H: int = config.CHU_KY_TAI_CAN_BANG):
    """Danh sách (ngày tín hiệu, ngày vào, ngày ra) không chồng lấn."""
    ky = []
    co_diem = diem.notna().sum(axis=1) >= config.SO_MA_TOI_THIEU_XEP_HANG
    i = next((j for j, d in enumerate(lich) if co_diem.loc[d]), None)
    if i is None:
        return ky
    while i + 1 + H < len(lich):
        if co_diem.loc[lich[i]]:
            ky.append((lich[i], lich[i + 1], lich[i + 1 + H]))
        i += H
    return ky


def chay_backtest(close: pd.DataFrame, diem: pd.DataFrame, chi_so: pd.Series, lich: list,
                  H: int = config.CHU_KY_TAI_CAN_BANG, top_n: float = config.SO_MA_DANH_MUC,
                  phi_mua: float = config.PHI_MUA, phi_ban: float = config.PHI_BAN) -> pd.DataFrame:
    """Trả về bảng kết quả theo từng kỳ."""
    dong, top_truoc = [], None
    for d_tin_hieu, d_vao, d_ra in cac_ky(lich, diem, H):
        ls = close.loc[d_ra] / close.loc[d_vao] - 1          # lợi suất từng mã trong kỳ
        s = diem.loc[d_tin_hieu].dropna()
        s = s[ls.reindex(s.index).notna()]                    # bỏ mã thiếu giá vào/ra (ghi nhận số mã)
        if len(s) < config.SO_MA_TOI_THIEU_XEP_HANG:
            continue
        k = max(1, int(round(len(s) * top_n))) if top_n < 1 else int(top_n)   # top_n < 1: tỷ lệ (vd 0,2 = 20%)
        top = list(s.nlargest(k).index)
        bot = list(s.nsmallest(k).index)
        # Phí: tỷ lệ danh mục phải thay = số mã mới / số mã trong nhóm (bán mã cũ + mua mã mới)
        if top_truoc is None:
            phi = phi_mua
        else:
            thay = len(set(top) - set(top_truoc)) / len(top)
            phi = thay * (phi_mua + phi_ban)
        top_truoc = top
        r_cs = (chi_so.get(d_ra, np.nan) / chi_so.get(d_vao, np.nan) - 1)
        dong.append({
            "ngay_tin_hieu": d_tin_hieu, "ngay_vao": d_vao, "ngay_ra": d_ra,
            "so_ma": len(s), "ic": spearman(s, ls),
            "top": ls[top].mean(), "top_sau_phi": ls[top].mean() - phi,
            "bottom": ls[bot].mean(), "ca_ro": ls[s.index].mean(), "chi_so_vn30": r_cs,
            "phi": phi, "ma_top": ",".join(top), "ma_bottom": ",".join(bot),
        })
    return pd.DataFrame(dong)


def ic_tung_nhan_to(nt: dict, mask: pd.DataFrame, close: pd.DataFrame, lich: list,
                    H: int = config.CHU_KY_TAI_CAN_BANG) -> pd.DataFrame:
    """IC của từng tiêu chí riêng lẻ (giá trị cao = tốt, đúng chiều chấm điểm) - để biết tiêu chí nào hữu ích ở nhóm nào."""
    dong = []
    for d_tin_hieu, d_vao, d_ra in cac_ky(lich, mask.where(mask), H):
        ls = close.loc[d_ra] / close.loc[d_vao] - 1
        r = {"ngay_tin_hieu": d_tin_hieu}
        for k in NHAN_TO:
            x = nt[k].loc[d_tin_hieu].where(mask.loc[d_tin_hieu])
            r[k] = spearman(x, ls)
        dong.append(r)
    return pd.DataFrame(dong)


def thong_ke_ic(ic: pd.Series) -> dict:
    ic = ic.dropna()
    n = len(ic)
    tb, dlc = ic.mean(), ic.std()
    return {"so_ky": n, "ic_tb": tb, "ic_dlc": dlc,
            "t_stat": tb / (dlc / np.sqrt(n)) if n > 1 and dlc > 0 else np.nan,
            "ty_le_ic_duong": (ic > 0).mean() if n else np.nan}


def thong_ke_loi_suat(r: pd.Series, H: int = config.CHU_KY_TAI_CAN_BANG) -> dict:
    """Thống kê chuỗi lợi suất theo kỳ H phiên. Lãi suất phi rủi ro giả định = 0 (nêu trong báo cáo)."""
    r = r.dropna()
    if r.empty:
        return {}
    ky_moi_nam = config.SO_PHIEN_MOT_NAM / H
    tich_luy = (1 + r).cumprod()
    dinh = tich_luy.cummax()
    nam_hoa = tich_luy.iloc[-1] ** (ky_moi_nam / len(r)) - 1
    bd = r.std() * np.sqrt(ky_moi_nam)
    return {"tong_loi_suat": tich_luy.iloc[-1] - 1, "loi_suat_nam_hoa": nam_hoa,
            "bien_dong_nam_hoa": bd, "sharpe": nam_hoa / bd if bd > 0 else np.nan,
            "sut_giam_toi_da": (tich_luy / dinh - 1).min(), "so_ky": len(r)}


def chia_mau(kq: pd.DataFrame, ty_le: float = config.TY_LE_TRONG_MAU):
    n = int(len(kq) * ty_le)
    return kq.iloc[:n], kq.iloc[n:]


def tom_tat(kq: pd.DataFrame) -> pd.DataFrame:
    """Bảng tóm tắt cho một đoạn kết quả."""
    hang = {}
    for cot, ten in [("top_sau_phi", "Top 5 (sau phí)"), ("top", "Top 5 (trước phí)"),
                     ("bottom", "Bottom 5"), ("ca_ro", "Bình quân cả rổ"),
                     ("chi_so_vn30", "Chỉ số VN30")]:
        hang[ten] = thong_ke_loi_suat(kq[cot])
    df = pd.DataFrame(hang).T
    chenh = kq["top"] - kq["bottom"]
    vuot = kq["top_sau_phi"] - kq["ca_ro"]
    df.attrs["ic"] = thong_ke_ic(kq["ic"])
    df.attrs["chenh_top_bottom_tb"] = chenh.mean()
    df.attrs["chenh_top_bottom_t"] = chenh.mean() / (chenh.std() / np.sqrt(len(chenh))) if len(chenh) > 1 else np.nan
    df.attrs["ty_le_top_thang_ca_ro"] = (vuot > 0).mean()
    return df
