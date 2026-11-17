"""Kiểm định H2 (dự báo rủi ro) và H3 (trọng số thích ứng walk-forward) theo đúng
docs/ke_hoach_kiem_dinh.md (đăng ký trước ngày 17/11/2026). Không thay đổi tham số."""
import numpy as np
import pandas as pd

from src import config
from src.analytics import backtest as bt
from src.finance.factors import NHAN_TO

LAMBDA_EWMA = 0.94            # RiskMetrics
CUA_SO_IC_QUA_KHU = 26        # H3: 26 kỳ (~6 tháng)
SO_KY_TOI_THIEU = 12          # H3: cần >= 12 kỳ quá khứ


# ---------------- H2: dự báo độ biến động ----------------
def ewma_vol(ret: pd.DataFrame, lam: float = LAMBDA_EWMA) -> pd.DataFrame:
    """Độ lệch chuẩn EWMA (λ = 0,94) của lợi suất ngày, chỉ dùng dữ liệu đến phiên t."""
    return np.sqrt((ret ** 2).ewm(alpha=1 - lam, adjust=False, min_periods=15).mean())


def kiem_dinh_h2(ret: pd.DataFrame, vol20: pd.DataFrame, lich: list,
                 H: int = config.CHU_KY_TAI_CAN_BANG, so_top: float = 5) -> pd.DataFrame:
    """Mỗi kỳ không chồng lấn: so biến động dự báo tại t với biến động thực tế t+1..t+5."""
    du_bao = {"vol20": vol20, "ewma": ewma_vol(ret)}
    dong = []
    co_du_bao = vol20.notna().sum(axis=1) >= config.SO_MA_TOI_THIEU_XEP_HANG
    i = next(j for j, d in enumerate(lich) if co_du_bao.loc[d])
    while i + H < len(lich):
        t = lich[i]
        cua_so = ret.loc[lich[i + 1]:lich[i + H]]
        thuc_te = cua_so.std().where(cua_so.notna().sum() >= H - 1)
        r = {"ngay_tin_hieu": t, "ngay_ket_thuc": lich[i + H]}
        for ten, bang in du_bao.items():
            p = bang.loc[t]
            d = pd.concat([p, thuc_te], axis=1).dropna()
            r[f"ic_{ten}"] = bt.spearman(d.iloc[:, 0], d.iloc[:, 1]) if len(d) >= 10 else np.nan
            if len(d) >= 10:
                k = max(1, int(round(len(d) * so_top))) if so_top < 1 else int(so_top)
                top_dbao = set(d.iloc[:, 0].nlargest(k).index)
                top_tt = set(d.iloc[:, 1].nlargest(k).index)
                r[f"trung_top5_{ten}"] = len(top_dbao & top_tt)
                r[f"so_top_{ten}"] = k
                r[f"so_ma_{ten}"] = len(d)
        dong.append(r)
        i += H
    return pd.DataFrame(dong)


# ---------------- H3: trọng số thích ứng theo IC quá khứ ----------------
def diem_thich_ung(z: dict, ic_ky: pd.DataFrame, lich: list,
                   H: int = config.CHU_KY_TAI_CAN_BANG) -> tuple:
    """Tại mỗi ngày tín hiệu t: trọng số = IC trung bình của tối đa 26 kỳ đã KẾT THÚC trước t
    (ngày ra <= t). Trả về (bảng điểm chỉ có ở các ngày tín hiệu đủ điều kiện, bảng trọng số)."""
    vi_tri = {d: k for k, d in enumerate(lich)}
    ic_ky = ic_ky.copy()
    ic_ky["ngay_ra"] = [lich[vi_tri[d] + 1 + H] if vi_tri[d] + 1 + H < len(lich) else None
                        for d in ic_ky["ngay_tin_hieu"]]
    diem = pd.DataFrame(np.nan, index=z[NHAN_TO[0]].index, columns=z[NHAN_TO[0]].columns)
    lich_trong_so = []
    for t in ic_ky["ngay_tin_hieu"]:
        qua_khu = ic_ky[ic_ky["ngay_ra"].notna() & (ic_ky["ngay_ra"] <= t)].tail(CUA_SO_IC_QUA_KHU)
        if len(qua_khu) < SO_KY_TOI_THIEU:
            continue
        w = qua_khu[NHAN_TO].mean()
        tong_tuyet_doi = w.abs().sum()
        if not np.isfinite(tong_tuyet_doi) or tong_tuyet_doi == 0:
            continue
        tu = sum(w[k] * z[k].loc[t].fillna(0) for k in NHAN_TO)
        mau = sum(abs(w[k]) * z[k].loc[t].notna() for k in NHAN_TO)
        diem.loc[t] = (tu / mau.replace(0, np.nan)).where(z["dong_luong"].loc[t].notna())
        lich_trong_so.append({"ngay_tin_hieu": t, "so_ky_qua_khu": len(qua_khu), **w.to_dict()})
    return diem, pd.DataFrame(lich_trong_so)
